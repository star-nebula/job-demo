"""
Seedance 2.0 多模态参考 V2V API 测试（历史调试脚本）
=====================================================
注意：
1. API Key 从环境变量 JIMENG_API_KEY 读取；未设置则跳过，不内置任何 key。
2. 项目当前默认 Seedance 1.5 Pro I2V 方案，不再走 V2V；此脚本仅作 V2V payload 参考。
3. 端点选择结论（实测 2026-07，详见 README/docs）：
   - Agent Plan 套餐 Key -> /api/plan/v3（视频生成+视频理解均可）
   - 标准 Key            -> /api/v3
"""
import json
import os
import sys

import requests

# 端点取决于 Key 类型；此处为开发期标准 Key 的写法
API_KEY = os.environ.get("JIMENG_API_KEY", "").strip()
if not API_KEY:
    print("跳过：未设置 JIMENG_API_KEY（本脚本不内置 key）。")
    sys.exit(0)

url = "https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks"
headers = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {API_KEY}",
}

payload = {
    "model": "doubao-seedance-2-0-260128",
    "content": [
        {
            "type": "text",
            "text": "全程使用视频1的第一视角构图，全程使用音频1作为背景音乐。第一人称视角果茶宣传广告，seedance牌苹苹安安苹果果茶限定款"
        },
        {
            "type": "image_url",
            "image_url": {
                "url": "https://ark-project.tos-cn-beijing.volces.com/doc_image/r2v_tea_pic1.jpg"
            },
            "role": "reference_image"
        },
        {
            "type": "image_url",
            "image_url": {
                "url": "https://ark-project.tos-cn-beijing.volces.com/doc_image/r2v_tea_pic2.jpg"
            },
            "role": "reference_image"
        },
        {
            "type": "video_url",
            "video_url": {
                "url": "https://ark-project.tos-cn-beijing.volces.com/doc_video/r2v_tea_video1.mp4"
            },
            "role": "reference_video"
        },
        {
            "type": "audio_url",
            "audio_url": {
                "url": "https://ark-project.tos-cn-beijing.volces.com/doc_audio/r2v_tea_audio1.mp3"
            },
            "role": "reference_audio"
        }
    ],
    "parameters": {
        "generateAudio": True,
        "aspectRatio": "16:9",
        "durationSeconds": 11,
        "watermark": False
    }
}

print("=" * 60)
print("测试 Seedance 2.0 V2V API")
print(f"端点: {url}")
print(f"模型: {payload['model']}")
print("=" * 60)

try:
    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    print(f"\n状态码: {resp.status_code}")
    print(f"响应:\n{json.dumps(resp.json(), ensure_ascii=False, indent=2)}")
except Exception as e:
    print(f"\n请求异常: {e}")
