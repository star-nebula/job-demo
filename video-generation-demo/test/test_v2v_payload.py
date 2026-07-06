"""
V2V 流程验证脚本（Mock 测试）
============================
验证：从换装图 + 模板视频 -> Seedance 2.0 多模态参考请求的完整链路
不调用真实 API，仅验证 payload 构造和参数传递是否正确。
"""
import sys
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from video_generator import VideoGenerator


class MockClient:
    """模拟 API Client，捕获请求 payload"""
    def __init__(self):
        self.last_payload = None
        self.captured_task_id = "test-task-12345"

    def post(self, endpoint, payload, **kwargs):
        self.last_payload = payload
        print(f"\n[MOCK] POST {endpoint}")
        return {"task_id": self.captured_task_id}

    def get(self, endpoint, **kwargs):
        print(f"[MOCK] GET {endpoint}")
        # 返回一个模拟的成功响应（含视频下载 URL）
        return {
            "data": {
                "status": "SUCCEEDED",
                "content": {
                    "video_url": "https://example.com/mock_video.mp4"
                }
            }
        }

    @property
    def session(self):
        class MockSession:
            def get(self, url, **kwargs):
                class MockResp:
                    def raise_for_status(self): pass
                    content = b"mock_video_bytes"
                return MockResp()
        return MockSession()


def test_v2v_payload():
    """测试：带参考视频的 V2V payload 构造"""
    image_path = str(PROJECT_ROOT / "job_data" / "AI模特.jpg")
    video_path = str(PROJECT_ROOT / "job_data" / "模板视频.mp4")

    print("=" * 60)
    print("Test 1: 验证 V2V Payload 构造")
    print("=" * 60)
    print(f"输入图片: {image_path}")
    print(f"参考视频: {video_path}")

    # 创建 VideoGenerator 并注入 MockClient
    mock_client = MockClient()
    generator = VideoGenerator(client=mock_client)

    # 调用生成（内部会走到 _generate_seedance_i2v）
    # 由于 mock get 返回了假视频 URL，最终会尝试下载假 bytes
    # 这里不执行完整流程，而是手动调用内部方法来验证 payload
    img = generator.preprocessor.load_and_validate(image_path)
    img_b64 = generator.preprocessor.to_base64(img)
    # V2V 模式下参考视频用 asset://ID（模拟 Files API 上传后的 URL）
    ref_video_url = "asset://file-test-mock-id"

    print(f"\n图片 base64 长度: {len(img_b64)} chars")
    print(f"参考视频 URL: {ref_video_url}")

    # 直接调用内部方法构造请求
    raw_video = generator._generate_seedance_i2v(
        image_b64=img_b64,
        prompt="模特缓慢转身展示服装细节",
        target_duration=10,
        ratio="9:16",
        resolution="720p",
        reference_video_url=ref_video_url,
        model="doubao-seedance-2-0-260128",
    )

    payload = mock_client.last_payload
    assert payload is not None, "Payload 未被捕获！"

    print(f"\n[验证通过] 请求已构造")
    print(f"  Model: {payload.get('model')}")

    content = payload.get("content", [])
    types = [c.get("type") for c in content]
    print(f"  Content types: {types}")

    # 验证必须包含 text, image_url, video_url
    assert "text" in types, "缺少 text"
    assert "image_url" in types, "缺少 image_url"
    assert "video_url" in types, "缺少 video_url（V2V 核心）"

    # 验证角色
    img_item = next(c for c in content if c["type"] == "image_url")
    vid_item = next(c for c in content if c["type"] == "video_url")
    assert img_item.get("role") == "reference_image", f"image_url role 错误: {img_item.get('role')}"
    assert vid_item.get("role") == "reference_video", f"video_url role 错误: {vid_item.get('role')}"

    # 验证视频 URL 格式（asset:// 或 http(s)://）
    vid_url = vid_item["video_url"]["url"]
    assert vid_url.startswith(("asset://", "http://", "https://")), f"视频 URL 格式错误: {vid_url[:50]}..."

    # 验证 prompt 是否被自动增强
    text_item = next(c for c in content if c["type"] == "text")
    prompt_text = text_item["text"]
    assert "复刻参考视频" in prompt_text, f"Prompt 未被自动增强: {prompt_text[:100]}"

    print(f"  image_url role: {img_item.get('role')} [OK]")
    print(f"  video_url role: {vid_item.get('role')} [OK]")
    print(f"  视频 URL 前缀: {vid_url[:30]}... [OK]")
    print(f"  Prompt 增强: [OK]")

    # 打印完整 payload 供检查
    print("\n" + "=" * 60)
    print("完整 Payload (content 部分):")
    print("=" * 60)
    # 将 base64 内容截断后打印
    safe_payload = json.loads(json.dumps(payload))
    for item in safe_payload.get("content", []):
        if item.get("type") in ("image_url", "video_url"):
            url = item.get("image_url", {}).get("url") or item.get("video_url", {}).get("url")
            if url and len(url) > 100:
                item[item["type"]]["url"] = url[:80] + "... (truncated, total " + str(len(url)) + " chars)"
    print(json.dumps(safe_payload, ensure_ascii=False, indent=2))

    print("\n" + "=" * 60)
    print("Test 1 结果: 全部通过 [OK]")
    print("=" * 60)


def test_i2v_only_payload():
    """测试：不带参考视频的传统 I2V payload 构造"""
    image_path = str(PROJECT_ROOT / "job_data" / "AI模特.jpg")

    print("\n" + "=" * 60)
    print("Test 2: 验证纯 I2V Payload 构造（无参考视频）")
    print("=" * 60)

    mock_client = MockClient()
    generator = VideoGenerator(client=mock_client)

    img = generator.preprocessor.load_and_validate(image_path)
    img_b64 = generator.preprocessor.to_base64(img)

    raw_video = generator._generate_seedance_i2v(
        image_b64=img_b64,
        prompt="模特缓慢转身",
        target_duration=10,
        reference_video_url=None,
    )

    payload = mock_client.last_payload
    content = payload.get("content", [])
    types = [c.get("type") for c in content]

    assert "text" in types
    assert "image_url" in types
    assert "video_url" not in types, "纯 I2V 不应包含 video_url"

    print(f"  Content types: {types} [OK]")
    print(f"  不包含 video_url: [OK]")
    print("\n" + "=" * 60)
    print("Test 2 结果: 全部通过 [OK]")
    print("=" * 60)


if __name__ == "__main__":
    test_v2v_payload()
    test_i2v_only_payload()
    print("\n\n所有测试通过！V2V 多模态参考流程已就绪，可以接入真实 API 运行。")
