"""轮询已创建的 Seedance 任务，验证项目的轮询+下载逻辑是否正常。

复用项目自带 APIClient（base_url 来自 .env = /api/plan/v3），
完整跑通：GET /contents/generations/tasks/{id} -> 提取 video_url -> 下载 -> 保存。
"""
import os
import sys
import time
import json
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT / "src"))

from api_client import create_seedance_client
from video_generator import VideoGenerator

# 任务 ID（由 test_endpoint_probe.py 创建）
TASK_ID = sys.argv[1] if len(sys.argv) > 1 else "cgt-20260706185532-wclc5"
OUTPUT = ROOT / "output" / "probe_result.mp4"

client = create_seedance_client()


def _manual_find_video_url(data):
    """递归查找视频 URL 兜底逻辑。"""
    import re
    def _find(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("video_url", "url") and isinstance(v, str) and ("mp4" in v or "http" in v):
                    return v
                r = _find(v)
                if r:
                    return r
        elif isinstance(obj, list):
            for item in obj:
                r = _find(item)
                if r:
                    return r
        elif isinstance(obj, str) and re.match(r"https?://.*\.(mp4|m3u8)", obj):
            return obj
        return None
    return _find(data)


print(f"Base URL: {client.base_url}")
print(f"轮询任务: {TASK_ID}")
print()

start = time.time()
timeout = 600
interval = 5
last_status = None

while time.time() - start < timeout:
    try:
        resp = client.get(f"/contents/generations/tasks/{TASK_ID}")
    except Exception as e:
        print(f"[!] GET 异常: {type(e).__name__}: {e}")
        time.sleep(interval)
        continue

    data = resp.get("data", resp)
    status = str(data.get("status", "")).upper()
    elapsed = time.time() - start

    if status != last_status:
        print(f"[{elapsed:5.1f}s] status={status}")
        # 状态变化时打印完整响应便于观察结构
        print(f"        raw keys: {list(data.keys())}")
        last_status = status
    else:
        # 同状态只打印简略信息
        print(f"[{elapsed:5.1f}s] status={status} ...")

    if status in ("SUCCEEDED", "SUCCESS", "SUCCEED"):
        print("\n=== 任务成功，提取视频 URL ===")
        print("完整响应结构:")
        print(json.dumps(resp, ensure_ascii=False, indent=2)[:1500])

        video_url = data.get("content", {}).get("video_url") if isinstance(data.get("content"), dict) else None
        if not video_url:
            print(f"[!] content.video_url 未找到，尝试 _extract_seedance_video_url")
            gen = VideoGenerator(client=create_seedance_client())
            video_url = gen._extract_seedance_video_url(data)
        if not video_url:
            print(f"[!] 仍未找到，尝试手动递归查找")
            video_url = _manual_find_video_url(data)
        print(f"\nvideo_url: {video_url}")

        if not video_url:
            print("!! 未找到视频 URL")
            sys.exit(2)

        print("\n=== 下载视频 ===")
        video_resp = client.session.get(video_url, timeout=120)
        video_resp.raise_for_status()
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT, "wb") as f:
            f.write(video_resp.content)
        size_mb = OUTPUT.stat().st_size / 1024 / 1024
        print(f"下载完成: {OUTPUT} ({size_mb:.2f} MB)")

        # 分析视频元数据
        info = VideoGenerator.analyze_video(str(OUTPUT))
        print(f"\n视频元数据: {json.dumps(info, ensure_ascii=False, indent=2)}")
        break

    elif status in ("FAILED", "ERROR", "FAIL"):
        print("\n!! 任务失败")
        print(json.dumps(resp, ensure_ascii=False, indent=2))
        sys.exit(3)

    time.sleep(interval)
else:
    print(f"\n!! 轮询超时 ({timeout}s)")
    sys.exit(4)
