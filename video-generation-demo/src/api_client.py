"""
统一API调用封装模块 (API Client)
==================================
功能: REST API请求封装、异步支持、重试机制、限流控制、密钥管理
依赖: httpx (推荐) / requests (备选)
"""

import os
import sys
import ssl
import time
import asyncio
import logging
import functools
from typing import Any, Dict, Optional, Callable, TypeVar
from pathlib import Path

try:
    import httpx
    HAS_HTTPX = True
except ImportError:
    HAS_HTTPX = False

import requests
import requests.adapters
import urllib3


logger = logging.getLogger(__name__)

T = TypeVar("T")


class RateLimiter:
    """
    简单限流器：控制相邻请求的最小间隔。
    """

    def __init__(self, rate_per_minute: int = 30):
        self.rate = rate_per_minute
        self.interval = 60.0 / max(rate_per_minute, 1)
        self._last_request_time = 0.0
        self._total_requests = 0

    def acquire_sync(self) -> None:
        """同步获取令牌"""
        now = time.monotonic()
        wait_time = self._last_request_time + self.interval - now
        if wait_time > 0:
            time.sleep(wait_time)
        self._last_request_time = time.monotonic()
        self._total_requests += 1

    async def acquire(self) -> None:
        """异步获取令牌"""
        now = time.monotonic()
        wait_time = self._last_request_time + self.interval - now
        if wait_time > 0:
            await asyncio.sleep(wait_time)
        self._last_request_time = time.monotonic()
        self._total_requests += 1

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "rate_limit_rpm": self.rate,
            "total_requests": self._total_requests,
        }


def retry(
    max_attempts: int = 3,
    backoff_base: float = 2.0,
    backoff_max: float = 60.0,
    retryable_errors: tuple = (Exception,),
) -> Callable:
    """
    重试装饰器（支持同步/异步函数）。
    使用指数退避策略进行重试。
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs) -> T:
            last_exc = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return await func(*args, **kwargs)
                except retryable_errors as e:
                    last_exc = e
                    if attempt < max_attempts:
                        delay = min(backoff_base ** (attempt - 1), backoff_max)
                        logger.warning(
                            f"[重试 {attempt}/{max_attempts}] "
                            f"{func.__name__}: {e} | 等待 {delay:.1f}s"
                        )
                        await asyncio.sleep(delay)
                    else:
                        logger.error(
                            f"[重试耗尽] {func.__name__}: "
                            f"已尝试{max_attempts}次，最后错误: {e}"
                        )
            raise last_exc

        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs) -> T:
            last_exc = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except retryable_errors as e:
                    last_exc = e
                    if attempt < max_attempts:
                        delay = min(backoff_base ** (attempt - 1), backoff_max)
                        logger.warning(
                            f"[重试 {attempt}/{max_attempts}] "
                            f"{func.__name__}: {e} | 等待 {delay:.1f}s"
                        )
                        time.sleep(delay)
                    else:
                        logger.error(
                            f"[重试耗尽] {func.__name__}: "
                            f"已尝试{max_attempts}次，最后错误: {e}"
                        )
            raise last_exc

        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        return sync_wrapper
    return decorator


class _TLSAdapter(requests.adapters.HTTPAdapter):
    """
    自定义适配器：允许强制锁定 TLS 1.2，或关闭证书校验，用于解决部分
    Windows + OpenSSL 3.x 与服务端 TLS 协商失败的问题。
    """

    def __init__(
        self,
        force_tls12: bool = False,
        verify_ssl: bool = True,
        **kwargs,
    ):
        self._force_tls12 = force_tls12
        self._verify_ssl = verify_ssl
        super().__init__(**kwargs)

    def init_poolmanager(self, *args, **kwargs):
        # 只要需要特殊 SSL 配置，就自建 context，避免 urllib3 在 check_hostname=True 时
        # 设置 verify_mode=CERT_NONE 触发 ValueError
        if not self._verify_ssl or self._force_tls12:
            # 使用标准库 ssl.create_default_context() 替代 urllib3 的 create_urllib3_context()
            # 原因：urllib3 的封装函数在 OpenSSL 3.5+ (Python 3.13) 上可能产生内部状态不一致
            #      导致 [SYS] unknown error，而标准库函数在相同环境下稳定工作
            context = ssl.create_default_context()
            if not self._verify_ssl:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            if self._force_tls12:
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                context.maximum_version = ssl.TLSVersion.TLSv1_2
            kwargs["ssl_context"] = context
        return super().init_poolmanager(*args, **kwargs)


class APIClient:
    """
    统一API客户端。

    提供统一的HTTP接口封装，支持:
    - 同步/异步请求
    - 自动重试 + 指数退避
    - 简单限流
    - 超时管理
    - 二进制下载
    """

    def __init__(
        self,
        base_url: str = "",
        api_key: Optional[str] = None,
        timeout: float = 60.0,
        rate_limit_rpm: int = 30,
        headers: Optional[Dict[str, str]] = None,
        verify_ssl: Optional[bool] = None,
        force_tls12: Optional[bool] = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key or os.environ.get("API_KEY", "")
        self.timeout = timeout
        self.limiter = RateLimiter(rate_limit_rpm)
        self.default_headers = headers or {}
        # 默认开启证书校验；可通过 verify_ssl=False 参数或 VERIFY_SSL=false 环境变量关闭
        if verify_ssl is None:
            verify_env = os.environ.get("VERIFY_SSL", "true").lower()
            verify_ssl = verify_env not in ("false", "0", "no", "off")
        self.verify_ssl = verify_ssl

        # 强制 TLS 1.2（解决 Windows + OpenSSL 3.x 下部分服务端 TLS 协商失败）
        # 注意：仅当显式设置 FORCE_TLS12=true 时启用，因为自定义 SSL context
        # 在 urllib3 2.7+ / OpenSSL 3.5+ 上可能引发 [SYS] unknown error
        if force_tls12 is not None:
            self.force_tls12 = force_tls12
        else:
            force_tls12_env = os.environ.get("FORCE_TLS12", "false").lower()
            self.force_tls12 = force_tls12_env in ("true", "1", "yes", "on")

        self._session: Optional[requests.Session] = None
        self._async_client: Optional[Any] = None

    @property
    def session(self) -> requests.Session:
        """懒初始化同步 session"""
        if self._session is None:
            self._session = requests.Session()
            self._session.verify = self.verify_ssl
            if not self.verify_ssl:
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

            # 仅在需要特殊 SSL 配置时使用自定义 Adapter；
            # 默认情况下使用原生 HTTPAdapter，避免自定义 SSL context
            # 在 urllib3 2.7+ / OpenSSL 3.5+ 上引发兼容性问题
            if not self.verify_ssl or self.force_tls12:
                adapter = _TLSAdapter(
                    force_tls12=self.force_tls12,
                    verify_ssl=self.verify_ssl,
                    pool_connections=10,
                    pool_maxsize=10,
                    max_retries=0,
                )
            else:
                adapter = requests.adapters.HTTPAdapter(
                    pool_connections=10,
                    pool_maxsize=10,
                    max_retries=0,
                )
            self._session.mount("http://", adapter)
            self._session.mount("https://", adapter)
        return self._session

    def _get_async_client(self):
        """懒初始化异步 client（注意：不是 property）"""
        if not HAS_HTTPX:
            raise ImportError("异步模式需要安装 httpx: pip install httpx")
        if self._async_client is None or self._async_client.is_closed:
            verify = self.verify_ssl
            if self.verify_ssl and self.force_tls12:
                # httpx 需要传入 SSLContext 才能控制 TLS 版本
                ctx = ssl.create_default_context()
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                ctx.maximum_version = ssl.TLSVersion.TLSv1_2
                verify = ctx
            self._async_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=10.0),
                limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
                verify=verify,
            )
        return self._async_client

    def _build_headers(self, extra: Optional[Dict] = None) -> Dict[str, str]:
        """构建请求头"""
        headers = dict(self.default_headers)
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if extra:
            headers.update(extra)
        headers.setdefault("Content-Type", "application/json")
        return headers

    def _make_url(self, endpoint: str) -> str:
        """拼接完整 URL"""
        endpoint = endpoint.lstrip("/")
        return f"{self.base_url}/{endpoint}"

    @retry(max_attempts=3)
    def post(self, endpoint: str, payload: Dict, **kwargs) -> Dict:
        """同步 POST 请求"""
        self.limiter.acquire_sync()
        url = self._make_url(endpoint)
        headers = self._build_headers(kwargs.pop("headers", None))

        logger.debug(f"POST {url} | payload keys: {list(payload.keys())[:5]}...")
        resp = self.session.post(
            url,
            json=payload,
            headers=headers,
            timeout=self.timeout,
            **kwargs
        )
        if not resp.ok:
            logger.error(f"POST {url} -> {resp.status_code} | 响应: {resp.text[:500]}")
        resp.raise_for_status()
        data = resp.json()
        logger.info(f"POST {url} -> {resp.status_code}")
        return data

    @retry(max_attempts=3)
    def get(self, endpoint: str, params: Optional[Dict] = None, **kwargs) -> Dict:
        """同步 GET 请求（返回 JSON）"""
        self.limiter.acquire_sync()
        url = self._make_url(endpoint)
        headers = self._build_headers(kwargs.pop("headers", None))

        resp = self.session.get(
            url,
            params=params,
            headers=headers,
            timeout=self.timeout,
            **kwargs
        )
        resp.raise_for_status()
        return resp.json()

    def download(self, endpoint: str, params: Optional[Dict] = None, **kwargs) -> bytes:
        """
        同步下载二进制内容（用于 ComfyUI 图片、视频文件下载）。
        不强制 JSON 解析，返回原始 bytes。
        """
        self.limiter.acquire_sync()
        url = self._make_url(endpoint)
        headers = self._build_headers(kwargs.pop("headers", None))
        # 下载时移除 Content-Type: application/json 默认头
        headers.pop("Content-Type", None)

        resp = self.session.get(
            url,
            params=params,
            headers=headers,
            timeout=self.timeout,
            **kwargs
        )
        resp.raise_for_status()
        return resp.content

    @retry(max_attempts=3)
    async def async_post(self, endpoint: str, payload: Dict, **kwargs) -> Dict:
        """异步 POST 请求"""
        await self.limiter.acquire()
        url = self._make_url(endpoint)
        headers = self._build_headers(kwargs.pop("headers", None))

        client = self._get_async_client()
        resp = await client.post(
            url,
            json=payload,
            headers=headers,
        )
        resp.raise_for_status()
        return resp.json()

    @retry(max_attempts=3)
    async def async_get(self, endpoint: str, params: Optional[Dict] = None) -> Dict:
        """异步 GET 请求"""
        await self.limiter.acquire()
        url = self._make_url(endpoint)
        headers = self._build_headers()

        client = self._get_async_client()
        resp = await client.get(url, params=params, headers=headers)
        resp.raise_for_status()
        return resp.json()

    async def close(self):
        """关闭异步连接池"""
        if self._async_client and not self._async_client.is_closed:
            await self._async_client.aclose()

    def __del__(self):
        if self._session:
            try:
                self._session.close()
            except Exception:
                pass


# ----------------------------------------------------------------------
# 工厂函数：创建各平台 API 客户端
# ----------------------------------------------------------------------

def create_runway_client(api_key: Optional[str] = None) -> APIClient:
    """创建 Runway Gen-3 API 客户端"""
    key = api_key or os.environ.get("RUNWAY_API_KEY", "")
    return APIClient(
        base_url="https://api.runwayml.com/v1",
        api_key=key,
        timeout=180,
        rate_limit_rpm=15,
    )


def create_comfyui_client(host: str = "127.0.0.1", port: int = 8188) -> APIClient:
    """创建 ComfyUI 本地 API 客户端"""
    return APIClient(
        base_url=f"http://{host}:{port}",
        timeout=300,
        rate_limit_rpm=60,  # 本地服务限制较松
    )


def create_seedance_client(
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
) -> APIClient:
    """
    创建火山方舟 Seedance 视频生成 API 客户端。

    Base URL 取值优先级：
        1. 显式传入的 base_url 参数
        2. 环境变量 JIMENG_BASE_URL
        3. 默认 https://ark.cn-beijing.volces.com/api/plan/v3

    端点说明（实测，2026-07）：
        - /api/plan/v3 (Agent Plan 端点)：Agent Plan 套餐的 API Key 在此端点
          可同时调用视频生成 (/contents/generations/tasks) 和视频理解
          (/chat/completions)。本项目使用的 doubao-seedance-1.5-pro 图生视频
          实测在此端点正常工作。
        - /api/v3 (标准端点)：标准 API Key（非 Agent Plan 套餐）使用此端点。
          Agent Plan 专属 Key 在此端点会返回 401 AuthenticationError。

    因此默认使用 /api/plan/v3。若你使用标准 API Key，请在 .env 中设置：
        JIMENG_API_KEY=你的标准Key
        JIMENG_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
    """
    key = api_key or os.environ.get("JIMENG_API_KEY") or os.environ.get("ARK_API_KEY", "")
    base = base_url or os.environ.get(
        "JIMENG_BASE_URL",
        "https://ark.cn-beijing.volces.com/api/plan/v3",
    )
    return APIClient(
        base_url=base,
        api_key=key,
        timeout=180,
        rate_limit_rpm=20,
    )


# 保留旧名称作为兼容别名
create_jimeng_client = create_seedance_client


def create_vision_client(
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
) -> APIClient:
    """
    创建多模态视频/图像理解模型客户端（OpenAI 兼容接口）。

    支持 GPT-4o、通义千问 Qwen2-VL、豆包、智谱 GLM-4V 等。
    默认使用 OpenAI 官方接口，通过环境变量可切换到任意兼容服务。
    """
    key = api_key or os.environ.get(
        "VISION_API_KEY",
        os.environ.get(
            "JIMENG_API_KEY",
            os.environ.get("ARK_API_KEY", os.environ.get("OPENAI_API_KEY", ""))
        )
    )
    base = base_url or os.environ.get("VISION_BASE_URL", "https://api.openai.com/v1")
    return APIClient(
        base_url=base,
        api_key=key,
        timeout=120,
        rate_limit_rpm=30,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    limiter = RateLimiter(rate_per_minute=10)
    start = time.time()
    for i in range(3):
        limiter.acquire_sync()
        print(f"请求 {i+1} 在 {time.time()-start:.2f}s")
    print(f"\n限流器状态: {limiter.stats}")
