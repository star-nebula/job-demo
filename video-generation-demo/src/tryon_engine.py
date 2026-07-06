"""
换装引擎模块 (Try-On Engine)
============================
功能: 对接虚拟换装模型 IDM-VTON (ComfyUI)
实现方式: 通过 ComfyUI API 提交工作流，本地/云端 GPU 执行推理

重构说明 (shotwise v2):
  本类已重构为继承 ComfyUIEngine 基类，复用通用的提交/轮询/下载逻辑。
  原有的换装行为完全不变，仅通信层改为复用基类。
"""

import json
import io
import logging
from pathlib import Path
from typing import Optional, Dict, Any, Tuple
from PIL import Image

from comfyui_engine import ComfyUIEngine
from image_preprocessor import ImagePreprocessor

logger = logging.getLogger(__name__)


class TryOnEngine(ComfyUIEngine):
    """
    虚拟换装引擎。

    职责:
    1. 预处理输入图片（产品图 + 模特图）
    2. 通过 ComfyUI API 提交 IDM-VTON 工作流
    3. 轮询任务状态并下载换装结果
    4. 后处理并保存结果图

    当前仅支持 backend="comfyui"。
    继承 ComfyUIEngine 复用通用通信逻辑。
    """

    # 工作流配置（基类 WORKFLOW_TEMPLATES 的子类实例）
    WORKFLOW_TEMPLATES = {
        "comfyui_idmvton": {
            "type": "comfyui",
            "description": "ComfyUI + IDM-VTON 工作流",
            "workflow_file": "config/workflow_idm_vton.json",
            "required_nodes": ["LoadImage", "IDMVTON", "KSampler", "SaveImage"],
        },
    }

    def __init__(
        self,
        backend: str = "comfyui",
        preprocessor: Optional[ImagePreprocessor] = None,
        client=None,
        workflow_config: Optional[Dict] = None,
    ):
        """
        Args:
            backend: 后端选择，目前仅支持 "comfyui"
            preprocessor: 图像预处理器实例
            client: API 客户端实例（优先使用，否则自动创建）
            workflow_config: 工作流配置字典，可包含 host/port/workflow_file
        """
        if backend != "comfyui":
            raise ValueError(f"当前仅支持 backend='comfyui'，收到: {backend}")

        self.backend = backend
        # 初始化基类（复用 ComfyUI 通信层）
        super().__init__(preprocessor, client, workflow_config)

    # ------------------------------------------------------------------
    # 核心接口
    # ------------------------------------------------------------------

    def tryon_single(
        self,
        product_path: str,
        model_path: str,
        output_path: str,
        target_size: Tuple[int, int] = (768, 1024),
    ) -> str:
        """
        单张图片换装。

        Args:
            product_path: 产品图路径 (T恤平铺图)
            model_path: 模特图路径 (全身照)
            output_path: 输出结果路径
            target_size: 换装模型输入尺寸

        Returns:
            输出文件路径
        """
        logger.info(f"开始换装: {product_path} + {model_path} -> {output_path}")

        # 环境检测：IDM-VTON 需要 GPU（≥16GB VRAM），CPU 模式不可用
        self._check_gpu_available()

        # 1. 预处理
        product_img = self.preprocessor.load_and_validate(product_path)
        model_img = self.preprocessor.load_and_validate(model_path)

        product_processed, model_processed = self.preprocessor.prepare_for_tryon(
            product_img, model_img, target_size
        )

        # 2. 执行 ComfyUI 换装
        result_img = self._run_comfyui_workflow(
            product_processed, model_processed, output_path
        )

        # 3. 后处理并保存
        result_img = self._postprocess(result_img)
        self.preprocessor.save(result_img, output_path, quality=95)
        logger.info(f"换装完成: {output_path}")
        return output_path

    # ------------------------------------------------------------------
    # 工作流 payload 构建（换装专用：产品图/模特图二元占位符）
    # ------------------------------------------------------------------

    def build_workflow_payload(
        self,
        workflow: Dict,
        product_base64: str,
        model_base64: str,
    ) -> Dict:
        """
        构建 IDM-VTON 工作流提交 payload。

        替换 workflow 中的占位符为实际图片数据：
        - "PRODUCT_PLACEHOLDER" / "MODEL_PLACEHOLDER"
        - 以 "product_" / "model_" 开头的文件名（旧式兼容）

        复用基类通用命名槽位机制：图片通过 /upload/image 上传后引用文件名。
        """
        # 先把旧式 "product_xxx" / "model_xxx" 占位符统一为 PLACEHOLDER 形式
        # 这样基类的通用槽位机制能统一处理
        normalized = json.loads(json.dumps(workflow))
        for node_data in normalized.values():
            if not isinstance(node_data, dict):
                continue
            if node_data.get("class_type") == "LoadImage":
                inputs = node_data.get("inputs", {})
                image_value = inputs.get("image", "")
                if isinstance(image_value, str):
                    if image_value.startswith("product_"):
                        inputs["image"] = "PRODUCT_PLACEHOLDER"
                    elif image_value.startswith("model_"):
                        inputs["image"] = "MODEL_PLACEHOLDER"

        # 用基类通用机制：图片带 base64: 前缀，引擎会自动上传到 ComfyUI
        slots = {
            "PRODUCT": f"base64:{product_base64}",
            "MODEL": f"base64:{model_base64}",
        }
        return super().build_workflow_payload(
            normalized, slots, filename_prefix="tryon_"
        )

    # ------------------------------------------------------------------
    # 私有方法：ComfyUI 工作流执行（复用基类通信层）
    # ------------------------------------------------------------------

    def _run_comfyui_workflow(
        self,
        product_img: Image.Image,
        model_img: Image.Image,
        output_path: str,
    ) -> Image.Image:
        """
        通过 ComfyUI API 执行 IDM-VTON 工作流。

        复用基类的 submit_and_poll，仅保留换装特有的 payload 构建逻辑。
        """
        logger.info("通过 ComfyUI API 执行换装工作流...")

        # 加载工作流模板
        workflow_file = self.workflow_config.get(
            "workflow_file",
            self.WORKFLOW_TEMPLATES["comfyui_idmvton"]["workflow_file"],
        )
        workflow = self.load_workflow(workflow_file, "comfyui_idmvton")

        # 图片转 base64
        product_b64 = self.preprocessor.to_base64(product_img)
        model_b64 = self.preprocessor.to_base64(model_img)

        # 构建 payload
        payload = self.build_workflow_payload(workflow, product_b64, model_b64)

        # 提交并轮询（复用基类）
        prompt_id = self._submit_workflow(payload)
        return self._poll_comfyui_result(
            prompt_id, timeout=self.workflow_config.get("timeout", 300)
        )

    def _postprocess(self, img: Image.Image) -> Image.Image:
        """换装后处理：确保 RGB 模式。"""
        if img.mode != "RGB":
            img = img.convert("RGB")
        return img

    def _check_gpu_available(self) -> None:
        """
        检测 GPU 是否可用。

        IDM-VTON 官方要求 ≥16GB VRAM 的 NVIDIA GPU，代码使用
        torch.cuda.amp.autocast()（CUDA 专用），纯 CPU 模式会报错或极慢
        （SDXL 级模型，单张数十分钟到数小时）。

        如检测到无 GPU，给出明确提示并引导用户使用已有换装图。
        """
        try:
            import torch
            cuda_ok = torch.cuda.is_available()
        except ImportError:
            cuda_ok = False

        if not cuda_ok:
            logger.warning("=" * 60)
            logger.warning("⚠️  IDM-VTON 换装需要 NVIDIA GPU（≥16GB VRAM）")
            logger.warning("   当前环境无 CUDA GPU，无法运行换装。")
            logger.warning("   解决方案：")
            logger.warning("   1. 在有 GPU 的机器上运行 --mode tryon 生成换装图")
            logger.warning("   2. 或使用已有的换装图直接运行 --mode video/shotwise")
            logger.warning("      例: python main.py --mode shotwise \\")
            logger.warning("            --image output/tryon_result.jpg \\")
            logger.warning("            --template-video job_data/模板视频.mp4")
            logger.warning("=" * 60)
            raise RuntimeError(
                "IDM-VTON 换装需要 NVIDIA GPU（≥16GB VRAM），"
                "当前环境无 CUDA。请使用已有换装图运行 video/shotwise 模式。"
            )


# ----------------------------------------------------------------------
# 工作流 JSON 模板示例
# ----------------------------------------------------------------------

WORKFLOW_TEMPLATE = {
    "_comment": "ComfyUI IDM-VTON 工作流模板（参考示例，需 GPU 环境 + TemryL/ComfyUI-IDM-VTON 节点）"
    " | 注意：实际节点 class_type 是 'IDM-VTON'（带连字符），需配套 PipelineLoader 节点"
    " | 参数名：human_img/garment_img/pose_img/mask_img/strength/num_inference_steps/guidance_scale"
    " | 模型：yisol/IDM-VTON 下载到 ComfyUI/models/IDM-VTON/"
    " | GPU 要求：≥16GB VRAM，CPU 不可用",
    "1": {
        "class_type": "LoadImage",
        "inputs": {
            "image": "PRODUCT_PLACEHOLDER"
        }
    },
    "2": {
        "class_type": "LoadImage",
        "inputs": {
            "image": "MODEL_PLACEHOLDER"
        }
    },
    "3": {
        "class_type": "IDMVTON",
        "inputs": {
            "garment": ["1", 0],
            "model_image": ["2", 0],
            "denoise": 1.0,
            "steps": 30,
            "cfg": 7.5
        }
    },
    "4": {
        "class_type": "KSampler",
        "inputs": {
            "model": ["3", 0],
            "seed": 42,
            "steps": 30,
            "cfg": 7.5,
            "sampler_name": "euler_ancestral",
            "scheduler": "normal",
            "positive": ["3", 1],
            "negative": ["3", 2],
            "latent_image": ["3", 3]
        }
    },
    "5": {
        "class_type": "VAEDecode",
        "inputs": {
            "samples": ["4", 0],
            "vae": ["3", 4]
        }
    },
    "6": {
        "class_type": "SaveImage",
        "inputs": {
            "images": ["5", 0],
            "filename_prefix": "tryon_"
        }
    }
}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    # 保存工作流模板示例
    template_path = Path("config/workflow_idm_vton.json")
    template_path.parent.mkdir(parents=True, exist_ok=True)
    with open(template_path, "w", encoding="utf-8") as f:
        json.dump(WORKFLOW_TEMPLATE, f, indent=2, ensure_ascii=False)

    print(f"工作流模板示例已保存到: {template_path}")
    print("\n注意：该模板仅供参考，实际使用前请在 ComfyUI 中搭建真实可运行的 IDM-VTON 工作流。")
    print("占位符说明:")
    print("  - PRODUCT_PLACEHOLDER: 将被替换为产品图(base64)")
    print("  - MODEL_PLACEHOLDER: 将被替换为模特图(base64)")
