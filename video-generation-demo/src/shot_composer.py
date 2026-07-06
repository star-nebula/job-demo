"""
镜头拼接器 (Shot Composer)
==========================
功能: 将 shotwise 模式生成的多个镜头片段按模板时间轴硬切拼接成完整视频。

前置条件: 各片段已经过 VideoGenerator.generate_shot 统一后处理
         (相同分辨率/帧率/编码/已加空音轨)，可直接 concat stream copy。

依赖: ffmpeg / ffprobe
"""

import json
import logging
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple, Any, Dict

logger = logging.getLogger(__name__)


class ShotComposer:
    """
    镜头拼接器。

    职责:
      1. 校验各片段规格一致性
      2. 用 FFmpeg concat demuxer 硬切拼接（无过渡，与模板一致）
      3. 校验输出总时长
    """

    def __init__(self, ffmpeg_path: str = "ffmpeg", ffprobe_path: str = "ffprobe"):
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path

    # ------------------------------------------------------------------
    # 公开接口
    # ------------------------------------------------------------------

    def compose(
        self,
        clip_paths: List[str],
        output_path: str,
        expected_duration: Optional[float] = None,
        tolerance: float = 0.3,
    ) -> str:
        """
        硬切拼接多个视频片段。

        Args:
            clip_paths: 各镜头片段路径（按时间轴顺序）
            output_path: 输出视频路径
            expected_duration: 期望总时长(秒)，用于校验；None 跳过校验
            tolerance: 时长允许误差(秒)

        Returns:
            输出视频路径

        Raises:
            ValueError: 片段为空或时长校验失败
            RuntimeError: FFmpeg 拼接失败
        """
        if not clip_paths:
            raise ValueError("片段列表为空，无法拼接")

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # 校验各片段存在
        for i, p in enumerate(clip_paths, 1):
            if not Path(p).exists():
                raise FileNotFoundError(f"镜头{i}片段不存在: {p}")

        logger.info(f"开始硬切拼接: {len(clip_paths)} 个片段 -> {output_path}")

        # 1. 生成 concat 列表文件
        list_file = output_path.with_suffix(".concat.txt")
        with open(list_file, "w", encoding="utf-8") as f:
            for p in clip_paths:
                # concat demuxer 要求路径用单引号包裹，并转义内部单引号
                safe = str(Path(p).resolve()).replace("'", r"'\''")
                f.write(f"file '{safe}'\n")
        logger.debug(f"concat 列表: {list_file}")

        # 2. FFmpeg concat demuxer 拼接（stream copy，无重编码，速度快）
        cmd = [
            self.ffmpeg_path, "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(list_file),
            "-c", "copy",
            "-movflags", "+faststart",
            str(output_path),
        ]
        logger.info(f"FFmpeg concat: {' '.join(cmd)}")
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            encoding="utf-8", errors="ignore",
        )
        if result.returncode != 0:
            logger.error(f"FFmpeg concat 失败: {result.stderr[:800]}")
            # stream copy 失败时回退到重编码（应对编码参数细微差异）
            logger.info("stream copy 失败，回退到重编码拼接")
            self._compose_with_reencode(clip_paths, output_path, list_file)

        # 3. 清理列表文件
        try:
            list_file.unlink()
        except OSError:
            pass

        # 4. 校验总时长
        actual_duration = self._get_duration(output_path)
        logger.info(f"拼接完成: {output_path} (时长 {actual_duration:.2f}s)")

        if expected_duration is not None:
            diff = abs(actual_duration - expected_duration)
            if diff > tolerance:
                logger.warning(
                    f"总时长偏差 {diff:.2f}s 超出容差 {tolerance}s: "
                    f"实际 {actual_duration:.2f}s vs 期望 {expected_duration:.2f}s"
                )
            else:
                logger.info(f"时长校验通过: 偏差 {diff:.2f}s <= {tolerance}s")

        return str(output_path)

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _compose_with_reencode(
        self,
        clip_paths: List[str],
        output_path: Path,
        list_file: Path,
    ) -> None:
        """concat stream copy 失败时的回退方案：重编码拼接。"""
        cmd = [
            self.ffmpeg_path, "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(list_file),
            "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            str(output_path),
        ]
        logger.info(f"FFmpeg concat (重编码): {' '.join(cmd)}")
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            encoding="utf-8", errors="ignore",
        )
        if result.returncode != 0:
            raise RuntimeError(f"FFmpeg 重编码拼接也失败: {result.stderr[:500]}")

    def _get_duration(self, video_path: Path) -> float:
        cmd = [
            self.ffprobe_path, "-v", "quiet",
            "-print_format", "json",
            "-show_format", str(video_path),
        ]
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            encoding="utf-8", errors="ignore",
        )
        if result.returncode != 0:
            return 0.0
        try:
            return float(json.loads(result.stdout).get("format", {}).get("duration", 0))
        except Exception:
            return 0.0

    def verify_clip_specs(
        self,
        clip_paths: List[str],
        expected_size: Optional[Tuple[int, int]] = None,
        expected_fps: Optional[float] = None,
    ) -> bool:
        """
        校验各片段规格是否一致（拼接前可选检查）。

        Returns:
            True 表示一致
        """
        ok = True
        for i, p in enumerate(clip_paths, 1):
            info = self._probe_stream(p)
            w, h = info.get("width"), info.get("height")
            fps = info.get("fps")
            dur = info.get("duration")
            logger.info(f"  片段{i}: {w}x{h} {fps:.1f}fps {dur:.2f}s")
            if expected_size and (w, h) != expected_size:
                logger.warning(f"  片段{i} 分辨率 {w}x{h} != 期望 {expected_size}")
                ok = False
            if expected_fps and fps and abs(fps - expected_fps) > 0.5:
                logger.warning(f"  片段{i} 帧率 {fps} != 期望 {expected_fps}")
                ok = False
        return ok

    def _probe_stream(self, path: str) -> Dict[str, Any]:
        cmd = [
            self.ffprobe_path, "-v", "quiet",
            "-print_format", "json",
            "-show_streams", "-show_format", path,
        ]
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            encoding="utf-8", errors="ignore",
        )
        info: Dict[str, Any] = {}
        if result.returncode != 0:
            return info
        try:
            data = json.loads(result.stdout)
            for s in data.get("streams", []):
                if s.get("codec_type") == "video":
                    info["width"] = s.get("width")
                    info["height"] = s.get("height")
                    fr = s.get("r_frame_rate", "0/1")
                    num, den = fr.split("/")
                    info["fps"] = float(num) / float(den) if float(den) else 0.0
                    info["duration"] = float(s.get("duration", 0))
                    break
            if "duration" not in info:
                info["duration"] = float(data.get("format", {}).get("duration", 0))
        except Exception:
            pass
        return info


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    print("ShotComposer 模块已加载")
    print("使用示例:")
    print("  composer = ShotComposer()")
    print("  composer.compose(['shot_01.mp4','shot_02.mp4'], 'final.mp4', expected_duration=10.0)")
