"""
测试 Agent Plan 模型 (/api/plan/v3/chat/completions) 是否可正常调用。
同时验证 SSL 修复是否有效。
"""
import sys
import os
import ssl
import urllib3
import requests
from pathlib import Path

# 加载 .env 环境变量
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from api_client import create_vision_client

# ---- 环境诊断 ----
print("=" * 60)
print("环境信息")
print("=" * 60)
print(f"Python:       {sys.version}")
print(f"OpenSSL:      {ssl.OPENSSL_VERSION}")
print(f"urllib3:      {urllib3.__version__}")
print(f"requests:     {requests.__version__}")
print(f"Executable:   {sys.executable}")
print()

# ---- 客户端配置诊断 ----
client = create_vision_client()
print("=" * 60)
print("APIClient 配置")
print("=" * 60)
print(f"Base URL:     {client.base_url}")
print(f"API Key:      {client.api_key[:20]}...")
print(f"Force TLS1.2: {client.force_tls12}")
print(f"Verify SSL:   {client.verify_ssl}")

# 判断使用哪种 Adapter
use_custom_adapter = (not client.verify_ssl) or client.force_tls12
print(f"Adapter:      {'_TLSAdapter(自定义)' if use_custom_adapter else 'HTTPAdapter(原生)'}")
print()

model = os.environ.get("VISION_MODEL", "doubao-seed-2.0-pro")
print(f"测试模型:     {model}")
print()

# ---- 测试1: 用原生 requests 直接调用（基线对比）----
print("=" * 60)
print("测试1: 原生 requests 直接调用 /api/plan/v3/chat/completions")
print("=" * 60)
url = f"{client.base_url}/chat/completions"
headers = {
    "Authorization": f"Bearer {client.api_key}",
    "Content-Type": "application/json",
}
payload = {
    "model": model,
    "messages": [{"role": "user", "content": "你好，简单回复测试"}],
    "max_tokens": 50,
}
try:
    resp = requests.post(url, json=payload, headers=headers, timeout=30)
    print(f"  状态码: {resp.status_code}")
    if resp.status_code == 200:
        data = resp.json()
        print(f"  回复: {data['choices'][0]['message']['content']}")
    else:
        print(f"  响应: {resp.text[:300]}")
except Exception as e:
    print(f"  失败: {type(e).__name__}: {e}")
print()

# ---- 测试2: 用 APIClient 调用（验证 SSL 修复）----
print("=" * 60)
print("测试2: APIClient 调用 /api/plan/v3/chat/completions")
print("=" * 60)
try:
    resp = client.post("/chat/completions", payload)
    print(f"  成功!")
    print(f"  回复: {resp['choices'][0]['message']['content']}")
except Exception as e:
    print(f"  失败: {type(e).__name__}: {e}")
    import traceback
    traceback.print_exc()
print()

print("=" * 60)
print("测试完成")
print("=" * 60)
