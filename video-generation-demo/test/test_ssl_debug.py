"""
SSL/TLS 连接诊断脚本
对比测试 /api/v3 和 /api/plan/v3 的 SSL 连接差异

注意：端点与 API Key 类型相关（实测 2026-07）：
  - Agent Plan 套餐 Key -> /api/plan/v3（视频生成+视频理解均可）
  - 标准 Key            -> /api/v3
本脚本仅做 SSL 握手层诊断，不涉及 Key 鉴权。
"""
import sys
import ssl
import socket
import urllib3
import requests
import certifi

print("=" * 60)
print("SSL/TLS 连接诊断")
print("=" * 60)
print(f"Python: {sys.version}")
print(f"OpenSSL: {ssl.OPENSSL_VERSION}")
print(f"Platform: {sys.platform}")
print(f"urllib3: {urllib3.__version__}")
print(f"requests: {requests.__version__}")
print(f"certifi: {certifi.__version__}")
print()

# 测试1: 直接用 socket + ssl 检查服务器 TLS 配置
HOST = "ark.cn-beijing.volces.com"
PORT = 443

print("=" * 60)
print("测试1: 直接 SSL 握手")
print("=" * 60)

def test_tls_version(host, port, tls_version=None):
    """测试指定 TLS 版本能否握手成功"""
    try:
        context = ssl.create_default_context()
        if tls_version:
            context.minimum_version = tls_version
            context.maximum_version = tls_version
        
        with socket.create_connection((host, port), timeout=10) as sock:
            with context.wrap_socket(sock, server_hostname=host) as ssock:
                cipher = ssock.cipher()
                version = ssock.version()
                print(f"  TLS 版本: {version}, 密码套件: {cipher[0]}")
                print(f"  证书主题: {ssock.getpeercert().get('subject')}")
                return True
    except Exception as e:
        print(f"  失败: {e}")
        return False

for version_name, version_const in [
    ("TLS 1.0", ssl.TLSVersion.TLSv1),
    ("TLS 1.1", ssl.TLSVersion.TLSv1_1),
    ("TLS 1.2", ssl.TLSVersion.TLSv1_2),
    ("TLS 1.3", ssl.TLSVersion.TLSv1_3),
]:
    print(f"\n  尝试 {version_name}:")
    test_tls_version(HOST, PORT, version_const)

print()
print("=" * 60)
print("测试2: 使用 requests 访问 /api/v3 (标准 Key 的视频生成端点)")
print("=" * 60)

url_v3 = "https://ark.cn-beijing.volces.com/api/v3"
try:
    resp = requests.get(url_v3, timeout=10)
    print(f"  状态码: {resp.status_code}")
    print(f"  成功!")
except Exception as e:
    print(f"  失败: {type(e).__name__}: {e}")

print()
print("=" * 60)
print("测试3: 使用 requests 访问 /api/plan/v3 (Agent Plan端点)")
print("=" * 60)

url_plan = "https://ark.cn-beijing.volces.com/api/plan/v3"
try:
    resp = requests.get(url_plan, timeout=10)
    print(f"  状态码: {resp.status_code}")
    print(f"  成功!")
except Exception as e:
    print(f"  失败: {type(e).__name__}: {e}")

print()
print("=" * 60)
print("测试4: 对比两个端点的 SSL 证书链")
print("=" * 60)

import subprocess
for path in ["/api/v3", "/api/plan/v3"]:
    print(f"\n  端点: {path}")
    try:
        # 使用 openssl s_client 查看证书详情
        result = subprocess.run(
            ["openssl", "s_client", "-connect", f"{HOST}:443", "-servername", HOST],
            input=f"GET {path} HTTP/1.1\r\nHost: {HOST}\r\n\r\n",
            capture_output=True,
            text=True,
            timeout=10,
        )
        # 提取证书信息
        stdout = result.stdout
        if "Verify return code" in stdout:
            for line in stdout.split("\n"):
                if "Verify return code" in line or "Protocol" in line or "Cipher" in line:
                    print(f"    {line.strip()}")
    except Exception as e:
        print(f"    openssl 命令失败: {e}")

print()
print("=" * 60)
print("测试5: 使用自定义 SSLContext 访问 /api/plan/v3")
print("=" * 60)

# 尝试多种 SSL 配置
configs = [
    ("默认", None),
    ("TLS 1.2 only", ssl.TLSVersion.TLSv1_2),
    ("TLS 1.3 only", ssl.TLSVersion.TLSv1_3),
]

for name, tls_ver in configs:
    print(f"\n  配置: {name}")
    try:
        ctx = ssl.create_default_context()
        if tls_ver:
            ctx.minimum_version = tls_ver
            ctx.maximum_version = tls_ver
        
        session = requests.Session()
        session.mount("https://", requests.adapters.HTTPAdapter())
        
        # 通过 urllib3 的 PoolManager 传入 ssl_context
        http = urllib3.PoolManager(
            ssl_context=ctx,
            cert_reqs='CERT_REQUIRED',
            ca_certs=certifi.where(),
        )
        resp = http.request('GET', url_plan, timeout=10)
        print(f"    状态码: {resp.status}")
        print(f"    成功!")
    except Exception as e:
        print(f"    失败: {type(e).__name__}: {str(e)[:100]}")

print()
print("=" * 60)
print("测试6: 检查系统 CA 证书")
print("=" * 60)
print(f"  certifi 路径: {certifi.where()}")
print(f"  文件存在: {__import__('os').path.exists(certifi.where())}")

print()
print("=" * 60)
print("诊断完成")
print("=" * 60)
