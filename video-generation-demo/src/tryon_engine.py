"""
AI试衣换装引擎 (Try-On Engine)
===============================
功能: 对接阿里云 OutfitAnyone (aitryon / aitryon-plus)，通过 DashScope 异步 API 实现
      模特图 + 产品平铺图 → 换装效果图。

依赖: requests, oss2（通过 oss_uploader 间接）
"""

import logging
import time
from pathlib import Path
from typing import Optional

import requests

from oss_uploader import OSSUploader

logger = logging.getLogger(__name__)

# DashScope MaaS 端点
MAAS_HOST = "https://dashscope.aliyuncs.com"
SUBMIT_PATH = "/api/v1/services/aigc/image2image/image-synthesis"
TASK_PATH_TEMPLATE = "/api/v1/tasks/{task_id}"

# 默认参数
DEFAULT_MODEL = "aitryon-plus"
DEFAULT_POLL_INTERVAL = 5
DEFAULT_POLL_TIMEOUT = 120
HTTP_MAX_RETRIES = 3


class TryOnEngine:
    """阿里云 OutfitAnyone 虚拟换装引擎。"""

    def __init__(self, api_key: str, oss_uploader: OSSUploader, poll_timeout: int = DEFAULT_POLL_TIMEOUT):
        self.api_key = api_key
        self.oss = oss_uploader
        self.poll_timeout = poll_timeout

    def tryon(
        self, model_image: str, garment_image: str, output_path: str,
        model: str = DEFAULT_MODEL, resolution: int = -1, restore_face: bool = True,
        garment_type: str = "top", keep_oss: bool = False,
    ) -> str:
        """执行 AI 虚拟换装。返回输出文件路径。"""
        for p in (model_image, garment_image):
            if not Path(p).exists():
                raise FileNotFoundError(f"文件不存在: {p}")
        uploaded_keys = []
        try:
            logger.info("上传图片到 OSS ...")
            person_url, person_key = self.oss.upload(model_image)
            uploaded_keys.append(person_key)
            garment_url, garment_key = self.oss.upload(garment_image)
            uploaded_keys.append(garment_key)
            logger.info("提交 AI试衣任务: model=%s, garment=%s", model, garment_type)
            task_id = self._submit(person_url, garment_url, model, resolution, restore_face, garment_type)
            logger.info("等待生成完成: task_id=%s", task_id)
            result_url = self._poll(task_id)
            logger.info("下载结果图片 -> %s", output_path)
            self._download(result_url, output_path)
            logger.info("换装完成: %s", output_path)
            return output_path
        finally:
            if not keep_oss:
                self.oss.cleanup(uploaded_keys)

    def _submit(self, person_url, garment_url, model, resolution, restore_face, garment_type) -> str:
        url = MAAS_HOST + SUBMIT_PATH
        input_data = {"person_image_url": person_url}
        if garment_type == "bottom":
            input_data["bottom_garment_url"] = garment_url
        else:
            input_data["top_garment_url"] = garment_url
        payload = {"model": model, "input": input_data, "parameters": {"resolution": resolution, "restore_face": restore_face}}
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json", "X-DashScope-Async": "enable"}
        resp = self._request("POST", url, json=payload, headers=headers)
        data = resp.json()
        task_id = data.get("output", {}).get("task_id") or data.get("task_id")
        if not task_id:
            raise RuntimeError(f"AI试衣未返回 task_id: {data}")
        logger.info("任务已提交: task_id=%s", task_id)
        return task_id

    def _poll(self, task_id: str) -> str:
        url = MAAS_HOST + TASK_PATH_TEMPLATE.format(task_id=task_id)
        headers = {"Authorization": f"Bearer {self.api_key}"}
        start = time.time()
        while True:
            elapsed = time.time() - start
            if elapsed > self.poll_timeout:
                logger.warning("已超过预设超时 %ds，继续等待...", self.poll_timeout)
            resp = self._request("GET", url, headers=headers)
            data = resp.json()
            output = data.get("output", {})
            status = str(output.get("task_status", "")).upper()
            if status == "SUCCEEDED":
                image_url = output.get("image_url")
                if not image_url:
                    raise RuntimeError(f"任务完成但未返回图片 URL: {data}")
                logger.info("任务完成（耗时 %.0fs）", elapsed)
                return image_url
            elif status in ("FAILED", "ERROR"):
                err = output.get("message") or output.get("error") or data
                raise RuntimeError(f"AI试衣任务失败: {err}")
            logger.info("任务状态: %s | 已等待 %.0fs", status or "(unknown)", elapsed)
            time.sleep(DEFAULT_POLL_INTERVAL)

    @staticmethod
    def _download(url: str, dest: str) -> None:
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        resp = requests.get(url, timeout=120)
        resp.raise_for_status()
        with open(dest, "wb") as f:
            f.write(resp.content)
        logger.info("下载完成: %s (%.0fKB)", dest, Path(dest).stat().st_size / 1024)

    @staticmethod
    def _request(method: str, url: str, **kwargs) -> requests.Response:
        last_exc = None
        for attempt in range(1, HTTP_MAX_RETRIES + 1):
            try:
                resp = requests.request(method, url, timeout=kwargs.pop("timeout", 120), **kwargs)
                if resp.status_code >= 500 and attempt < HTTP_MAX_RETRIES:
                    raise RuntimeError(f"HTTP {resp.status_code}")
                return resp
            except Exception as e:
                last_exc = e
                if attempt < HTTP_MAX_RETRIES:
                    delay = min(2.0 ** (attempt - 1), 30.0)
                    logger.warning("[重试 %d/%d] %s: %s | 等待 %.1fs", attempt, HTTP_MAX_RETRIES, url, e, delay)
                    time.sleep(delay)
        raise last_exc
