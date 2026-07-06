"""探测视频生成端点：对比 /api/v3 与 /api/plan/v3，确认哪个可用于 Seedance I2V。

策略：
1. 用真实换装图（output/tryon_result.jpg）构造一个最小的 I2V 任务 payload
2. 分别向两个端点 POST /contents/generations/tasks
3. 打印各自的 HTTP 状态码与响应体
4. 对能成功创建任务的端点，记录 task_id 供后续轮询

不下载视频，只验证任务能否创建。
"""
import os
import sys
import json
import base64
import io
import requests
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT / "src"))

API_KEY = os.environ.get("JIMENG_API_KEY", "")
IMAGE_PATH = ROOT / "output" / "tryon_result.jpg"
MODEL = os.environ.get("SEEDANCE_MODEL", "doubao-seedance-1.5-pro")

ENDPOINTS = [
    ("标准端点 /api/v3", "https://ark.cn-beijing.volces.com/api/v3"),
    ("Agent Plan /api/plan/v3", "https://ark.cn-beijing.volces.com/api/plan/v3"),
]

print("=" * 60)
print("Seedance 端点探测")
print("=" * 60)
print(f"API Key: {API_KEY[:20]}...{API_KEY[-6:]}")
print(f"Model:   {MODEL}")
print(f"Image:   {IMAGE_PATH}  exists={IMAGE_PATH.exists()}")
if not API_KEY:
    print("!! 缺少 JIMENG_API_KEY，请检查 .env")
    sys.exit(1)
if not IMAGE_PATH.exists():
    print("!! 换装图不存在，无法测试")
    sys.exit(1)

# 读取图片并 base64 编码（缩小尺寸降低 payload）
from PIL import Image
img = Image.open(IMAGE_PATH)
print(f"原图尺寸: {img.size}")
# 缩小到最长边 720，降低 payload 大小，加快上传
img.thumbnail((720, 1280))
buf = io.BytesIO()
img.save(buf, format="JPEG", quality=85)
img_b64 = base64.b64encode(buf.getvalue()).decode()
print(f"压缩后尺寸: {img.size}, base64 长度: {len(img_b64)} chars ({len(img_b64)/1024:.1f} KB)")
print()

payload = {
    "model": MODEL,
    "content": [
        {"type": "text", "text": "模特保持正面站姿，身体轻微 sway，缓慢转头看向镜头，镜头从全身缓慢推近至半身，白色背景，电商时尚摄影风格"},
        {
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"},
            "role": "first_frame",
        },
    ],
    "parameters": {
        "durationSeconds": 5,   # 用最短时长省钱
        "aspectRatio": "9:16",
        "resolution": "720p",
        "generateAudio": False,
        "sampleCount": 1,
        "seed": -1,
    },
}

headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

results = {}
for label, base in ENDPOINTS:
    print("=" * 60)
    print(f"测试: {label}")
    print(f"POST {base}/contents/generations/tasks")
    print("=" * 60)
    try:
        resp = requests.post(
            f"{base}/contents/generations/tasks",
            headers=headers,
            json=payload,
            timeout=30,
        )
        print(f"状态码: {resp.status_code}")
        try:
            body = resp.json()
            print(f"响应: {json.dumps(body, ensure_ascii=False, indent=2)[:800]}")
        except Exception:
            print(f"响应(非JSON): {resp.text[:500]}")
        results[label] = {"status_code": resp.status_code, "body": resp.text[:1000]}
        if resp.status_code in (200, 201):
            task_id = (resp.json() or {}).get("id") or (resp.json() or {}).get("task_id")
            if task_id:
                print(f">>> 任务创建成功: task_id={task_id}")
                results[label]["task_id"] = task_id
    except Exception as e:
        print(f"异常: {type(e).__name__}: {e}")
        results[label] = {"error": str(e)}
    print()

print("=" * 60)
print("探测总结")
print("=" * 60)
for label, r in results.items():
    print(f"{label}:")
    print(f"  status_code: {r.get('status_code', 'N/A')}")
    print(f"  task_id:     {r.get('task_id', 'N/A')}")
    print(f"  error:       {r.get('error', 'N/A')}")
    print(f"  body:        {r.get('body', '')[:200]}")
