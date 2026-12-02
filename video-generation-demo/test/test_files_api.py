"""测试 Files API 上传视频文件，获取 asset://ID 用于 V2V（历史调试脚本）

注意：
1. 本脚本 BASE_URL 硬编码为 /api/v3（对应开发期使用的标准 Key）。
2. 项目当前 API Key 为 Agent Plan 套餐，应改用 /api/plan/v3（实测可用）。
3. 项目当前默认 Seedance 1.5 Pro I2V 方案，不再走 V2V，此脚本仅作 Files API 参考。
"""
import os
import sys
import json
import requests
from pathlib import Path

# 环境变量
# 注意：端点取决于 Key 类型。Agent Plan Key 用 /api/plan/v3，标准 Key 用 /api/v3
API_KEY = os.environ.get("JIMENG_API_KEY", "").strip()
BASE_URL = os.environ.get("JIMENG_BASE_URL", "https://ark.cn-beijing.volces.com/api/plan/v3")
VIDEO_PATH = "job_data/模板视频.mp4"

if not API_KEY:
    print("跳过：未设置 JIMENG_API_KEY（本脚本不内置 key）。")
    sys.exit(0)

print("=" * 60)
print("测试 Files API 上传视频")
print("=" * 60)
print(f"API Key: {API_KEY[:20]}...")
print(f"视频路径: {VIDEO_PATH}")
print(f"视频存在: {Path(VIDEO_PATH).exists()}")
print(f"视频大小: {Path(VIDEO_PATH).stat().st_size / 1024:.1f} KB")
print()

# 步骤1: 上传文件
print("=" * 60)
print("步骤1: 上传视频文件到 Files API")
print("=" * 60)
headers = {"Authorization": f"Bearer {API_KEY}"}
try:
    with open(VIDEO_PATH, "rb") as f:
        resp = requests.post(
            f"{BASE_URL}/files",
            headers=headers,
            files={"file": f},
            data={"purpose": "user_data"},
            timeout=60,
        )
    print(f"状态码: {resp.status_code}")
    print(f"响应: {json.dumps(resp.json(), ensure_ascii=False, indent=2)}")
    
    if resp.status_code in (200, 201):
        file_id = resp.json().get("id")
        print(f"\nFile ID: {file_id}")
        print(f"Asset URL: asset://{file_id}")
    else:
        print("上传失败")
        sys.exit(1)
except Exception as e:
    print(f"异常: {type(e).__name__}: {e}")
    sys.exit(1)

print()

# 步骤2: 用 asset://ID 作为参考视频创建 V2V 任务
print("=" * 60)
print("步骤2: 用 asset://ID 创建 V2V 任务")
print("=" * 60)

# 先读取换装图作为 base64
image_path = "output/tryon_result.jpg"
from PIL import Image
import io
import base64

img = Image.open(image_path)
buf = io.BytesIO()
img.save(buf, format="JPEG", quality=90)
img_b64 = base64.b64encode(buf.getvalue()).decode()

payload = {
    "model": "doubao-seedance-2-0-260128",
    "content": [
        {
            "type": "text",
            "text": "以传入的图片作为人物形象参考，复刻参考视频的运镜方式与人物动作节奏进行生成。模特缓慢转身展示服装细节",
        },
        {
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"},
            "role": "reference_image",
        },
        {
            "type": "video_url",
            "video_url": {"url": f"asset://{file_id}"},
            "role": "reference_video",
        },
    ],
    "parameters": {
        "durationSeconds": 10,
        "aspectRatio": "9:16",
        "resolution": "720p",
        "generateAudio": False,
        "sampleCount": 1,
        "seed": -1,
    },
}

headers2 = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}
try:
    resp = requests.post(
        f"{BASE_URL}/contents/generations/tasks",
        headers=headers2,
        json=payload,
        timeout=30,
    )
    print(f"状态码: {resp.status_code}")
    print(f"响应: {json.dumps(resp.json(), ensure_ascii=False, indent=2)}")
except Exception as e:
    print(f"异常: {type(e).__name__}: {e}")

print()
print("=" * 60)
print("测试完成")
print("=" * 60)
