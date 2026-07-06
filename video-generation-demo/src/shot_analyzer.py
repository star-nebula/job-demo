"""
模板视频镜头分析器 (Shot Analyzer)
==================================
功能:
  1. 用 FFmpeg 场景切换检测自动切分模板视频的镜头
  2. 抽取每个镜头的首帧
  3. 调用多模态视觉模型分析每个镜头的景别/姿态/运镜
  4. 输出结构化的镜头清单，供 shotwise 模式逐镜头生成 + 拼接使用

依赖: ffmpeg/ffprobe, PIL, requests（通过 api_client）
"""

import json
import logging
import re
import subprocess
import tempfile
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Optional, Dict, Any, Union

from PIL import Image

from api_client import APIClient, create_vision_client

logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------
# 数据结构
# ----------------------------------------------------------------------

@dataclass
class Shot:
    """单个镜头的描述。"""
    index: int                      # 从 1 开始
    start: float                    # 起始时间(秒)
    end: float                      # 结束时间(秒)
    duration: float                 # 时长(秒)
    framing: str = ""               # 景别: full_body / half_body / closeup / overhead
    pose: str = ""                  # 人物姿态描述
    camera_motion: str = ""         # 运镜描述
    prompt: str = ""                # 该镜头用于 I2V 的完整 prompt
    first_frame_path: str = ""      # 首帧图片路径

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ----------------------------------------------------------------------
# 镜头分析器
# ----------------------------------------------------------------------

class ShotAnalyzer:
    """
    模板视频镜头分析器。

    流程:
      detect_shots()  -> 用 FFmpeg 场景检测得到镜头边界
      analyze_shots() -> 抽首帧 + 视觉模型分析景别/姿态/运镜
    """

    # 景别关键词到标准标签的映射（视觉模型输出归一化用）
    FRAMING_ALIASES = {
        "全身": "full_body", "全身景": "full_body", "full body": "full_body",
        "full_body": "full_body", "fullbody": "full_body",
        "半身": "half_body", "半身景": "half_body", "half body": "half_body",
        "half_body": "half_body", "halfbody": "half_body",
        "特写": "closeup", "近景特写": "closeup", "closeup": "closeup",
        "close_up": "closeup", "close-up": "closeup",
        "俯拍": "overhead", "俯视": "overhead", "俯拍全身": "overhead",
        "overhead": "overhead", "top_down": "overhead", "topdown": "overhead",
        "仰拍": "low_angle", "low_angle": "low_angle",
    }

    def __init__(
        self,
        client: Optional[APIClient] = None,
        model: str = "doubao-seed-2.0-pro",
        ffmpeg_path: str = "ffmpeg",
        ffprobe_path: str = "ffprobe",
    ):
        self.client = client or create_vision_client()
        self.model = model
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path

    # ------------------------------------------------------------------
    # 公开接口
    # ------------------------------------------------------------------

    def detect_shots(
        self,
        video_path: Union[str, Path],
        threshold: float = 0.3,
    ) -> List[Shot]:
        """
        用 FFmpeg 场景检测切分镜头。

        Args:
            video_path: 模板视频路径
            threshold: 场景切换检测阈值 (0~1)，越小越敏感，默认 0.3

        Returns:
            Shot 列表（仅含 index/start/end/duration，景别等留空）
        """
        video_path = Path(video_path)
        if not video_path.exists():
            raise FileNotFoundError(f"视频不存在: {video_path}")

        duration = self._get_video_duration(video_path)
        if duration <= 0:
            raise ValueError(f"无法获取视频时长: {video_path}")

        # 场景检测：showinfo 输出 pts_time
        cmd = [
            self.ffmpeg_path,
            "-i", str(video_path),
            "-filter:v", f"select='gt(scene,{threshold})',showinfo",
            "-f", "null", "-",
        ]
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            encoding="utf-8", errors="ignore",
        )
        # showinfo 信息在 stderr
        cut_times = []
        for line in result.stderr.splitlines():
            if "showinfo" in line and "pts_time" in line:
                m = re.search(r"pts_time:([0-9.]+)", line)
                if m:
                    t = float(m.group(1))
                    if 0.05 < t < duration - 0.05:  # 忽略首尾边界噪声
                        cut_times.append(t)

        # 构建镜头边界：[0, cut1, cut2, ..., duration]
        cut_times = sorted(set(cut_times))
        boundaries = [0.0] + cut_times + [duration]

        shots = []
        for i in range(len(boundaries) - 1):
            start = boundaries[i]
            end = boundaries[i + 1]
            dur = round(end - start, 3)
            if dur < 0.1:  # 过短的噪声片段跳过
                continue
            shots.append(Shot(
                index=len(shots) + 1,
                start=round(start, 3),
                end=round(end, 3),
                duration=dur,
            ))

        # 如果没检测到任何切镜，整段作为一个镜头
        if not shots:
            shots = [Shot(index=1, start=0.0, end=round(duration, 3),
                          duration=round(duration, 3))]

        logger.info(f"场景检测完成: {len(shots)} 个镜头 "
                    f"(阈值={threshold}, 总时长={duration:.2f}s)")
        for s in shots:
            logger.info(f"  镜头{s.index}: {s.start:.2f}s -> {s.end:.2f}s "
                        f"({s.duration:.2f}s)")
        return shots

    def analyze_shots(
        self,
        video_path: Union[str, Path],
        shots: List[Shot],
        temp_dir: Optional[Union[str, Path]] = None,
    ) -> List[Shot]:
        """
        抽取每个镜头首帧并用视觉模型分析景别/姿态/运镜。

        Args:
            video_path: 模板视频路径
            shots: detect_shots 返回的镜头列表
            temp_dir: 首帧图片临时存放目录

        Returns:
            更新后的 shots（填充 framing/pose/camera_motion/prompt/first_frame_path）
        """
        video_path = Path(video_path)
        tmp = Path(temp_dir) if temp_dir else Path(tempfile.mkdtemp(prefix="shots_"))
        tmp.mkdir(parents=True, exist_ok=True)

        # 1. 抽取每个镜头的首帧
        for shot in shots:
            frame_path = tmp / f"shot_{shot.index:02d}_first.jpg"
            # 首帧取镜头起始 +0.04s（避免落到上一镜头末尾）
            ts = shot.start + 0.04
            cmd = [
                self.ffmpeg_path, "-y",
                "-ss", str(ts),
                "-i", str(video_path),
                "-vframes", "1",
                "-q:v", "2",
                "-pix_fmt", "yuvj420p",
                str(frame_path),
            ]
            r = subprocess.run(cmd, capture_output=True, text=True,
                               encoding="utf-8", errors="ignore")
            if r.returncode != 0 or not frame_path.exists():
                raise RuntimeError(f"抽取镜头{shot.index}首帧失败: {r.stderr[:300]}")
            shot.first_frame_path = str(frame_path)

        # 2. 视觉模型批量分析
        analysis = self._analyze_frames_with_vision(shots)
        for shot, info in zip(shots, analysis):
            shot.framing = info.get("framing", "full_body")
            shot.pose = info.get("pose", "")
            shot.camera_motion = info.get("camera_motion", "")
            shot.prompt = self._build_shot_prompt(shot)

        logger.info(f"镜头分析完成: {len(shots)} 个镜头")
        for s in shots:
            logger.info(f"  镜头{s.index}: 景别={s.framing}, 时长={s.duration:.2f}s")
        return shots

    def analyze(self, video_path: Union[str, Path], threshold: float = 0.3,
                temp_dir: Optional[Union[str, Path]] = None) -> List[Shot]:
        """便捷方法：检测 + 分析一步到位。"""
        shots = self.detect_shots(video_path, threshold)
        return self.analyze_shots(video_path, shots, temp_dir)

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _get_video_duration(self, video_path: Path) -> float:
        cmd = [
            self.ffprobe_path, "-v", "quiet",
            "-print_format", "json",
            "-show_format", str(video_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True,
                                encoding="utf-8", errors="ignore")
        if result.returncode != 0:
            return 0.0
        try:
            data = json.loads(result.stdout)
            return float(data.get("format", {}).get("duration", 0))
        except Exception as e:
            logger.warning(f"解析视频时长失败: {e}")
            return 0.0

    def _analyze_frames_with_vision(self, shots: List[Shot]) -> List[Dict[str, str]]:
        """
        调用多模态视觉模型，一次性分析所有镜头首帧。

        返回每个镜头的 {framing, pose, camera_motion}。
        """
        import io
        import base64

        # 构造多图消息：text 指令 + 每镜头首帧
        content: List[Dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    "这是一段电商服装展示视频按切镜分段的各镜头首帧（按顺序编号 1~N）。"
                    "请逐镜头分析并输出结构化信息，严格按以下格式，每个镜头一行，"
                    "不要额外解释：\n"
                    "镜头N: 景别 | 姿态 | 运镜\n\n"
                    "景别从以下选项选一个：全身 / 半身 / 特写 / 俯拍 / 仰拍\n"
                    "姿态：简述模特身体朝向、头部、手部姿态（15字内）\n"
                    "运镜：简述镜头运动方式，如 固定 / 推近 / 拉远 / 平移 / 环绕（10字内）"
                ),
            }
        ]
        for shot in shots:
            img = Image.open(shot.first_frame_path)
            if img.mode != "RGB":
                img = img.convert("RGB")
            img.thumbnail((512, 512))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            b64 = base64.b64encode(buf.getvalue()).decode()
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "low"},
            })

        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": content}],
            "max_tokens": 800,
            "temperature": 0.2,
        }
        logger.info(f"调用视觉模型分析 {len(shots)} 个镜头首帧: {self.model}")
        resp = self.client.post("/chat/completions", payload)
        raw_text = resp["choices"][0]["message"]["content"].strip()
        logger.debug(f"视觉模型原始输出:\n{raw_text}")

        return self._parse_vision_output(raw_text, len(shots))

    def _parse_vision_output(self, text: str, count: int) -> List[Dict[str, str]]:
        """
        解析视觉模型输出，格式：镜头N: 景别 | 姿态 | 运镜
        """
        results = []
        lines = text.strip().splitlines()
        # 建立索引到行的映射
        line_map: Dict[int, str] = {}
        for line in lines:
            m = re.match(r"^\s*镜头\s*(\d+)\s*[:：]\s*(.+)$", line)
            if m:
                idx = int(m.group(1))
                line_map[idx] = m.group(2).strip()

        for i in range(1, count + 1):
            line = line_map.get(i, "")
            parts = [p.strip() for p in re.split(r"[|｜]", line)]
            framing_raw = parts[0] if len(parts) > 0 else ""
            pose = parts[1] if len(parts) > 1 else ""
            camera = parts[2] if len(parts) > 2 else ""

            framing = self._normalize_framing(framing_raw)
            results.append({
                "framing": framing,
                "pose": pose,
                "camera_motion": camera,
            })
        return results

    def _normalize_framing(self, raw: str) -> str:
        """把视觉模型输出的景别归一化为标准标签。"""
        s = raw.strip().lower().replace(" ", "_")
        # 精确匹配
        if s in self.FRAMING_ALIASES:
            return self.FRAMING_ALIASES[s]
        # 模糊匹配：包含关键词
        for keyword, label in self.FRAMING_ALIASES.items():
            if keyword in raw:
                return label
        return "full_body"  # 兜底

    def _build_shot_prompt(self, shot: Shot) -> str:
        """
        根据镜头分析结果构造该镜头用于 I2V 的 prompt。

        prompt 包含：景别说明 + 模板姿态 + 运镜 + 电商风格约束。
        """
        framing_desc = {
            "full_body": "全身构图展示",
            "half_body": "半身构图展示（腰部以上）",
            "closeup": "特写构图展示（头肩部）",
            "overhead": "俯拍全身构图展示",
            "low_angle": "仰拍构图展示",
        }.get(shot.framing, "全身构图展示")

        parts = [f"{framing_desc}。"]
        if shot.pose:
            parts.append(f"模特姿态：{shot.pose}。")
        if shot.camera_motion:
            parts.append(f"运镜：{shot.camera_motion}。")
        parts.append("动作自然流畅，保持该镜头的构图与节奏，白色简洁背景，"
                     "柔和均匀面光，专业电商时尚摄影风格，4k超写实质感。")

        prompt = "".join(parts)
        shot.prompt = prompt
        return prompt


# ----------------------------------------------------------------------
# 便捷函数
# ----------------------------------------------------------------------

def analyze_template_video(
    video_path: Union[str, Path],
    threshold: float = 0.3,
    model: str = "doubao-seed-2.0-pro",
    temp_dir: Optional[Union[str, Path]] = None,
) -> List[Shot]:
    """便捷函数：一步分析模板视频，返回镜头清单。"""
    analyzer = ShotAnalyzer(model=model)
    return analyzer.analyze(video_path, threshold=threshold, temp_dir=temp_dir)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    print("ShotAnalyzer 模块已加载")
    print("使用示例:")
    print("  from shot_analyzer import analyze_template_video")
    print("  shots = analyze_template_video('模板视频.mp4')")
    print("  for s in shots:")
    print("      print(s.index, s.framing, s.duration, s.prompt)")
