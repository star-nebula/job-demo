"""
视频生成引擎模块 (Video Generator)
===================================
功能: 图生视频(I2V) / 多模态参考生视频(V2V)，支持 火山方舟 Seedance 2.0 平台
依赖: ffmpeg, requests, PIL
"""

import os
import io
import base64
import time
import logging
import subprocess
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple
from PIL import Image

from api_client import APIClient, create_seedance_client
from image_preprocessor import ImagePreprocessor

logger = logging.getLogger(__name__)


class VideoGenerator:
    """
    AI 视频生成引擎。

    职责:
    1. 接收输入图片、prompt 和可选的参考视频，调用 AI 视频生成 API
    2. 轮询任务状态，下载结果
    3. 使用 FFmpeg 后处理（格式统一、尺寸调整、帧率修正）

    支持平台:
    - seedance: 火山方舟 doubao-seedance-2.0（默认，支持多模态参考 V2V）
    - jimeng: 即梦/Seedance 别名
    """

    # 各平台特有参数默认值
    PLATFORM_DEFAULTS = {
        "seedance": {
            "model": "doubao-seedance-1.5-pro",
            "duration": 10,
            "resolution": "720p",
            "ratio": "9:16",
        },
    }

    def __init__(
        self,
        provider: str = "seedance",
        client: Optional[APIClient] = None,
        ffmpeg_path: str = "ffmpeg",
    ):
        """
        Args:
            provider: 视频生成平台 (seedance / jimeng)
            client: API 客户端（优先使用，否则自动创建）
            ffmpeg_path: ffmpeg 可执行文件路径
        """
        self.provider = provider.lower()
        if self.provider == "jimeng":
            self.provider = "seedance"  # 即梦与 Seedance 使用同一套实现

        self.ffmpeg_path = ffmpeg_path
        self.preprocessor = ImagePreprocessor()

        if client:
            self.client = client
        elif self.provider == "seedance":
            self.client = create_seedance_client()
        else:
            raise ValueError(f"不支持的视频平台: {provider}，当前仅支持 seedance")

    # ------------------------------------------------------------------
    # 核心接口
    # ------------------------------------------------------------------

    def generate_from_image(
        self,
        image_path: str,
        prompt: str,
        output_path: str,
        target_size: Tuple[int, int] = (720, 1280),
        target_fps: int = 25,
        target_duration: int = 10,
        reference_video_path: Optional[str] = None,
        **kwargs,
    ) -> str:
        """
        图生视频 (Image-to-Video)，支持多模态参考视频输入 (V2V)。

        Args:
            image_path: 输入图片路径（换装结果图）
            prompt: 运动描述 prompt
            output_path: 输出视频路径
            target_size: 目标分辨率 (width, height)
            target_fps: 目标帧率
            target_duration: 目标时长(秒)
            reference_video_path: 可选，参考视频路径（用于 Seedance 2.0 多模态参考 V2V）
            **kwargs: 平台特有参数
                - seedance: ratio, resolution, generate_audio, sample_count

        Returns:
            输出视频路径
        """
        logger.info(f"开始图生视频: {image_path} -> {output_path}")
        logger.info(f"目标规格: {target_size[0]}x{target_size[1]} @ {target_fps}fps, {target_duration}s")

        # 1. 预处理图片
        img = self.preprocessor.load_and_validate(image_path)
        img_b64 = self.preprocessor.to_base64(img)

        # 准备参考视频（如果提供）
        ref_video_url = None
        if reference_video_path:
            ref_video_url = self._resolve_reference_video(reference_video_path)

        # 2. 调用 Seedance API
        if self.provider == "seedance":
            raw_video = self._generate_seedance_i2v(
                image_b64=img_b64,
                prompt=prompt,
                target_duration=target_duration,
                reference_video_url=ref_video_url,
                **kwargs,
            )
        else:
            raise NotImplementedError(f"平台图生视频未实现: {self.provider}")

        # 3. 保存原始视频
        raw_path = str(Path(output_path).with_suffix(".raw.mp4"))
        with open(raw_path, "wb") as f:
            f.write(raw_video)

        # 4. FFmpeg 后处理
        self._postprocess_video(raw_path, output_path, target_size, target_fps, target_duration)

        # 5. 清理临时文件
        os.remove(raw_path)

        logger.info(f"视频生成完成: {output_path}")
        return output_path

    # ------------------------------------------------------------------
    # shotwise 模式：单镜头生成（固定 2s + 精确裁剪到镜头时长）
    # ------------------------------------------------------------------

    # Seedance 最短生成时长(秒)；短于此值无法提交任务
    SEEDANCE_MIN_DURATION = 2

    def generate_shot(
        self,
        image_path: str,
        prompt: str,
        output_path: str,
        shot_duration: float,
        target_size: Tuple[int, int] = (720, 1280),
        target_fps: int = 25,
        **kwargs,
    ) -> str:
        """
        生成单个镜头片段（shotwise 模式专用）。

        时长策略（保证 1:1 复刻模板各镜头时长）：
          - 镜头时长 < 2s: 请求生成 2s（Seedance 最短），后处理裁剪到目标时长
          - 镜头时长 ≥ 2s: 请求生成 ceil(镜头时长) 秒（向上取整到 Seedance
            支持的整数秒，范围 2~12），后处理裁剪到精确目标时长

        Args:
            image_path: 该镜头的首帧图（已按景别裁剪好）
            prompt: 该镜头的运动/景别描述 prompt
            output_path: 输出视频路径
            shot_duration: 该镜头的目标时长(秒)，来自模板切镜分析
            target_size: 输出分辨率
            target_fps: 输出帧率

        Returns:
            输出视频路径
        """
        if shot_duration <= 0:
            raise ValueError(f"镜头时长必须 > 0: {shot_duration}")

        import math
        # Seedance durationSeconds 建议整数秒，范围 2~12
        gen_duration = max(self.SEEDANCE_MIN_DURATION,
                           min(12, math.ceil(shot_duration)))
        if gen_duration < shot_duration:
            # 理论上 ceil 后不会出现，但兜底：保证生成时长 >= 目标时长
            gen_duration = min(12, math.ceil(shot_duration + 0.5))

        logger.info(f"生成镜头片段: {image_path} -> {output_path}")
        logger.info(f"目标时长: {shot_duration:.2f}s (请求生成 {gen_duration}s 后裁剪)")

        # 1. 预处理首帧图
        img = self.preprocessor.load_and_validate(image_path)
        img_b64 = self.preprocessor.to_base64(img)

        # 2. 调用 Seedance，请求足够覆盖目标时长的整数秒
        raw_video = self._generate_seedance_i2v(
            image_b64=img_b64,
            prompt=prompt,
            target_duration=gen_duration,
            **kwargs,
        )

        # 3. 保存原始视频
        raw_path = str(Path(output_path).with_suffix(".raw.mp4"))
        with open(raw_path, "wb") as f:
            f.write(raw_video)

        # 4. 后处理：统一规格 + 精确裁剪到 shot_duration
        self._postprocess_video(
            raw_path, output_path, target_size, target_fps,
            target_duration=gen_duration,
            trim_duration=shot_duration,
        )

        # 5. 清理临时文件
        os.remove(raw_path)

        logger.info(f"镜头片段生成完成: {output_path} ({shot_duration:.2f}s)")
        return output_path

    # ------------------------------------------------------------------
    # 平台实现：火山方舟 Seedance
    # ------------------------------------------------------------------

    def _generate_seedance_i2v(
        self,
        image_b64: str,
        prompt: str,
        target_duration: int = 10,
        ratio: str = "9:16",
        resolution: str = "720p",
        generate_audio: bool = False,
        sample_count: int = 1,
        reference_video_url: Optional[str] = None,
        **kwargs,
    ) -> bytes:
        """
        火山方舟 Seedance 图生视频 / 多模态参考生视频。

        API 端点: POST /contents/generations/tasks
        API 文档: https://www.volcengine.com/docs/82379/1520757

        参数说明:
        - model: 模型接入点 ID，如 doubao-seedance-2-0-260128
        - content: 输入内容数组，支持 text + image_url(reference_image) + video_url(reference_video)
        - parameters:
            - durationSeconds: 视频时长（秒），建议 2~12
            - aspectRatio: 9:16 / 16:9 / 1:1
            - resolution: 480p / 720p / 1080p
            - generateAudio: 是否生成音频
            - sampleCount: 输出视频数量 1~4
            - negativePrompt: 反向提示词
        """
        defaults = self.PLATFORM_DEFAULTS["seedance"]
        model = kwargs.get("model", defaults["model"])

        # Seedance 建议时长 2~12 秒，这里做边界收敛
        duration = max(2, min(target_duration, 12))

        # 兼容性检查：V2V（参考视频）仅 Seedance 2.0 系列支持
        if reference_video_url and not any(v in model for v in ("seedance-2", "seedance_2")):
            raise ValueError(
                f"多模态参考视频(V2V)仅 Seedance 2.0 系列支持，当前模型: {model}\n"
                f"请使用 --seedance-model doubao-seedance-2-0-260128 或在 .env 中设置 SEEDANCE_MODEL=doubao-seedance-2-0-260128"
            )

        # 多模态参考：当传入参考视频时，图片角色为 reference_image（不能与 first_frame 混用）
        final_prompt = prompt
        if reference_video_url:
            image_role = "reference_image"
            final_prompt = (
                "以传入的图片作为人物形象参考，复刻参考视频的运镜方式与人物动作节奏进行生成。"
                f"具体要求：{prompt}"
            )
        else:
            image_role = "first_frame"

        content: List[Dict[str, Any]] = [
            {
                "type": "text",
                "text": final_prompt,
            },
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{image_b64}",
                },
                "role": image_role,
            },
        ]

        if reference_video_url:
            content.append({
                "type": "video_url",
                "video_url": {
                    "url": reference_video_url,
                },
                "role": "reference_video",
            })
            logger.info("已附加参考视频（多模态参考 V2V）")

        payload: Dict[str, Any] = {
            "model": model,
            "content": content,
            "parameters": {
                "durationSeconds": duration,
                "aspectRatio": ratio or defaults["ratio"],
                "resolution": resolution or defaults["resolution"],
                "generateAudio": generate_audio,
                "sampleCount": max(1, min(sample_count, 4)),
                "negativePrompt": kwargs.get("negative_prompt", ""),
                "seed": kwargs.get("seed", -1),
            },
        }

        logger.info(
            f"提交 Seedance 图生视频任务: "
            f"model={payload['model']}, duration={duration}, ratio={ratio}, resolution={resolution}, "
            f"v2v={reference_video_url is not None}"
        )
        resp = self.client.post("/contents/generations/tasks", payload)

        task_id = resp.get("task_id") or resp.get("id")
        if not task_id:
            raise RuntimeError(f"Seedance 未返回 task_id: {resp}")

        logger.info(f"Seedance 任务提交: task_id={task_id}")
        return self._poll_seedance_task(task_id)

    def _poll_seedance_task(self, task_id: str, timeout: int = 600) -> bytes:
        """轮询 Seedance 任务状态并下载视频。"""
        start_time = time.time()
        interval = 5

        while time.time() - start_time < timeout:
            resp = self.client.get(f"/contents/generations/tasks/{task_id}")

            data = resp.get("data", resp)
            status = str(data.get("status", "")).upper()

            if status in ("SUCCEEDED", "SUCCESS", "SUCCEED"):
                video_url = self._extract_seedance_video_url(data)
                if not video_url:
                    raise RuntimeError(f"Seedance 任务完成但未返回视频 URL: {resp}")

                logger.info(f"Seedance 任务完成，下载视频: {video_url[:60]}...")
                video_resp = self.client.session.get(video_url, timeout=120)
                video_resp.raise_for_status()
                return video_resp.content

            elif status in ("FAILED", "ERROR", "FAIL"):
                raise RuntimeError(f"Seedance 任务失败: {resp}")

            logger.debug(f"Seedance 任务状态: {status}, 等待 {interval}s...")
            time.sleep(interval)

        raise TimeoutError(f"Seedance 任务超时: task_id={task_id}")

    def _extract_seedance_video_url(self, data: Dict) -> Optional[str]:
        """从 Seedance 返回数据中提取视频下载 URL。"""
        content = data.get("content", {})
        if isinstance(content, dict):
            url = content.get("video_url")
            if url and isinstance(url, str):
                return url
        # 兼容其他可能路径
        for key in ("video_url", "video_url"):
            url = data.get(key)
            if url and isinstance(url, str):
                return url
        return None

    @staticmethod
    def _video_to_base64(video_path: str) -> str:
        """将本地视频文件转为 base64 字符串（仅用于兼容旧调用，V2V 已改用 Files API）。"""
        path = Path(video_path)
        if not path.exists():
            raise FileNotFoundError(f"参考视频不存在: {video_path}")

        with open(path, "rb") as f:
            data = f.read()
        return base64.b64encode(data).decode("utf-8")

    def _resolve_reference_video(self, video_path: str) -> str:
        """
        将参考视频解析为 Seedance 2.0 可用的 URL。

        - 如果传入的是公网 URL（http/https 开头），直接返回
        - 如果传入的是本地文件路径，通过 Files API 上传，返回 asset://{file_id}
        """
        if video_path.startswith(("http://", "https://")):
            return video_path

        path = Path(video_path)
        if not path.exists():
            raise FileNotFoundError(f"参考视频不存在: {video_path}")

        return self._upload_to_ark(str(path))

    def _upload_to_ark(self, file_path: str, purpose: str = "user_data") -> str:
        """
        通过火山方舟 Files API 上传文件，返回 asset://{file_id}。

        Files API 文档: https://www.volcengine.com/docs/82379/1873424
        上传后需轮询文件状态，等待变为 active 后才能使用。
        """
        import time

        path = Path(file_path)
        size_mb = path.stat().st_size / (1024 * 1024)
        logger.info(f"上传文件到 Files API: {path.name} ({size_mb:.1f}MB)")

        # 上传文件
        upload_url = f"{self.client.base_url}/files"
        headers = {"Authorization": f"Bearer {self.client.api_key}"}
        with open(path, "rb") as f:
            resp = self.client.session.post(
                upload_url,
                headers=headers,
                files={"file": (path.name, f, "video/mp4")},
                data={"purpose": purpose},
                timeout=120,
            )
        resp.raise_for_status()
        file_info = resp.json()
        file_id = file_info.get("id")
        if not file_id:
            raise RuntimeError(f"Files API 上传失败，未返回 file_id: {file_info}")

        logger.info(f"文件已上传: file_id={file_id}, status={file_info.get('status')}")

        # 轮询文件状态，等待变为 active
        status_url = f"{self.client.base_url}/files/{file_id}"
        max_wait = 60
        for i in range(max_wait):
            resp = self.client.session.get(status_url, headers=headers, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            status = data.get("status", "")
            logger.debug(f"文件处理状态: {status} ({i+1}/{max_wait})")
            if status == "active":
                logger.info(f"文件处理完成: asset://{file_id}")
                return f"asset://{file_id}"
            elif status == "failed":
                error = data.get("error", {})
                raise RuntimeError(
                    f"文件处理失败: {error.get('code', 'unknown')} - {error.get('message', '')}"
                )
            time.sleep(1)

        raise TimeoutError(f"文件处理超时（{max_wait}s）: file_id={file_id}")

    # ------------------------------------------------------------------
    # 视频后处理
    # ------------------------------------------------------------------

    def _postprocess_video(
        self,
        input_path: str,
        output_path: str,
        target_size: Tuple[int, int],
        target_fps: int,
        target_duration: int,
        trim_duration: Optional[float] = None,
    ) -> None:
        """
        FFmpeg 视频后处理。

        标准化输出规格:
        - 强制分辨率
        - 强制帧率
        - H.264 编码
        - AAC 音频（即使输入无声也会添加空音轨，保证兼容性）

        Args:
            trim_duration: 可选，硬裁剪输出时长(秒)。当生成时长 > 目标镜头时长
                           时用于精确截断（如 Seedance 最短生成 2s，但镜头只需
                           0.88s）。None 时不裁剪（保持原行为，靠 -shortest）。
        """
        w, h = target_size

        cmd = [
            self.ffmpeg_path,
            "-y",
            "-i", input_path,
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
            "-vf",
            f"scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},"
            f"fps={target_fps}",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-c:a", "aac",
            "-b:a", "128k",
        ]
        # 精确时长控制：trim 优先，否则用 -shortest 保持原行为
        if trim_duration is not None and trim_duration > 0:
            cmd += ["-t", f"{trim_duration:.3f}"]
        else:
            cmd += ["-shortest"]
        cmd += ["-movflags", "+faststart", output_path]

        logger.info(f"FFmpeg 后处理: {' '.join(cmd)}")

        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )

        if result.returncode != 0:
            logger.error(f"FFmpeg 失败: {result.stderr}")
            raise RuntimeError(f"视频后处理失败: {result.stderr[:500]}")

        logger.info(f"FFmpeg 后处理完成: {output_path}")

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------

    @staticmethod
    def analyze_video(video_path: str) -> Dict[str, Any]:
        """分析视频文件元数据。"""
        import json

        cmd = [
            "ffprobe", "-v", "quiet",
            "-print_format", "json",
            "-show_format", "-show_streams",
            video_path,
        ]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        if result.returncode != 0:
            return {"error": result.stderr}

        data = json.loads(result.stdout)

        info = {}
        for stream in data.get("streams", []):
            if stream["codec_type"] == "video":
                info["video"] = {
                    "codec": stream.get("codec_name"),
                    "width": stream.get("width"),
                    "height": stream.get("height"),
                    "fps": eval(stream.get("r_frame_rate", "0/1")),
                    "duration": float(stream.get("duration", 0)),
                }
            elif stream["codec_type"] == "audio":
                info["audio"] = {
                    "codec": stream.get("codec_name"),
                    "sample_rate": stream.get("sample_rate"),
                }

        info["format"] = {
            "duration": float(data.get("format", {}).get("duration", 0)),
            "size": int(data.get("format", {}).get("size", 0)),
            "bitrate": int(data.get("format", {}).get("bit_rate", 0)),
        }

        return info


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("VideoGenerator 模块已加载")
    print("使用示例:")
    print("  generator = VideoGenerator(provider='seedance')")
    print("  generator.generate_from_image(")
    print("      image_path='tryon_result.jpg',")
    print("      prompt='模特缓慢转身展示服装细节',")
    print("      output_path='final_video.mp4'")
    print("  )")
