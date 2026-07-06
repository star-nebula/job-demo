"""测试视频生成端点的 SSL 连接

注意：端点与 API Key 类型相关（实测 2026-07）：
  - Agent Plan 套餐 Key -> /api/plan/v3（视频生成+视频理解均可）
  - 标准 Key            -> /api/v3
本脚本用 .env 中的 JIMENG_BASE_URL，仅做 SSL 握手层诊断。
"""
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from api_client import create_seedance_client

client = create_seedance_client()
print(f"Base URL:     {client.base_url}")
print(f"Force TLS1.2: {client.force_tls12}")
print(f"Verify SSL:   {client.verify_ssl}")
use_custom = (not client.verify_ssl) or client.force_tls12
adapter_name = "_TLSAdapter" if use_custom else "HTTPAdapter-native"
print(f"Adapter:      {adapter_name}")
print()

# 测试连接: GET /api/v3 应返回 401 或 404，证明SSL连接正常
print("Testing SSL connection to /api/v3 ...")
try:
    resp = client.session.get(client.base_url, timeout=15)
    print(f"Status: {resp.status_code} - SSL OK!")
except Exception as e:
    print(f"Failed: {type(e).__name__}: {e}")
