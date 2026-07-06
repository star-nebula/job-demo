"""
图像预处理模块 (Image Preprocessor)
===================================
功能: 图片格式验证、缩放、裁剪、抠图、格式转换
依赖: Pillow, OpenCV (可选), numpy
作者: AI自动化开发工程师 Demo
"""

import os
import io
import base64
import logging
from pathlib import Path
from typing import Tuple, Optional, List, Union
from PIL import Image, ImageOps, ExifTags

logger = logging.getLogger(__name__)


class ImagePreprocessor:
    """
    图像预处理器
    
    负责:
    - 图片加载与格式验证
    - EXIF方向自动校正
    - 智能缩放与裁剪
    - 背景处理(可选)
    - 格式转换与输出
    """

    # 支持的输入格式
    SUPPORTED_FORMATS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tiff'}

    def __init__(self, temp_dir: Optional[str] = None):
        self.temp_dir = Path(temp_dir) if temp_dir else Path(".temp")
        self.temp_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ 
    # 公开接口
    # ------------------------------------------------------------------

    def load_and_validate(self, image_path: Union[str, Path]) -> Image.Image:
        """加载图片并执行基本验证"""
        path = Path(image_path)
        if not path.exists():
            raise FileNotFoundError(f"图片不存在: {path}")
        if path.suffix.lower() not in self.SUPPORTED_FORMATS:
            raise ValueError(f"不支持的图片格式: {path.suffix}")
        
        img = Image.open(path)
        img = self._fix_exif_orientation(img)
        logger.info(f"成功加载图片: {path.name}, 尺寸: {img.size}, 模式: {img.mode}")
        return img

    def resize_with_pad(
        self,
        img: Image.Image,
        target_size: Tuple[int, int],
        background_color: str = "#FFFFFF",
        centering: Tuple[float, float] = (0.5, 0.5)
    ) -> Image.Image:
        """
        等比缩放 + 边缘填充
        
        保持原图比例缩放到目标尺寸范围内，不足部分用指定颜色填充。
        
        Args:
            img: PIL Image对象
            target_size: 目标尺寸 (width, height)
            background_color: 填充背景色
            centering: 居中偏移 (水平, 垂直), 0~1
            
        Returns:
            处理后的PIL Image
        """
        tw, th = target_size
        ow, oh = img.size
        
        # 计算等比缩放比例
        ratio = min(tw / ow, th / oh)
        new_size = (int(ow * ratio), int(oh * ratio))
        resized = img.resize(new_size, Image.LANCZOS)
        
        # 创建画布并粘贴
        canvas = Image.new("RGB", target_size, background_color)
        offset_x = int((tw - new_size[0]) * centering[0])
        offset_y = int((th - new_size[1]) * centering[1])
        canvas.paste(resized, (offset_x, offset_y))
        
        logger.debug(f"resize_with_pad: {img.size} -> {target_size}, ratio={ratio:.3f}")
        return canvas

    def center_crop(self, img: Image.Image, target_ratio: float = 1.0) -> Image.Image:
        """中心裁剪为目标宽高比"""
        w, h = img.size
        current_ratio = w / h
        
        if current_ratio > target_ratio:
            # 太宽，裁左右
            new_w = int(h * target_ratio)
            left = (w - new_w) // 2
            return img.crop((left, 0, left + new_w, h))
        else:
            # 太高，裁上下
            new_h = int(w / target_ratio)
            top = (h - new_h) // 2
            return img.crop((0, top, w, top + new_h))

    def resize_exact(
        self,
        img: Image.Image,
        target_size: Tuple[int, int],
        resample: int = Image.LANCZOS
    ) -> Image.Image:
        """强制缩放到精确尺寸"""
        return img.resize(target_size, resample)

    def to_base64(self, img: Image.Image, format: str = "JPEG", quality: int = 95) -> str:
        """将图片转为base64编码字符串"""
        buffer = io.BytesIO()
        img.save(buffer, format=format, quality=quality)
        return base64.b64encode(buffer.getvalue()).decode("utf-8")

    def save(
        self,
        img: Image.Image,
        output_path: Union[str, Path],
        format: Optional[str] = None,
        quality: int = 95
    ) -> str:
        """保存图片到文件"""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        fmt = format or output_path.suffix.upper().replace(".", "")
        if fmt == "JPG":
            fmt = "JPEG"
            
        img.save(str(output_path), format=fmt, quality=quality)
        logger.info(f"图片已保存: {output_path} ({img.size})")
        return str(output_path)

    # ------------------------------------------------------------------ 
    # 预设流程（供外部调用）
    # ------------------------------------------------------------------

    def prepare_for_tryon(
        self,
        product_img: Image.Image,
        model_img: Image.Image,
        target_size: Tuple[int, int] = (768, 1024)
    ) -> Tuple[Image.Image, Image.Image]:
        """
        为换装模型准备输入图片
        
        Args:
            product_img: 产品图(T恤平铺图)
            model_img: 模特全身图
            target_size: 换装模型要求的输入尺寸
            
        Returns:
            (处理后的产品图, 处理后的模特图)
        """
        # 产品图: 正方形裁剪 + 缩放
        product_processed = self.center_crop(product_img, target_ratio=1.0)
        product_processed = self.resize_exact(product_processed, (target_size[1], target_size[1]))
        
        # 模特图: 等比缩放+填充到目标尺寸
        model_processed = self.resize_with_pad(model_img, target_size)
        
        logger.info(f"换装输入准备完成: 产品图={product_processed.size}, 模特图={model_processed.size}")
        return product_processed, model_processed

    def prepare_for_video_input(
        self,
        tryon_result: Image.Image,
        target_size: Tuple[int, int] = (720, 1280)
    ) -> Image.Image:
        """
        将换装结果图调整为视频生成所需尺寸
        """
        result = self.resize_with_pad(tryon_result, target_size)
        logger.info(f"视频输入准备完成: {result.size}")
        return result

    # ------------------------------------------------------------------
    # 按景别裁剪（shotwise 模式专用）
    # ------------------------------------------------------------------

    def crop_by_region(
        self,
        img: Image.Image,
        x_ratio: float,
        y_ratio: float,
        w_ratio: float,
        h_ratio: float,
    ) -> Image.Image:
        """
        按归一化坐标 [0,1] 裁剪任意矩形区域。

        Args:
            img: 源图
            x_ratio, y_ratio: 裁剪区域左上角坐标（占原图宽/高的比例，0~1）
            w_ratio, h_ratio: 裁剪区域宽/高（占原图宽/高的比例，0~1）

        Returns:
            裁剪后的 PIL Image

        Raises:
            ValueError: 比例越界或区域为空
        """
        for name, val in (("x_ratio", x_ratio), ("y_ratio", y_ratio),
                          ("w_ratio", w_ratio), ("h_ratio", h_ratio)):
            if not (0.0 <= val <= 1.0):
                raise ValueError(f"{name} 必须在 [0,1] 范围内，当前: {val}")
        if w_ratio <= 0 or h_ratio <= 0:
            raise ValueError(f"裁剪区域宽高必须 > 0: w_ratio={w_ratio}, h_ratio={h_ratio}")
        if x_ratio + w_ratio > 1.0 + 1e-9 or y_ratio + h_ratio > 1.0 + 1e-9:
            raise ValueError(
                f"裁剪区域越界: x({x_ratio})+w({w_ratio})={x_ratio + w_ratio:.3f}, "
                f"y({y_ratio})+h({h_ratio})={y_ratio + h_ratio:.3f}"
            )

        ow, oh = img.size
        left = int(round(ow * x_ratio))
        top = int(round(oh * y_ratio))
        right = int(round(ow * (x_ratio + w_ratio)))
        bottom = int(round(oh * (y_ratio + h_ratio)))
        # 保证至少 1px
        right = max(right, left + 1)
        bottom = max(bottom, top + 1)

        cropped = img.crop((left, top, right, bottom))
        logger.debug(f"crop_by_region: {img.size} -> {cropped.size} "
                     f"[x={x_ratio},y={y_ratio},w={w_ratio},h={h_ratio}]")
        return cropped

    def crop_for_framing(
        self,
        img: Image.Image,
        framing: str,
        target_size: Tuple[int, int] = (720, 1280),
    ) -> Image.Image:
        """
        按景别从换装全身图裁剪出对应区域，再缩放到目标尺寸。

        用于 shotwise 模式：对同一张换装图，按各镜头的景别裁出
        全身/半身/特写作为该镜头 I2V 的首帧。

        景别映射（默认比例，针对 720x1280 竖向全身模特图）：
          - full_body / overhead / 其他未知: 用整图，不裁剪
          - half_body:  从顶部裁出 55% 高度（头到腰部）
          - closeup:    从顶部裁出 30% 高度（头肩特写）

        Args:
            img: 换装结果图（全身）
            framing: 景别关键词（full_body / half_body / closeup / overhead / ...）
            target_size: 最终输出尺寸

        Returns:
            裁剪并缩放后的 PIL Image（target_size）
        """
        if img.mode != "RGB":
            img = img.convert("RGB")

        framing_norm = (framing or "").strip().lower().replace(" ", "_")
        # 支持中英文景别关键词归一化
        framing_map = {
            "全身": "full_body", "full_body": "full_body", "fullbody": "full_body",
            "半身": "half_body", "half_body": "half_body", "halfbody": "half_body",
            "特写": "closeup", "closeup": "closeup", "close_up": "closeup",
            "俯拍": "overhead", "overhead": "overhead", "俯视": "overhead",
        }
        kind = framing_map.get(framing_norm, "full_body")

        if kind == "half_body":
            # 顶部 55%：覆盖头部到腰部
            cropped = self.crop_by_region(img, 0.0, 0.0, 1.0, 0.55)
        elif kind == "closeup":
            # 顶部 30%：头肩特写
            cropped = self.crop_by_region(img, 0.0, 0.0, 1.0, 0.30)
        else:
            # full_body / overhead / 其他：用整图，俯拍等特殊镜头靠 prompt 补偿
            cropped = img

        # 等比缩放 + 填充到目标尺寸，保证不变形
        result = self.resize_with_pad(cropped, target_size, background_color="#FFFFFF")
        logger.info(f"crop_for_framing: framing={framing}({kind}), "
                    f"{img.size} -> {result.size}")
        return result

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    @staticmethod
    def _fix_exif_orientation(img: Image.Image) -> Image.Image:
        """根据EXIF信息校正图片方向"""
        try:
            exif = img.getexif()
            if exif is not None:
                # Pillow 10+ 兼容性处理
                try:
                    orientation_tag = ExifTags.Base.Orientation
                except AttributeError:
                    orientation_tag = 274  # Orientation 的标准 EXIF tag ID
                orientation = exif.get(orientation_tag, 1)
                if orientation > 1:
                    method = {
                        2: Image.FLIP_LEFT_RIGHT,
                        3: Image.ROTATE_180,
                        4: Image.FLIP_TOP_BOTTOM,
                        5: Image.TRANSPOSE,
                        6: Image.ROTATE_270,
                        7: Image.TRANSVERSE,
                        8: Image.ROTATE_90,
                    }.get(orientation)
                    if method:
                        img = img.transpose(method)
                        logger.debug(f"EXIF方向校正: {orientation}")
        except Exception as e:
            logger.warning(f"EXIF读取失败，跳过方向校正: {e}")
        return img


# ---------------------------------------------------------------------- 
# 批量处理工具函数  
# ----------------------------------------------------------------------

def batch_resize(
    input_dir: str,
    output_dir: str,
    target_size: Tuple[int, int],
    pattern: str = "*.*"
) -> List[str]:
    """批量调整目录下所有图片尺寸"""
    processor = ImagePreprocessor(output_dir)
    results = []
    
    for f in Path(input_dir).glob(pattern):
        if f.suffix.lower() in ImagePreprocessor.SUPPORTED_FORMATS:
            try:
                img = processor.load_and_validate(f)
                resized = processor.resize_with_pad(img, target_size)
                out_path = processor.save(resized, Path(output_dir) / f.name)
                results.append(out_path)
            except Exception as e:
                logger.error(f"处理失败 [{f.name}]: {e}")
                
    logger.info(f"批量处理完成: {len(results)}/{len(list(Path(input_dir).glob(pattern)))} 张")
    return results


if __name__ == "__main__":
    # 快速测试
    logging.basicConfig(level=logging.DEBUG)
    p = ImagePreprocessor()
    
    test_img = Image.new("RGB", (800, 600), "red")
    result = p.resize_with_pad(test_img, (720, 1280))
    print(f"测试结果: {test_img.size} -> {result.size}")
