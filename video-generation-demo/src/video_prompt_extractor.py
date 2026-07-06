"""
视频描述提取模块 (Video Prompt Extractor)
==========================================
功能: 从模板视频中提取关键帧，并通过多模态大模型生成动作/运镜描述。
依赖: ffmpeg, PIL, requests
"""

import io
import base64
import json
import logging
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Dict, Any, Union
from PIL import Image

from api_client import APIClient, create_vision_client

logger = logging.getLogger(__name__)


class VideoPromptExtractor:
    """
    视频 Prompt 提取器。

    流程:
    1. 使用 FFmpeg 从模板视频中抽取关键帧
    2. 将关键帧编码为 base64
    3. 调用多模态 LLM 分析动作、运镜、场景、风格
    4. 返回结构化描述文本
    """

    def __init__(
        self,
        client: Optional[APIClient] = None,
        model: str = "doubao-seed-2.0-pro",
        ffmpeg_path: str = "ffmpeg",
        num_frames: int = 8,
    ):
        """
        Args:
            client: 多模态 LLM 客户端（默认 create_vision_client）
            model: 视觉模型名称
            ffmpeg_path: ffmpeg 可执行文件路径
            num_frames: 从视频中抽取的帧数（默认 8）
        """
        self.client = client or create_vision_client()
        self.model = model
        self.ffmpeg_path = ffmpeg_path
        self.num_frames = num_frames

    # ------------------------------------------------------------------
    # 公开接口
    # ------------------------------------------------------------------

    def extract_prompt(
        self,
        video_path: Union[str, Path],
        prompt_template: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        从视频中提取结构化 Prompt。

        Args:
            video_path: 模板视频路径
            prompt_template: 自定义分析 Prompt 模板

        Returns:
            {
                "raw_prompt": "模型原始输出",
                "motion_prompt": "用于图生视频的运动描述",
                "camera_motion": "运镜描述",
                "scene": "场景/光线描述",
            }
        """
        video_path = Path(video_path)
        if not video_path.exists():
            raise FileNotFoundError(f"视频不存在: {video_path}")

        logger.info(f"开始从视频中提取 prompt: {video_path}")

        # 1. 抽帧
        frames = self.extract_frames(video_path, self.num_frames)
        logger.info(f"已抽取 {len(frames)} 帧用于分析")

        # 2. 调用多模态模型
        raw_prompt = self._call_vision_model(frames, prompt_template)

        # 3. 简单解析
        return self._parse_prompt(raw_prompt)

    def extract_frames(
        self,
        video_path: Union[str, Path],
        num_frames: int = 8,
    ) -> List[Image.Image]:
        """
        使用 FFmpeg 从视频中均匀抽取关键帧。

        Args:
            video_path: 视频路径
            num_frames: 抽取帧数

        Returns:
            PIL Image 列表
        """
        video_path = Path(video_path)

        # 获取视频时长
        duration = self._get_video_duration(video_path)
        if duration <= 0:
            raise ValueError(f"无法获取视频时长: {video_path}")

        # 计算抽帧时间点（均匀分布，避免取到视频末尾越界）
        if num_frames == 1:
            timestamps = [duration / 2]
        else:
            # 例如 10s 视频取 3 帧 -> 1.67s, 5.0s, 8.33s
            timestamps = [
                duration * i / num_frames + duration / (2 * num_frames)
                for i in range(num_frames)
            ]

        frames = []
        with tempfile.TemporaryDirectory() as tmpdir:
            for i, ts in enumerate(timestamps):
                output_file = Path(tmpdir) / f"frame_{i:03d}.jpg"
                cmd = [
                    self.ffmpeg_path,
                    "-y",
                    "-i", str(video_path),
                    "-ss", str(ts),
                    "-vframes", "1",
                    "-q:v", "2",
                    "-pix_fmt", "yuvj420p",
                    str(output_file),
                ]
                result = subprocess.run(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                )
                if result.returncode != 0:
                    raise RuntimeError(f"FFmpeg 抽帧失败: {result.stderr}")

                if output_file.exists():
                    img = Image.open(output_file)
                    # 转换为 RGB 并复制，避免文件句柄问题
                    if img.mode != "RGB":
                        img = img.convert("RGB")
                    frames.append(img.copy())
                    img.close()

        if not frames:
            raise RuntimeError("未能从视频中抽取任何帧")

        return frames

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _get_video_duration(self, video_path: Path) -> float:
        """获取视频时长（秒）"""
        cmd = [
            "ffprobe",
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            str(video_path),
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        if result.returncode != 0:
            logger.warning(f"ffprobe 获取时长失败: {result.stderr}")
            return 0.0

        try:
            data = json.loads(result.stdout)
            return float(data.get("format", {}).get("duration", 0))
        except Exception as e:
            logger.warning(f"解析视频时长失败: {e}")
            return 0.0

    def _call_vision_model(
        self,
        frames: List[Image.Image],
        prompt_template: Optional[str] = None,
    ) -> str:
        """
        调用多模态 LLM 分析视频帧。

        默认使用 OpenAI 兼容接口：/chat/completions
        """
        if prompt_template is None:
            prompt_template = self._default_analysis_prompt()

        # 构造 base64 图片消息
        image_contents = []
        for frame in frames:
            b64 = self._image_to_base64(frame)
            image_contents.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{b64}",
                    "detail": "low",  # 降低 token 消耗
                },
            })

        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_template},
                    *image_contents,
                ],
            }
        ]

        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": 1000,
            "temperature": 0.3,
        }

        logger.info(f"调用视觉模型: {self.model}，分析 {len(frames)} 帧")
        resp = self.client.post("/chat/completions", payload)

        try:
            content = resp["choices"][0]["message"]["content"]
            return content.strip()
        except (KeyError, IndexError) as e:
            raise RuntimeError(f"视觉模型返回格式异常: {resp}") from e

    def _default_analysis_prompt(self) -> str:
        """默认的视频分析 Prompt —— 强调运镜和动作节奏的精准复刻。"""
        return (
            "你是一位专业的 AI 视频提示词工程师。请分析这组来自同一段时尚展示视频的关键帧，"
            "生成一段高度精准的图生视频运动描述 Prompt。\n\n"
            "核心目标：让 AI 视频模型尽可能复刻原视频的运镜方式和人物动作节奏。\n\n"
            "输出结构（严格按此格式，不要解释）：\n"
            "[动作描述]：模特的具体动作、姿态变化、节奏快慢（如缓慢转身、轻微 sway、自然呼吸、手部摆放等）\n"
            "[运镜描述]：镜头的运动方式、速度、起止位置（如固定机位、缓慢推近、环绕、平移、拉远等）\n"
            "[场景光线]：背景、灯光、摄影风格（简要即可）\n\n"
            "关键原则：\n"
            "1. 优先保证运镜和动作的准确性，这是复刻视频的核心\n"
            "2. 动作描述要具体到身体部位和运动幅度\n"
            "3. 运镜描述要具体到速度（缓慢/快速/匀速）和方向\n"
            "4. 不要编造原视频中没有的动作或运镜\n"
            "5. 整体用中文描述，专业术语可夹杂英文\n"
            "6. 控制总长度在 150 字以内，突出最核心的运镜和动作关键词\n\n"
            "输出示例：\n"
            "[动作描述]：模特保持正面站姿，身体轻微 sway，双手自然垂放身侧，缓慢转头看向镜头\n"
            "[运镜描述]：镜头从腰部缓慢匀速推近至胸部特写，随后固定机位停留\n"
            "[场景光线]：白色工作室背景，柔和均匀的面光，电商时尚摄影风格"
        )

    def _image_to_base64(self, img: Image.Image, quality: int = 85) -> str:
        """将 PIL Image 转为 base64 JPEG"""
        buffer = io.BytesIO()
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.save(buffer, format="JPEG", quality=quality)
        return base64.b64encode(buffer.getvalue()).decode("utf-8")

    def _parse_prompt(self, raw_prompt: str) -> Dict[str, str]:
        """
        解析模型输出的结构化 Prompt。
        支持 [动作描述]/[运镜描述]/[场景光线] 格式，也兼容旧版纯文本格式。
        """
        import re

        result = {
            "raw_prompt": raw_prompt,
            "motion_prompt": raw_prompt,
            "camera_motion": "",
            "scene": "",
        }

        # 尝试提取结构化段落
        motion_match = re.search(r"\[动作描述\]：(.+?)(?=\n\[|$)", raw_prompt, re.DOTALL)
        camera_match = re.search(r"\[运镜描述\]：(.+?)(?=\n\[|$)", raw_prompt, re.DOTALL)
        scene_match = re.search(r"\[场景光线\]：(.+?)(?=\n\[|$)", raw_prompt, re.DOTALL)

        parts = []
        if motion_match:
            result["motion_prompt"] = motion_match.group(1).strip()
            parts.append(motion_match.group(1).strip())
        if camera_match:
            result["camera_motion"] = camera_match.group(1).strip()
            parts.append(camera_match.group(1).strip())
        if scene_match:
            result["scene"] = scene_match.group(1).strip()
            parts.append(scene_match.group(1).strip())

        # 如果成功解析到结构化内容，拼接成最终 motion_prompt
        if parts:
            result["motion_prompt"] = "，".join(parts)

        return result


# ----------------------------------------------------------------------
# 便捷函数
# ----------------------------------------------------------------------

def extract_prompt_from_video(
    video_path: Union[str, Path],
    client: Optional[APIClient] = None,
    model: str = "doubao-seed-2.0-pro",
    num_frames: int = 8,
) -> Dict[str, str]:
    """便捷函数：直接从视频提取 prompt。"""
    extractor = VideoPromptExtractor(client=client, model=model, num_frames=num_frames)
    return extractor.extract_prompt(video_path)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("VideoPromptExtractor 模块已加载")
    print("使用示例:")
    print("  from video_prompt_extractor import extract_prompt_from_video")
    print("  prompt = extract_prompt_from_video('模板视频.mp4')")
    print("  print(prompt['motion_prompt'])")
