"""venv 环境 POST 请求测试 - 定位 SSL 错误触发条件"""
import sys
import os
import ssl
import urllib3
import requests
import json

print("=" * 60)
print("venv 环境 POST 请求诊断")
print("=" * 60)
print(f"Python:   {sys.version}")
print(f"OpenSSL:  {ssl.OPENSSL_VERSION}")
print(f"urllib3:  {urllib3.__version__}")
print(f"requests: {requests.__version__}")
print(f"Exec:     {sys.executable}")
print()

API_KEY = os.environ.get("JIMENG_API_KEY", "").strip()
if not API_KEY:
    print("跳过：未设置 JIMENG_API_KEY（本脚本不内置 key）。")
    sys.exit(0)
BASE_URL = os.environ.get("JIMENG_BASE_URL", "https://ark.cn-beijing.volces.com/api/plan/v3")
HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

# ---- 测试1: GET 请求（基线）----
print("=" * 60)
print("测试1: GET 请求（基线）")
print("=" * 60)
try:
    resp = requests.get(BASE_URL, timeout=15)
    print(f"  状态码: {resp.status_code} [OK]")
except Exception as e:
    print(f"  失败: {type(e).__name__}: {e}")
print()

# ---- 测试2: POST 小 payload ----
print("=" * 60)
print("测试2: POST 小 payload（纯文本）")
print("=" * 60)
small_payload = {
    "model": "doubao-seed-2.0-pro",
    "messages": [{"role": "user", "content": "你好"}],
    "max_tokens": 50,
}
try:
    resp = requests.post(f"{BASE_URL}/chat/completions", json=small_payload, headers=HEADERS, timeout=30)
    print(f"  状态码: {resp.status_code}")
    if resp.status_code == 200:
        print(f"  回复: {resp.json()['choices'][0]['message']['content'][:50]}")
    else:
        print(f"  响应: {resp.text[:200]}")
except Exception as e:
    print(f"  失败: {type(e).__name__}: {e}")
print()

# ---- 测试3: POST 中等 payload（1张小图片 base64）----
print("=" * 60)
print("测试3: POST 中等 payload（1张 1x1 图片）")
print("=" * 60)
# 1x1 红色像素 JPEG 的 base64
tiny_jpeg_b64 = "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDASIAAhEBAxEB/8QAFAABAAAAAAAAAAAAAAAAAAAAAv/EABQQAQAAAAAAAAAAAAAAAAAAAAD/xAAUAQEAAAAAAAAAAAAAAAAAAAAA/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAwDAQACEQMRAD8AfwD/2Q=="
medium_payload = {
    "model": "doubao-seed-2.0-pro",
    "messages": [{
        "role": "user",
        "content": [
            {"type": "text", "text": "描述这张图片"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{tiny_jpeg_b64}"}},
        ],
    }],
    "max_tokens": 50,
}
try:
    resp = requests.post(f"{BASE_URL}/chat/completions", json=medium_payload, headers=HEADERS, timeout=30)
    print(f"  状态码: {resp.status_code}")
    if resp.status_code == 200:
        print(f"  回复: {resp.json()['choices'][0]['message']['content'][:50]}")
    else:
        print(f"  响应: {resp.text[:200]}")
except Exception as e:
    print(f"  失败: {type(e).__name__}: {e}")
print()

# ---- 测试4: POST 大 payload（模拟 12 帧图片 ~1MB base64）----
print("=" * 60)
print("测试4: POST 大 payload（12帧 ~1MB base64）")
print("=" * 60)
# 生成约 1MB 的假 base64 数据模拟大 payload
import base64
fake_image_data = b"\xff" * 85000  # ~85KB 原始数据 -> ~113KB base64
fake_b64 = base64.b64encode(fake_image_data).decode()
big_content = [{"type": "text", "text": "分析视频帧"}]
for i in range(12):
    big_content.append({
        "type": "image_url",
        "image_url": {"url": f"data:image/jpeg;base64,{fake_b64}"}
    })
big_payload = {
    "model": "doubao-seed-2.0-pro",
    "messages": [{"role": "user", "content": big_content}],
    "max_tokens": 50,
}
payload_size = len(json.dumps(big_payload))
print(f"  Payload 大小: {payload_size / 1024:.1f} KB")
try:
    resp = requests.post(f"{BASE_URL}/chat/completions", json=big_payload, headers=HEADERS, timeout=60)
    print(f"  状态码: {resp.status_code}")
    if resp.status_code == 200:
        print(f"  回复: {resp.json()['choices'][0]['message']['content'][:50]}")
    else:
        print(f"  响应: {resp.text[:200]}")
except Exception as e:
    print(f"  失败: {type(e).__name__}: {e}")
print()

# ---- 测试5: 用 APIClient（原生 HTTPAdapter）POST 大 payload ----
print("=" * 60)
print("测试5: APIClient POST 大 payload")
print("=" * 60)
sys.path.insert(0, "src")
from api_client import APIClient
client = APIClient(
    base_url=BASE_URL,
    api_key=API_KEY,
    timeout=60,
    rate_limit_rpm=30,
)
use_custom = (not client.verify_ssl) or client.force_tls12
print(f"  Adapter: {'_TLSAdapter' if use_custom else 'HTTPAdapter-native'}")
try:
    resp = client.post("/chat/completions", big_payload)
    print(f"  成功! 回复: {resp['choices'][0]['message']['content'][:50]}")
except Exception as e:
    print(f"  失败: {type(e).__name__}: {e}")
print()

print("=" * 60)
print("诊断完成")
print("=" * 60)
