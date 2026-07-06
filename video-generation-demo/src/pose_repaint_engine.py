"""
姿态迁移重绘引擎 (Pose Repaint Engine)
=======================================
功能: 用 ComfyUI ControlNet OpenPose 实现"人物姿态迁移 + 图生图重绘"。

场景: shotwise v2 模式。模板视频各镜头有人物姿态（背身/倒立/弯腰等），
      直接用换装图作 I2V 首帧时 Seedance 不会复刻这些姿态。本引擎先通过
      ControlNet OpenPose 把换装人物重绘成模板镜头的姿态，得到正确的
      首帧，再交给 I2V 让画面动起来。

工作流链路:
  LoadImage(底图=换装图) + LoadImage(姿态参考=模板镜头首帧)
    -> DWPosePreprocessor (从姿态参考图提取骨架)
    -> ControlNetLoader (加载 OpenPose ControlNet)
    -> ControlNetApply (将骨架施加到底图)
    -> CLIPTextEncode (正/负 prompt)
    -> KSampler (denoise~0.6: 保留底图人物身份 + 服从目标姿态)
    -> VAEDecode -> SaveImage

依赖: ComfyUI + comfyui_controlnet_aux + SD1.5 OpenPose ControlNet 模型
"""

import json
import logging
from pathlib import Path
from typing import Optional, Dict, Tuple

from PIL import Image

from comfyui_engine import ComfyUIEngine
from image_preprocessor import ImagePreprocessor

logger = logging.getLogger(__name__)


class PoseRepaintEngine(ComfyUIEngine):
    """
    姿态迁移重绘引擎。

    以换装图为底图、模板镜头首帧为姿态参考，用 ControlNet OpenPose
    重绘出"换装人物 + 模板姿态"的图像。
    """

    WORKFLOW_TEMPLATES = {
        "comfyui_openpose_repaint": {
            "type": "comfyui",
            "description": "ComfyUI ControlNet OpenPose 姿态迁移重绘工作流",
            "workflow_file": "config/workflow_openpose_repaint.json",
            "required_nodes": [
                "LoadImage", "DWPreprocessor", "ControlNetLoader",
                "ControlNetApply", "CLIPTextEncode", "KSampler",
                "VAEDecode", "SaveImage",
            ],
        },
    }

    # 默认重绘参数
    DEFAULT_DENOISE = 0.62       # 重绘强度：保留人物身份+服从姿态的平衡点
    DEFAULT_STEPS = 25
    DEFAULT_CFG = 7.0
    DEFAULT_CONTROL_STRENGTH = 0.9  # ControlNet 约束强度

    # 内嵌工作流模板（ComfyUI API 格式）
    # 节点链：
    #   1: LoadImage(BASE_IMAGE)       底图（换装图）
    #   2: LoadImage(POSE_REF)         姿态参考图（模板镜头首帧）
    #   3: DWPreprocessor              从姿态参考提取骨架
    #   4: VAELoader                   加载 VAE
    #   5: CheckpointLoaderSimple      加载底模（SD1.5）
    #   6: ControlNetLoader            加载 OpenPose ControlNet
    #   7: CLIPTextEncode(PROMPT)      正向提示词
    #   8: CLIPTextEncode(NEGATIVE)    负向提示词
    #   9: ControlNetApply             施加姿态控制
    #  10: VAEEncode                   底图编码到 latent
    #  11: KSampler                    采样重绘
    #  12: VAEDecode                   解码
    #  13: SaveImage
    WORKFLOW_TEMPLATE = {
        "1": {
            "class_type": "LoadImage",
            "inputs": {"image": "BASE_IMAGE_PLACEHOLDER"},
        },
        "2": {
            "class_type": "LoadImage",
            "inputs": {"image": "POSE_REF_PLACEHOLDER"},
        },
        "3": {
            "class_type": "DWPreprocessor",
            "inputs": {
                "image": ["2", 0],
                "detect_hand": "enable",
                "detect_body": "enable",
                "detect_face": "enable",
                "resolution": 768,
            },
        },
        "4": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": "vae-ft-mse-840000-ema-pruned.safetensors"},
        },
        "5": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": "v1-5-pruned-emaonly.safetensors"},
        },
        "6": {
            "class_type": "ControlNetLoader",
            "inputs": {"control_net_name": "control_v11p_sd15_openpose.pth"},
        },
        "7": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": "PROMPT_PLACEHOLDER",
                "clip": ["5", 1],
            },
        },
        "8": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": "NEGATIVE_PROMPT_PLACEHOLDER",
                "clip": ["5", 1],
            },
        },
        "9": {
            "class_type": "ControlNetApply",
            "inputs": {
                "conditioning": ["7", 0],
                "control_net": ["6", 0],
                "image": ["3", 0],
                "strength": DEFAULT_CONTROL_STRENGTH,
            },
        },
        "10": {
            "class_type": "VAEEncode",
            "inputs": {
                "pixels": ["1", 0],
                "vae": ["4", 0],
            },
        },
        "11": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["5", 0],
                "positive": ["9", 0],
                "negative": ["8", 0],
                "latent_image": ["10", 0],
                "seed": 42,
                "steps": DEFAULT_STEPS,
                "cfg": DEFAULT_CFG,
                "sampler_name": "euler_ancestral",
                "scheduler": "normal",
                "denoise": DEFAULT_DENOISE,
            },
        },
        "12": {
            "class_type": "VAEDecode",
            "inputs": {
                "samples": ["11", 0],
                "vae": ["4", 0],
            },
        },
        "13": {
            "class_type": "SaveImage",
            "inputs": {
                "images": ["12", 0],
                "filename_prefix": "repaint_",
            },
        },
    }

    def __init__(
        self,
        preprocessor: Optional[ImagePreprocessor] = None,
        client=None,
        workflow_config: Optional[Dict] = None,
    ):
        super().__init__(preprocessor, client, workflow_config)
        # 确保 workflow_file 配置存在
        self.workflow_config.setdefault(
            "workflow_file",
            self.WORKFLOW_TEMPLATES["comfyui_openpose_repaint"]["workflow_file"],
        )

    # ------------------------------------------------------------------
    # 核心接口
    # ------------------------------------------------------------------

    def repaint_single(
        self,
        base_image_path: str,
        pose_ref_path: str,
        prompt: str,
        output_path: str,
        negative_prompt: str = "",
        denoise: float = DEFAULT_DENOISE,
        target_size: Tuple[int, int] = (720, 1280),
        seed: int = 42,
        steps: int = DEFAULT_STEPS,
        cfg: float = DEFAULT_CFG,
        control_strength: float = DEFAULT_CONTROL_STRENGTH,
    ) -> str:
        """
        单张姿态迁移重绘。

        以 base_image 为底图、pose_ref 为姿态参考，重绘出"底图人物+
        参考姿态"的图像。

        Args:
            base_image_path: 底图路径（换装结果图，提供人物身份/服饰）
            pose_ref_path: 姿态参考图路径（模板镜头首帧，提供目标姿态/构图）
            prompt: 正向提示词（描述目标画面）
            output_path: 输出图像路径
            negative_prompt: 负向提示词
            denoise: 重绘强度 0~1。低=保留底图多/姿态迁移弱；高=姿态迁移
                     强但人物身份可能丢失。默认 0.62
            target_size: 输出尺寸
            seed: 随机种子
            steps: 采样步数
            cfg: CFG scale
            control_strength: ControlNet 约束强度 0~1

        Returns:
            输出文件路径
        """
        logger.info(f"姿态迁移重绘: base={base_image_path}, pose={pose_ref_path}")
        logger.info(f"denoise={denoise}, control_strength={control_strength}")

        # 1. 预处理：两图统一尺寸（ControlNet 要求底图和姿态图尺寸匹配）
        base_img = self.preprocessor.load_and_validate(base_image_path)
        pose_img = self.preprocessor.load_and_validate(pose_ref_path)
        base_img = self.preprocessor.resize_with_pad(base_img, target_size)
        pose_img = self.preprocessor.resize_with_pad(pose_img, target_size)

        base_b64 = self.preprocessor.to_base64(base_img, quality=95)
        pose_b64 = self.preprocessor.to_base64(pose_img, quality=95)

        if not negative_prompt:
            negative_prompt = (
                "lowres, bad anatomy, bad hands, extra fingers, missing fingers, "
                "distorted, deformed, blurry, watermark, text, low quality"
            )

        # 2. 加载工作流
        workflow_file = self.workflow_config["workflow_file"]
        workflow = self._load_workflow_with_fallback(workflow_file)

        # 3. 注入运行时参数到 KSampler / ControlNetApply
        self._apply_runtime_params(workflow, denoise, seed, steps, cfg, control_strength)

        # 4. 构建槽位并提交
        # 图片槽位带 "base64:" 前缀，引擎据此识别为图片并上传到 ComfyUI
        slots = {
            "BASE_IMAGE": f"base64:{base_b64}",
            "POSE_REF": f"base64:{pose_b64}",
            "PROMPT": prompt,
            "NEGATIVE_PROMPT": negative_prompt,
        }

        result_img = self.submit_and_poll(
            workflow, slots,
            filename_prefix="repaint_",
            timeout=self.workflow_config.get("timeout", 300),
        )

        # 5. 后处理并保存
        if result_img.mode != "RGB":
            result_img = result_img.convert("RGB")
        # 确保输出尺寸
        if result_img.size != target_size:
            result_img = self.preprocessor.resize_with_pad(result_img, target_size)
        self.preprocessor.save(result_img, output_path, quality=95)
        logger.info(f"姿态迁移重绘完成: {output_path} ({result_img.size})")
        return output_path

    # ------------------------------------------------------------------
    # 批量重绘（shotwise 模式用）
    # ------------------------------------------------------------------

    def repaint_shots(
        self,
        base_image_path: str,
        pose_ref_paths: list,
        prompts: list,
        output_dir: str,
        negative_prompt: str = "",
        denoise: float = DEFAULT_DENOISE,
        target_size: Tuple[int, int] = (720, 1280),
        seed: int = 42,
    ) -> list:
        """
        批量姿态迁移重绘（每个镜头一张）。

        Args:
            base_image_path: 底图（换装图，所有镜头共用）
            pose_ref_paths: 各镜头的姿态参考图路径列表（模板各镜头首帧）
            prompts: 各镜头的正向提示词列表
            output_dir: 输出目录
            ...: 其他参数同 repaint_single

        Returns:
            各镜头重绘图路径列表
        """
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        results = []

        for i, (pose_ref, prompt) in enumerate(zip(pose_ref_paths, prompts), 1):
            out_path = str(out_dir / f"repaint_{i:02d}.jpg")
            logger.info(f"重绘镜头 {i}/{len(pose_ref_paths)}")
            self.repaint_single(
                base_image_path=base_image_path,
                pose_ref_path=pose_ref,
                prompt=prompt,
                output_path=out_path,
                negative_prompt=negative_prompt,
                denoise=denoise,
                target_size=target_size,
                seed=seed,
            )
            results.append(out_path)

        logger.info(f"批量重绘完成: {len(results)} 张")
        return results

    # ------------------------------------------------------------------
    # 环境检查
    # ------------------------------------------------------------------

    def check_environment(self) -> Dict[str, bool]:
        """
        检查 ComfyUI 环境是否满足姿态迁移重绘要求。

        Returns:
            {"connected": bool, "nodes": {node_type: bool}}
        """
        result = {"connected": False, "nodes": {}}
        result["connected"] = self.check_connectivity()
        if not result["connected"]:
            return result

        # 检查关键节点
        required_nodes = [
            "DWPreprocessor",       # comfyui_controlnet_aux
            "ControlNetLoader",     # ComfyUI 核心
            "ControlNetApply",      # ComfyUI 核心
            "VAEEncode",            # ComfyUI 核心
            "VAEDecode",            # ComfyUI 核心
            "CheckpointLoaderSimple",
            "KSampler",
        ]
        for node in required_nodes:
            result["nodes"][node] = self.check_node_available(node)

        missing = [n for n, ok in result["nodes"].items() if not ok]
        if missing:
            logger.warning(
                f"ComfyUI 缺少节点: {missing}\n"
                f"请安装 comfyui_controlnet_aux: "
                f"cd ComfyUI/custom_nodes && git clone "
                f"https://github.com/Fannovel16/comfyui_controlnet_aux.git"
            )
        else:
            logger.info("ComfyUI 环境检查通过: 所有关键节点可用")

        return result

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _load_workflow_with_fallback(self, workflow_file: str) -> Dict:
        """加载工作流，文件不存在时用内嵌模板。"""
        path = Path(workflow_file)
        if path.exists():
            return self.load_workflow(workflow_file, "comfyui_openpose_repaint")
        # 文件不存在，用内嵌模板并保存
        logger.info(f"工作流文件不存在，使用内嵌模板: {workflow_file}")
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.WORKFLOW_TEMPLATE, f, indent=2, ensure_ascii=False)
        logger.info(f"内嵌工作流模板已保存到: {path}")
        return json.loads(json.dumps(self.WORKFLOW_TEMPLATE))

    def _apply_runtime_params(
        self,
        workflow: Dict,
        denoise: float,
        seed: int,
        steps: int,
        cfg: float,
        control_strength: float,
    ) -> None:
        """注入运行时参数到工作流的 KSampler 和 ControlNetApply 节点。"""
        for node in workflow.values():
            if not isinstance(node, dict):
                continue
            ct = node.get("class_type", "")
            inputs = node.get("inputs", {})
            if ct == "KSampler":
                inputs["denoise"] = denoise
                inputs["seed"] = seed
                inputs["steps"] = steps
                inputs["cfg"] = cfg
            elif ct == "ControlNetApply":
                inputs["strength"] = control_strength


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    # 保存内嵌工作流模板
    template_path = Path("config/workflow_openpose_repaint.json")
    template_path.parent.mkdir(parents=True, exist_ok=True)
    with open(template_path, "w", encoding="utf-8") as f:
        json.dump(PoseRepaintEngine.WORKFLOW_TEMPLATE, f, indent=2, ensure_ascii=False)
    print(f"OpenPose 重绘工作流模板已保存到: {template_path}")
    print("\n占位符说明:")
    print("  BASE_IMAGE_PLACEHOLDER     -> 底图(换装图) base64")
    print("  POSE_REF_PLACEHOLDER       -> 姿态参考图(模板镜头首帧) base64")
    print("  PROMPT_PLACEHOLDER         -> 正向提示词文本")
    print("  NEGATIVE_PROMPT_PLACEHOLDER-> 负向提示词文本")
    print("\n前置条件:")
    print("  1. ComfyUI 安装 comfyui_controlnet_aux (提供 DWPreprocessor)")
    print("  2. models/controlnet/ 放置 control_v11p_sd15_openpose.pth")
    print("  3. models/checkpoints/ 放置 v1-5-pruned-emaonly.safetensors")
    print("  4. models/vae/ 放置 vae-ft-mse-840000-ema-pruned.safetensors")
