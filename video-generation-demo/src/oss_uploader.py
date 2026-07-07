"""
阿里云 OSS 上传工具 (OSS Uploader)
==================================
功能: 上传本地文件到 OSS、生成签名 URL、批量清理临时对象。
      供 tryon_engine 和 wan_engine 共用，消除 tryon_demo.py 与 wan_r2v_demo.py 中的重复代码。

依赖: oss2
"""

import os
import sys
import time
import logging
from pathlib import Path
from typing import List, Tuple, Optional

try:
    import oss2
except ImportError:
    oss2 = None  # type: ignore

logger = logging.getLogger(__name__)

# 签名 URL 默认有效期（秒）
DEFAULT_URL_EXPIRY = 3600
# 默认 OSS 对象 key 前缀
DEFAULT_PREFIX = "wan-r2v-tmp"


def _guess_content_type(path: str) -> str:
    """根据文件扩展名推断 Content-Type。"""
    ext = Path(path).suffix.lower()
    return {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".mp4": "video/mp4",
        ".mov": "video/quicktime",
    }.get(ext, "application/octet-stream")


class OSSUploader:
    """
    OSS 上传器，封装 oss2 SDK 的上传/签名/清理逻辑。
    """

    def __init__(
        self,
        access_key_id: Optional[str] = None,
        access_key_secret: Optional[str] = None,
        endpoint: Optional[str] = None,
        bucket_name: Optional[str] = None,
        prefix: Optional[str] = None,
        url_expiry: int = DEFAULT_URL_EXPIRY,
    ):
        """
        Args:
            access_key_id:  阿里云 AccessKey ID（默认从环境变量 OSS_ACCESS_KEY_ID 读取）
            access_key_secret: AccessKey Secret（默认从环境变量 OSS_ACCESS_KEY_SECRET 读取）
            endpoint:       OSS endpoint（默认从 OSS_ENDPOINT 读取）
            bucket_name:    OSS bucket 名称（默认从 OSS_BUCKET_NAME 读取）
            prefix:         OSS 对象 key 前缀（默认从 OSS_PREFIX 读取，兜底 "wan-r2v-tmp"）
            url_expiry:     签名 URL 有效期（秒），默认 3600
        """
        if oss2 is None:
            raise ImportError("未安装 oss2，请运行: pip install oss2")

        self.ak_id = access_key_id or os.environ.get("OSS_ACCESS_KEY_ID", "")
        self.ak_secret = access_key_secret or os.environ.get("OSS_ACCESS_KEY_SECRET", "")
        self.endpoint = endpoint or os.environ.get("OSS_ENDPOINT", "")
        self.bucket_name = bucket_name or os.environ.get("OSS_BUCKET_NAME", "")
        self.prefix = (prefix or os.environ.get("OSS_PREFIX", DEFAULT_PREFIX)).strip("/")
        self.url_expiry = url_expiry

    @property
    def bucket(self):
        """懒初始化 OSS Bucket 句柄。"""
        if not hasattr(self, "_bucket"):
            auth = oss2.Auth(self.ak_id, self.ak_secret)
            self._bucket = oss2.Bucket(auth, self.endpoint, self.bucket_name)
        return self._bucket

    def upload(self, local_path: str) -> Tuple[str, str]:
        """
        上传本地文件到 OSS，返回 (签名 URL, OSS 对象 Key)。

        对象 key 格式: {prefix}/{时间戳}_{文件名}
        """
        path = Path(local_path)
        if not path.exists():
            raise FileNotFoundError(f"本地文件不存在: {local_path}")

        key = f"{self.prefix}/{int(time.time())}_{path.name}"
        size_mb = path.stat().st_size / (1024 * 1024)
        logger.info("上传到 OSS: %s (%.1fMB) -> %s", path.name, size_mb, key)

        self.bucket.put_object_from_file(key, local_path, headers={
            "Content-Type": _guess_content_type(local_path),
        })

        url = self.bucket.sign_url("GET", key, self.url_expiry)
        logger.info("签名 URL 生成完成 (有效期 %ds)", self.url_expiry)
        return url, key

    def cleanup(self, keys: List[str]) -> None:
        """批量删除 OSS 临时对象。"""
        if not keys:
            return
        try:
            self.bucket.batch_delete_objects(keys)
            logger.info("已清理 OSS 临时对象: %s", keys)
        except Exception as e:
            logger.warning("清理 OSS 失败（可忽略）: %s", e)


# ----------------------------------------------------------------------
# 便捷函数
# ----------------------------------------------------------------------

REQUIRED_OSS_ENV = [
    "OSS_ACCESS_KEY_ID",
    "OSS_ACCESS_KEY_SECRET",
    "OSS_ENDPOINT",
    "OSS_BUCKET_NAME",
]


def validate_oss_env() -> None:
    """校验 OSS 必需环境变量；缺失则报清晰错误。"""
    missing = [k for k in REQUIRED_OSS_ENV if not os.environ.get(k)]
    if missing:
        logger.error("缺少 OSS 环境变量: %s", missing)
        logger.error("请在 .env 中配置（参考 .env.example）")
        sys.exit(1)
    if oss2 is None:
        logger.error("未安装 oss2，请运行: pip install oss2")
        sys.exit(1)


def create_oss_uploader(prefix: Optional[str] = None) -> OSSUploader:
    """从环境变量创建 OSSUploader。"""
    validate_oss_env()
    return OSSUploader(prefix=prefix)
