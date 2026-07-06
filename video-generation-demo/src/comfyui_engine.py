"""
ComfyUI 通用引擎基类 (ComfyUI Engine)
======================================
功能: 封装 ComfyUI API 的通用调用逻辑，供各业务引擎（换装/姿态重绘/...）复用。

提供:
  - 工作流 JSON 加载（参数化 required_nodes）
  - 通用命名槽位占位符替换（支持任意数量的图片/文本槽位）
  - 任务提交 / 轮询 / 结果下载 三段式流程
  - ComfyUI 连通性检测

通信协议（与具体工作流无关）:
  POST /prompt  {"prompt": <workflow_json>}  -> {"prompt_id": "..."}
  GET  /history/{prompt_id}                   -> {prompt_id: {"outputs": {...}}}
  GET  /view?filename=&subfolder=&type=output -> 图片二进制

依赖: requests, PIL
"""

import io
import json
import time
import logging
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple
from PIL import Image

from api_client import APIClient, create_comfyui_client
from image_preprocessor import ImagePreprocessor

logger = logging.getLogger(__name__)


class ComfyUIEngine:
    """
    ComfyUI 通用引擎基类。

    子类只需:
      1. 定义 WORKFLOW_TEMPLATES（声明 workflow_file / required_nodes）
      2. 实现 build_workflow_payload 或复用基类通用版
      3. 实现具体的业务方法（如 tryon_single / repaint_single）
    """

    # 子类覆盖：工作流模板表
    WORKFLOW_TEMPLATES: Dict[str, Dict[str, Any]] = {}

    def __init__(
        self,
        preprocessor: Optional[ImagePreprocessor] = None,
        client: Optional[APIClient] = None,
        workflow_config: Optional[Dict] = None,
    ):
        """
        Args:
            preprocessor: 图像预处理器（默认自动创建）
            client: ComfyUI API 客户端（默认按 workflow_config 自动创建）
            workflow_config: 工作流配置，可含 host/port/workflow_file/timeout
        """
        self.preprocessor = preprocessor or ImagePreprocessor()
        self.workflow_config = workflow_config or {}

        if client:
            self.client = client
        else:
            host = self.workflow_config.get("host", "127.0.0.1")
            port = self.workflow_config.get("port", 8188)
            self.client = create_comfyui_client(host, port)

    # ------------------------------------------------------------------
    # 工作流管理
    # ------------------------------------------------------------------

    def load_workflow(
        self,
        workflow_path: str,
        template_key: Optional[str] = None,
    ) -> Dict:
        """
        加载 ComfyUI 工作流 JSON，可选校验必需节点。

        Args:
            workflow_path: workflow JSON 文件路径
            template_key: WORKFLOW_TEMPLATES 中的 key，用于校验 required_nodes；
                          None 时跳过校验

        Returns:
            工作流字典
        """
        path = Path(workflow_path)
        if not path.exists():
            raise FileNotFoundError(
                f"ComfyUI 工作流文件不存在: {path.absolute()}\n"
                "请先运行对应引擎的 __main__ 生成模板，或在 ComfyUI 中搭建并保存。"
            )

        with open(path, "r", encoding="utf-8") as f:
            workflow = json.load(f)

        # 可选节点校验
        if template_key and template_key in self.WORKFLOW_TEMPLATES:
            required = self.WORKFLOW_TEMPLATES[template_key].get("required_nodes", [])
            nodes = [n.get("class_type", "") for n in workflow.values()
                     if isinstance(n, dict)]
            missing = [n for n in required if n not in nodes]
            if missing:
                logger.warning(f"工作流可能缺少节点: {missing}")

        return workflow

    def build_workflow_payload(
        self,
        workflow: Dict,
        slots: Dict[str, str],
        filename_prefix: str = "comfyui_",
    ) -> Dict:
        """
        通用命名槽位占位符替换。

        机制:
          遍历所有节点，按 class_type 处理：
            - LoadImage: inputs.image == "{NAME}_PLACEHOLDER"
                        -> 先通过 /upload/image 上传图片，再用返回的文件名引用
            - CLIPTextEncode: inputs.text == "{NAME}_PLACEHOLDER" -> slots[NAME]
            - SaveImage: inputs.filename_prefix -> filename_prefix
          NAME 为 slots 字典的 key。

        图片槽位识别：slot 值以 "base64:" 开头的视为图片 base64 数据，
        会被上传到 ComfyUI 并替换为文件名；否则视为纯文本。

        Args:
            workflow: 工作流 JSON（会被深拷贝，不修改原对象）
            slots: 槽位字典，key 为名称，value 为 base64 字符串（图片，需带
                   "base64:" 前缀）或普通字符串（文本）
            filename_prefix: SaveImage 输出文件名前缀

        Returns:
            {"prompt": <处理后的 workflow>}
        """
        payload = json.loads(json.dumps(workflow))  # 深拷贝
        replaced = {name: False for name in slots}

        # 构建占位符 -> 槽位名 映射
        placeholders = {f"{name}_PLACEHOLDER": name for name in slots}

        # 预处理图片槽位：先上传到 ComfyUI，缓存文件名
        # 这样同一张图被多个节点引用时只上传一次
        uploaded_names: Dict[str, str] = {}  # slot_name -> uploaded filename
        for name, value in slots.items():
            if isinstance(value, str) and value.startswith("base64:"):
                # 图片槽位：上传到 ComfyUI temp 目录
                uploaded = self._upload_image(value, name)
                uploaded_names[name] = uploaded

        for node_id, node_data in payload.items():
            if not isinstance(node_data, dict):
                continue
            class_type = node_data.get("class_type", "")
            inputs = node_data.get("inputs", {})

            if class_type == "LoadImage":
                image_value = inputs.get("image", "")
                if image_value in placeholders:
                    name = placeholders[image_value]
                    if name in uploaded_names:
                        inputs["image"] = uploaded_names[name]
                        replaced[name] = True
                    else:
                        # 兼容：如果 slot 值不是 base64 前缀，直接当文件名用
                        inputs["image"] = slots[name]
                        replaced[name] = True

            elif class_type == "CLIPTextEncode":
                text_value = inputs.get("text", "")
                if text_value in placeholders:
                    name = placeholders[text_value]
                    # 文本槽位：去掉可能的 base64: 前缀（文本不应有）
                    val = slots[name]
                    if isinstance(val, str) and val.startswith("base64:"):
                        val = val[len("base64:"):]
                    inputs["text"] = val
                    replaced[name] = True

            elif class_type == "SaveImage":
                inputs["filename_prefix"] = filename_prefix

        for name, ok in replaced.items():
            if not ok:
                logger.warning(f"未在工作流中找到占位符 {name}_PLACEHOLDER")

        return {"prompt": payload}

    # ------------------------------------------------------------------
    # 图片上传
    # ------------------------------------------------------------------

    def _upload_image(self, b64_data: str, slot_name: str = "") -> str:
        """
        将 base64 图片上传到 ComfyUI 的 temp 目录，返回可被 LoadImage 引用的文件名。

        ComfyUI 当前版本不再支持 LoadImage 的 "base64:" 内联前缀，必须先通过
        POST /upload/image 上传图片，再用返回的 name 字段引用。

        Args:
            b64_data: base64 编码的图片数据（可带或不带 "base64:" 前缀）
            slot_name: 槽位名（用于生成唯一文件名，便于调试）

        Returns:
            ComfyUI 可识别的图片文件名（如 "repaint_base_abc123.png"）
        """
        import base64
        import uuid

        # 去掉前缀
        raw = b64_data[len("base64:"):] if b64_data.startswith("base64:") else b64_data
        img_bytes = base64.b64decode(raw)

        # 生成唯一文件名
        uid = uuid.uuid4().hex[:8]
        prefix = slot_name.lower() or "img"
        filename = f"{prefix}_{uid}.png"

        # 构建 multipart/form-data 请求
        boundary = uuid.uuid4().hex
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'
            f"Content-Type: image/png\r\n\r\n"
        ).encode() + img_bytes + b"\r\n"
        body += (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="type"\r\n\r\n'
            f"input\r\n"
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="subfolder"\r\n\r\n'
            f"\r\n"
            f"--{boundary}--\r\n"
        ).encode()

        resp = self.client.session.post(
            f"{self.client.base_url}/upload/image",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            timeout=60,
        )
        resp.raise_for_status()
        result = resp.json()

        # ComfyUI 返回 {name, subfolder, type}
        name = result.get("name", filename)
        subfolder = result.get("subfolder", "")
        # LoadImage 的 image 字段：如果有 subfolder，格式为 "subfolder/name"
        ref = f"{subfolder}/{name}" if subfolder else name
        logger.debug(f"图片已上传: {slot_name} -> {ref} ({len(img_bytes)/1024:.0f}KB)")
        return ref

    # ------------------------------------------------------------------
    # ComfyUI 通信（通用三段式）
    # ------------------------------------------------------------------

    def submit_and_poll(
        self,
        workflow: Dict,
        slots: Dict[str, str],
        filename_prefix: str = "comfyui_",
        timeout: int = 300,
    ) -> Image.Image:
        """
        便捷方法：构建 payload -> 提交 -> 轮询 -> 下载结果。

        Args:
            workflow: 工作流 JSON
            slots: 占位符槽位
            filename_prefix: 输出文件名前缀
            timeout: 轮询超时(秒)

        Returns:
            结果 PIL Image
        """
        payload = self.build_workflow_payload(workflow, slots, filename_prefix)
        prompt_id = self._submit_workflow(payload)
        return self._poll_comfyui_result(prompt_id, timeout=timeout)

    def _submit_workflow(self, payload: Dict) -> str:
        """提交工作流到 ComfyUI，返回 prompt_id。"""
        resp = self.client.post("/prompt", payload)
        prompt_id = resp.get("prompt_id")
        if not prompt_id:
            raise RuntimeError(f"ComfyUI 未返回 prompt_id: {resp}")
        logger.info(f"ComfyUI 任务已提交: prompt_id={prompt_id}")
        return prompt_id

    def _poll_comfyui_result(
        self,
        prompt_id: str,
        timeout: int = 300,
        interval: int = 2,
    ) -> Image.Image:
        """
        轮询 ComfyUI 任务状态并下载结果图像。

        Args:
            prompt_id: ComfyUI 返回的任务 ID
            timeout: 最大等待时间(秒)
            interval: 轮询间隔(秒)

        Returns:
            结果 PIL Image

        Raises:
            TimeoutError: 超时未完成
        """
        start_time = time.time()

        while time.time() - start_time < timeout:
            resp = self.client.get(f"/history/{prompt_id}")

            if prompt_id in resp and resp[prompt_id].get("outputs"):
                outputs = resp[prompt_id]["outputs"]
                # 找到第一个输出图像
                for node_id, node_output in outputs.items():
                    if "images" in node_output and node_output["images"]:
                        image_info = node_output["images"][0]
                        filename = image_info["filename"]
                        subfolder = image_info.get("subfolder", "")

                        img_bytes = self.client.download(
                            "/view",
                            params={
                                "filename": filename,
                                "subfolder": subfolder,
                                "type": "output",
                            },
                        )
                        logger.info(f"ComfyUI 任务完成，获取结果: {filename}")
                        return Image.open(io.BytesIO(img_bytes))

            time.sleep(interval)

        raise TimeoutError(f"ComfyUI 任务超时: prompt_id={prompt_id}")

    # ------------------------------------------------------------------
    # 环境检测
    # ------------------------------------------------------------------

    def check_connectivity(self) -> bool:
        """
        检测 ComfyUI 是否在线。

        Returns:
            True 表示可连接
        """
        try:
            resp = self.client.session.get(
                f"{self.client.base_url}/system_stats", timeout=10
            )
            ok = resp.status_code == 200
            if ok:
                logger.info(f"ComfyUI 连接正常: {self.client.base_url}")
            else:
                logger.warning(f"ComfyUI 连接异常: HTTP {resp.status_code}")
            return ok
        except Exception as e:
            logger.warning(f"ComfyUI 无法连接: {self.client.base_url} ({e})")
            return False

    def check_node_available(self, node_type: str) -> bool:
        """
        检测 ComfyUI 是否安装了指定节点类型。

        Args:
            node_type: 节点 class_type，如 "DWPreprocessor"

        Returns:
            True 表示该节点可用
        """
        try:
            resp = self.client.session.get(
                f"{self.client.base_url}/object_info/{node_type}", timeout=10
            )
            ok = resp.status_code == 200
            if ok:
                logger.debug(f"ComfyUI 节点可用: {node_type}")
            else:
                logger.warning(f"ComfyUI 节点缺失: {node_type} (HTTP {resp.status_code})")
            return ok
        except Exception as e:
            logger.warning(f"检测节点 {node_type} 失败: {e}")
            return False


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("ComfyUIEngine 基类已加载")
    print("子类示例:")
    print("  class MyEngine(ComfyUIEngine):")
    print("      WORKFLOW_TEMPLATES = {...}")
    print("      def my_task(self, ...): ...")
