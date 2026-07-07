"""
万相视频生成引擎 (Wan Engine)
==============================
功能: 对接阿里云万相 wan2.2-animate-mix（视频换人）、wan2.7-videoedit（指令式编辑），
      包含 FFmpeg 场景检测/分段切割/慢放补足/加速还原/拼接等全套视频处理工具。

核心能力:
  - animate-mix:  图片人物替换视频主角，保留原运镜/动作/背景
  - videoedit:    指令式人物替换，不限视角（animate-mix 失败时的回退方案）
  - shotwise:     场景检测 → 分段 → 逐段换人 → 拼接

依赖: requests, oss2（通过 oss_uploader）, ffmpeg, ffprobe
"""

import json
import logging
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

from oss_uploader import OSSUploader

logger = logging.getLogger(__name__)

# ----------------------------------------------------------------------
# 常量
# ----------------------------------------------------------------------
MAAS_HOST_TEMPLATE = "https://{workspace_id}.cn-beijing.maas.aliyuncs.com"
SUBMIT_PATH_R2V = "/api/v1/services/aigc/video-generation/video-synthesis"
SUBMIT_PATH_ANIMATE_MIX = "/api/v1/services/aigc/image2video/video-synthesis"
TASK_PATH_TEMPLATE = "/api/v1/tasks/{task_id}"

POLL_INTERVAL = 30
POLL_TIMEOUT_DEFAULT = 1800
HTTP_MAX_RETRIES = 3

# 模型名称
MODEL_ANIMATE_MIX = "wan2.2-animate-mix"
MODEL_VIDEOEDIT = "wan2.7-videoedit"


# ----------------------------------------------------------------------
# 工具: HTTP 重试
# ----------------------------------------------------------------------
def _request_with_retry(method: str, url: str, **kwargs) -> requests.Response:
    """带指数退避的 HTTP 请求。"""
    last_exc = None
    for attempt in range(1, HTTP_MAX_RETRIES + 1):
        try:
            resp = requests.request(method, url, timeout=kwargs.pop("timeout", 120), **kwargs)
            if resp.status_code >= 500 and attempt < HTTP_MAX_RETRIES:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            return resp
        except Exception as e:
            last_exc = e
            if attempt < HTTP_MAX_RETRIES:
                delay = min(2.0 ** (attempt - 1), 30.0)
                logger.warning("[重试 %d/%d] %s %s: %s | 等待 %.1fs", attempt, HTTP_MAX_RETRIES, method, url, e, delay)
                time.sleep(delay)
    raise last_exc


# ----------------------------------------------------------------------
# 万相视频引擎
# ----------------------------------------------------------------------
class WanEngine:
    """
    万相视频生成引擎。

    用法:
        oss = OSSUploader(...)
        engine = WanEngine(api_key="sk-xxx", workspace_id="llm-xxx", oss_uploader=oss)
        engine.shotwise(
            image_path="tryon_result.jpg",
            template_video="模板视频.mp4",
            output_path="output/final.mp4",
        )
    """

    def __init__(
        self,
        api_key: str,
        workspace_id: str,
        oss_uploader: OSSUploader,
        temp_dir: Optional[str] = None,
        poll_timeout: int = POLL_TIMEOUT_DEFAULT,
    ):
        self.api_key = api_key
        self.workspace_id = workspace_id
        self.oss = oss_uploader
        self.temp_dir = Path(temp_dir) if temp_dir else Path("output/.temp/wan")
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.poll_timeout = poll_timeout

    @property
    def _host(self) -> str:
        return MAAS_HOST_TEMPLATE.format(workspace_id=self.workspace_id)

    # ==================================================================
    # 公开接口 — 分镜流水线
    # ==================================================================

    def shotwise(
        self,
        image_path: str,
        template_video: str,
        output_path: str,
        scene_threshold: float = 0.3,
        min_duration: float = 2.0,
        cut_points: Optional[str] = None,
        clip_duration: int = 0,
        mix_mode: str = "wan-std",
        videoedit_shots: Optional[List[int]] = None,
        watermark: bool = False,
        keep_oss: bool = False,
    ) -> str:
        """
        分镜模式：场景检测 → 分段 → 逐段 animate-mix 换人 → 拼接。

        Args:
            image_path:      换装结果图路径
            template_video:  模板视频路径
            output_path:     输出视频路径
            scene_threshold: 场景检测阈值 0~1，越小越敏感
            min_duration:    分镜最小时长(秒)，短于此的相邻段合并；0=不合并(慢放补足)
            cut_points:      手动切镜点(秒)，逗号分隔，覆盖自动检测
            clip_duration:   截取模板前 N 秒，0=整段
            mix_mode:        animate-mix 模式: wan-std / wan-pro
            videoedit_shots: 指定分镜索引直接走 videoedit（跳过 animate-mix）
            watermark:       是否添加水印
            keep_oss:        是否保留 OSS 临时文件

        Returns:
            输出视频路径
        """
        for p in (image_path, template_video):
            if not Path(p).exists():
                raise FileNotFoundError(f"文件不存在: {p}")

        uploaded_keys = []
        try:
            # 0. 截取模板前 N 秒
            upload_video = self._clip_template(template_video, clip_duration)

            # 1. 场景检测 + 分段
            total_dur = WanEngine.probe_duration(upload_video) or clip_duration or 10.0
            cuts = self._resolve_cuts(upload_video, total_dur, scene_threshold, cut_points)
            segments = self._split_by_cuts(upload_video, cuts, total_dur, min_duration)

            if not segments:
                raise RuntimeError("分段切割失败，无有效分镜")

            logger.info("共 %d 个分镜片段", len(segments))
            for i, (sp, sd) in enumerate(segments):
                logger.info("  分镜 %d: %.2fs", i, sd)

            # 2. 上传图片（各段共用）
            image_url, image_key = self.oss.upload(image_path)
            uploaded_keys.append(image_key)

            # 3. 逐段处理
            result_clips = self._process_all_shots(
                segments, image_url, mix_mode,
                videoedit_shots or [], watermark, uploaded_keys,
            )

            # 4. 拼接
            WanEngine.concat(result_clips, output_path)

            logger.info("分镜生成完成: %s", output_path)
            return output_path

        finally:
            if not keep_oss:
                self.oss.cleanup(uploaded_keys)

    def process_single_shot(
        self,
        image_path: str,
        template_video: str,
        shot_index: int,
        scene_threshold: float = 0.3,
        min_duration: float = 2.0,
        cut_points: Optional[str] = None,
        clip_duration: int = 0,
        mix_mode: str = "wan-std",
        videoedit_shots: Optional[List[int]] = None,
        watermark: bool = False,
        keep_oss: bool = False,
    ) -> str:
        """
        单分镜模式：只生成指定索引的分镜，结果存到 result_{index:02d}.mp4。
        用于「逐镜确认效果，满意再生成下一镜」的工作流。

        Returns:
            该分镜的结果视频路径
        """
        for p in (image_path, template_video):
            if not Path(p).exists():
                raise FileNotFoundError(f"文件不存在: {p}")

        uploaded_keys = []
        try:
            upload_video = self._clip_template(template_video, clip_duration)
            total_dur = WanEngine.probe_duration(upload_video) or clip_duration or 10.0
            cuts = self._resolve_cuts(upload_video, total_dur, scene_threshold, cut_points)
            segments = self._split_by_cuts(upload_video, cuts, total_dur, min_duration)

            if shot_index < 0 or shot_index >= len(segments):
                raise ValueError(f"分镜索引 {shot_index} 超出范围（共 {len(segments)} 个）")

            image_url, image_key = self.oss.upload(image_path)
            uploaded_keys.append(image_key)

            seg_path, seg_dur = segments[shot_index]
            clip_path = self._process_shot(
                shot_index, len(segments), seg_path, seg_dur,
                image_url, mix_mode, (videoedit_shots or []), watermark, uploaded_keys,
            )

            logger.info("分镜 %d 生成完成: %s", shot_index + 1, clip_path)
            return clip_path

        finally:
            if not keep_oss:
                self.oss.cleanup(uploaded_keys)

    def list_shots(
        self,
        template_video: str,
        scene_threshold: float = 0.3,
        min_duration: float = 2.0,
        cut_points: Optional[str] = None,
        clip_duration: int = 0,
    ) -> List[Tuple[str, float]]:
        """
        列出分镜结构（不调用 API，仅分析模板视频）。

        Returns:
            [(片段路径, 时长秒), ...]
        """
        upload_video = self._clip_template(template_video, clip_duration)
        total_dur = WanEngine.probe_duration(upload_video) or 10.0
        cuts = self._resolve_cuts(upload_video, total_dur, scene_threshold, cut_points)
        return self._split_by_cuts(upload_video, cuts, total_dur, min_duration)

    # ==================================================================
    # 公开接口 — 视频合并
    # ==================================================================

    @staticmethod
    def concat(clip_paths: List[str], output_path: str) -> str:
        """
        用 FFmpeg concat demuxer 拼接多个视频片段。
        优先 stream copy；失败时回退重编码。
        """
        from shot_composer import ShotComposer
        composer = ShotComposer()
        return composer.compose(clip_paths, output_path)

    # ==================================================================
    # 公开接口 — 续跑
    # ==================================================================

    def resume(self, task_id: str, output_path: str) -> str:
        """续跑：直接轮询已提交的任务并下载结果。"""
        result_url = self._poll_task(task_id)
        self._download_video(result_url, output_path)
        return output_path

    # ==================================================================
    # 公开接口 — FFmpeg 工具
    # ==================================================================

    @staticmethod
    def probe_duration(video_path: str) -> Optional[float]:
        """用 ffprobe 探测视频时长（秒）。失败返回 None。"""
        try:
            cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", video_path]
            r = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="ignore", timeout=15)
            if r.returncode != 0:
                return None
            d = json.loads(r.stdout)
            return float(d.get("format", {}).get("duration", 0)) or None
        except Exception as e:
            logger.warning("ffprobe 探测时长失败: %s", e)
            return None

    # ==================================================================
    # 内部 — 分镜处理
    # ==================================================================

    def _process_all_shots(
        self,
        segments: List[Tuple[str, float]],
        image_url: str,
        mix_mode: str,
        videoedit_shots: List[int],
        watermark: bool,
        uploaded_keys: List[str],
    ) -> List[str]:
        """逐段处理所有分镜，返回结果片段路径列表。"""
        result_clips = []
        for i, (seg_path, seg_dur) in enumerate(segments):
            clip_path = self._process_shot(
                i, len(segments), seg_path, seg_dur,
                image_url, mix_mode, videoedit_shots, watermark, uploaded_keys,
            )
            result_clips.append(clip_path)
        return result_clips

    def _process_shot(
        self,
        index: int,
        total: int,
        seg_path: str,
        seg_dur: float,
        image_url: str,
        mix_mode: str,
        videoedit_shots: List[int],
        watermark: bool,
        uploaded_keys: List[str],
    ) -> str:
        """处理单个分镜：慢放补足 → 上传 → 换人 → 下载 → 加速还原。"""
        logger.info("-" * 40)
        logger.info("分镜 %d/%d (%.2fs): %s", index + 1, total, seg_dur, seg_path)

        # 短片段慢放补足到 2s
        upload_video, speed_factor = self._pad_short(seg_path, 2.0)
        seg_url, seg_key = self.oss.upload(upload_video)
        uploaded_keys.append(seg_key)

        clip_path = str(self.temp_dir / f"result_{index:02d}.mp4")
        raw_clip = str(self.temp_dir / f"result_{index:02d}_raw.mp4") if speed_factor != 1.0 else clip_path
        success = False
        force_videoedit = index in videoedit_shots

        # 方案A: animate-mix
        if not force_videoedit:
            try:
                task_id = self._submit_animate_mix(image_url, seg_url, mix_mode, watermark)
                self._download_video(self._poll_task(task_id), raw_clip)
                success = True
                logger.info("  分镜 %d [animate-mix] 完成", index + 1)
            except Exception as e:
                logger.warning("  分镜 %d [animate-mix] 失败: %s", index + 1, e)
        else:
            logger.info("  分镜 %d 跳过 animate-mix，直接用 videoedit", index + 1)

        # 方案B: 回退 videoedit
        if not success:
            logger.info("  分镜 %d 回退到 wan2.7-videoedit ...", index + 1)
            prompt = (
                "将视频中的人物替换为参考图中的人物，严格保持参考图的服装款式、配饰和细节，"
                "不得添加原图中没有的配饰（如手链、项链、戒指等），"
                "保持原视频的动作、场景、光照、运镜不变"
            )
            task_id = self._submit_videoedit(image_url, seg_url, prompt, "720P", watermark)
            self._download_video(self._poll_task(task_id), raw_clip)
            logger.info("  分镜 %d [videoedit] 完成", index + 1)

        # 加速还原
        if speed_factor != 1.0:
            self._restore_speed(raw_clip, speed_factor, clip_path)
            try:
                Path(raw_clip).unlink()
            except OSError:
                pass

        return clip_path

    # ==================================================================
    # 内部 — FFmpeg 操作
    # ==================================================================

    def _clip_template(self, video_path: str, n_seconds: int) -> str:
        """截取模板视频前 n_seconds 秒，返回截取后的路径。"""
        if n_seconds <= 0:
            return video_path
        out = str(self.temp_dir / f"template_first{n_seconds}s.mp4")
        cmd = ["ffmpeg", "-y", "-ss", "0", "-t", str(n_seconds), "-i", video_path, "-c", "copy", out]
        r = subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="ignore", timeout=30)
        if r.returncode != 0 or not Path(out).exists():
            logger.warning("截取模板前 %ds 失败，使用整段视频", n_seconds)
            return video_path
        logger.info("已截取模板前 %ds", n_seconds)
        return out

    @staticmethod
    def _detect_scene_cuts(video_path: str, threshold: float) -> List[float]:
        """用 ffmpeg 场景检测找切镜时间点。"""
        cmd = ["ffmpeg", "-i", video_path,
               "-filter:v", f"select=gt(scene\\,{threshold}),showinfo",
               "-f", "null", "-"]
        r = subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="ignore", timeout=60)
        cuts = []
        for line in r.stderr.splitlines():
            m = re.search(r"pts_time:([\d.]+)", line)
            if m:
                cuts.append(float(m.group(1)))
        cuts.sort()
        return cuts

    def _resolve_cuts(self, video_path: str, total_dur: float,
                      threshold: float, cut_points: Optional[str]) -> List[float]:
        """解析切镜点：手动优先，否则自动检测。"""
        if cut_points:
            cuts = [float(p.strip()) for p in cut_points.split(",") if p.strip()]
            cuts = [c for c in cuts if 0 < c < total_dur]
            cuts.sort()
            logger.info("手动切镜点: %s", [f"{c:.2f}s" for c in cuts])
            return cuts
        cuts = self._detect_scene_cuts(video_path, threshold)
        cuts = [c for c in cuts if c < total_dur]
        logger.info("自动检测切镜点: %s", [f"{c:.2f}s" for c in cuts])
        return cuts

    def _split_by_cuts(self, video_path: str, cuts: List[float],
                       total_dur: float, min_duration: float) -> List[Tuple[str, float]]:
        """按切镜点切分视频。"""
        boundaries = [0.0] + cuts + [total_dur]

        # 合并短片段
        merged = []
        if min_duration <= 0:
            for i in range(len(boundaries) - 1):
                merged.append((boundaries[i], boundaries[i + 1]))
        else:
            seg_start = boundaries[0]
            for i in range(1, len(boundaries)):
                seg_end = boundaries[i]
                is_last = i == len(boundaries) - 1
                if is_last or (seg_end - seg_start) >= min_duration:
                    merged.append((seg_start, seg_end))
                    seg_start = seg_end

        segments = []
        for i, (start, end) in enumerate(merged):
            seg_path = str(self.temp_dir / f"seg_{i:02d}_{start:.1f}-{end:.1f}.mp4")
            cmd = ["ffmpeg", "-y", "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
                   "-i", video_path, "-c", "copy", seg_path]
            r = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="ignore", timeout=30)
            if r.returncode != 0 or not Path(seg_path).exists():
                logger.warning("切割片段 %d 失败: %s", i, r.stderr[:200])
                continue
            dur = end - start
            segments.append((seg_path, dur))
        return segments

    def _pad_short(self, video_path: str, min_duration: float) -> Tuple[str, float]:
        """短片段慢放补足到 min_duration+0.5s。返回 (新路径, 倍率)。"""
        dur = WanEngine.probe_duration(video_path) or 0
        if dur <= 0 or dur >= min_duration:
            return video_path, 1.0

        target = min_duration + 0.5
        factor = target / dur
        out = str(self.temp_dir / f"padded_{Path(video_path).name}")
        cmd = ["ffmpeg", "-y", "-i", video_path,
               "-filter:v", f"setpts={factor:.4f}*PTS", "-an", out]
        r = subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="ignore", timeout=30)
        if r.returncode != 0 or not Path(out).exists():
            logger.warning("慢放补足失败: %s", r.stderr[:200])
            return video_path, 1.0
        logger.info("短片段慢放: %.2fs → %.2fs (x%.2f)", dur, dur * factor, factor)
        return out, factor

    @staticmethod
    def _restore_speed(video_path: str, factor: float, output_path: str) -> None:
        """加速还原到原速。"""
        if factor == 1.0:
            shutil.copy2(video_path, output_path)
            return
        cmd = ["ffmpeg", "-y", "-i", video_path,
               "-filter:v", f"setpts={1.0/factor:.4f}*PTS", "-an", output_path]
        r = subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="ignore", timeout=60)
        if r.returncode != 0:
            logger.warning("加速还原失败: %s", r.stderr[:200])
            shutil.copy2(video_path, output_path)

    # ==================================================================
    # 内部 — 万相 API
    # ==================================================================

    def _submit_animate_mix(self, image_url: str, video_url: str,
                            mode: str = "wan-std", watermark: bool = False) -> str:
        """提交 animate-mix（视频换人），返回 task_id。"""
        url = self._host + SUBMIT_PATH_ANIMATE_MIX
        payload = {
            "model": MODEL_ANIMATE_MIX,
            "input": {"image_url": image_url, "video_url": video_url, "watermark": watermark},
            "parameters": {"mode": mode},
        }
        return self._submit(url, payload, f"animate-mix mode={mode}")

    def _submit_videoedit(self, image_url: str, video_url: str, prompt: str,
                          resolution: str = "720P", watermark: bool = False) -> str:
        """提交 videoedit（指令式编辑），返回 task_id。"""
        url = self._host + SUBMIT_PATH_R2V
        payload = {
            "model": MODEL_VIDEOEDIT,
            "input": {
                "prompt": prompt,
                "media": [
                    {"type": "video", "url": video_url},
                    {"type": "reference_image", "url": image_url},
                ],
            },
            "parameters": {"resolution": resolution, "prompt_extend": True, "watermark": watermark},
        }
        return self._submit(url, payload, "videoedit (指令式换人)")

    def _submit(self, url: str, payload: Dict, desc: str) -> str:
        """提交万相任务，返回 task_id。"""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-DashScope-Async": "enable",
        }
        logger.info("提交万相任务: %s", desc)
        resp = _request_with_retry("POST", url, json=payload, headers=headers)
        if not resp.ok:
            raise RuntimeError(f"提交失败: HTTP {resp.status_code} | {resp.text[:500]}")
        data = resp.json()
        task_id = data.get("output", {}).get("task_id") or data.get("task_id") or data.get("request_id")
        if not task_id:
            raise RuntimeError(f"未返回 task_id: {data}")
        logger.info("任务已提交: task_id=%s", task_id)
        return task_id

    def _poll_task(self, task_id: str) -> str:
        """轮询至完成，返回结果视频 URL。"""
        url = self._host + TASK_PATH_TEMPLATE.format(task_id=task_id)
        headers = {"Authorization": f"Bearer {self.api_key}"}
        start = time.time()
        warned = False

        while True:
            elapsed = time.time() - start
            if elapsed > self.poll_timeout and not warned:
                logger.warning("已超过 %ds，继续等待...（按 Ctrl+C 中止）", self.poll_timeout)
                warned = True

            resp = _request_with_retry("GET", url, headers=headers)
            if not resp.ok:
                raise RuntimeError(f"轮询失败: HTTP {resp.status_code}")
            data = resp.json()
            output = data.get("output", {})
            status = str(output.get("task_status") or data.get("status") or "").upper()

            if status in ("SUCCEEDED", "SUCCESS", "SUCCEED"):
                video_url = self._extract_video_url(data)
                if not video_url:
                    raise RuntimeError(f"任务完成但未返回视频 URL: {data}")
                logger.info("任务完成（耗时 %.0fs）", elapsed)
                return video_url
            elif status in ("FAILED", "ERROR", "FAIL"):
                err = output.get("message") or output.get("error") or data
                raise RuntimeError(f"万相任务失败: {err}")

            logger.info("任务状态: %s | 已等待 %.0fs", status or "(unknown)", elapsed)
            time.sleep(POLL_INTERVAL)

    @staticmethod
    def _extract_video_url(data: Dict) -> Optional[str]:
        """从轮询返回中提取结果视频 URL。"""
        output = data.get("output", {})
        results = output.get("results") or data.get("results")
        if isinstance(results, list) and results:
            for item in results:
                url = item.get("url") or item.get("video_url")
                if url:
                    return url
        if isinstance(results, dict):
            url = results.get("video_url") or results.get("url")
            if url:
                return url
        url = output.get("video_url")
        if url:
            return url
        return data.get("video_url")

    @staticmethod
    def _download_video(url: str, dest: str) -> None:
        """下载结果视频到本地。"""
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        logger.info("下载结果视频 -> %s", dest)
        resp = _request_with_retry("GET", url, stream=True, timeout=300)
        resp.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in resp.iter_content(chunk_size=256 * 1024):
                if chunk:
                    f.write(chunk)
        size_mb = Path(dest).stat().st_size / (1024 * 1024)
        logger.info("下载完成: %s (%.1fMB)", dest, size_mb)
