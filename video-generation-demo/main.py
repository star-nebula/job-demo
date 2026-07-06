"""
AI电商换装视频生成流水线 — 主入口
=====================================
一键运行: AI虚拟换装 -> 模板视频理解 -> 图生视频 -> 标准化输出

示例用法:
  # 完整流程
  python main.py --mode full \
    --product "产品图.jpg" \
    --model "AI模特.jpg" \
    --template-video "模板视频.mp4" \
    --output-dir output

支持模式:
  full: 完整流程 (换装 + 模板视频理解 + 图生视频)
  tryon: 仅执行换装
  video: 仅生成视频 (从已有换装图 + prompt/template-video)
  extract-prompt: 仅从模板视频提取 prompt（调试用）
"""

import argparse
import logging
import sys
import os
from pathlib import Path
from typing import Optional

# 确保能正确导入本地 src 目录下的模块
PROJECT_ROOT = Path(__file__).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

# 优先加载 .env 文件中的环境变量
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
except ImportError:
    pass

# 然后从 config/settings.yaml 加载配置（环境变量优先级更高）
from config_loader import load_config_and_apply
load_config_and_apply()

from image_preprocessor import ImagePreprocessor
from tryon_engine import TryOnEngine
from video_generator import VideoGenerator
from video_prompt_extractor import VideoPromptExtractor
from shot_analyzer import ShotAnalyzer, Shot
from shot_composer import ShotComposer
from pose_repaint_engine import PoseRepaintEngine

# ----------------------------------------------------------------------
# 日志配置
# ----------------------------------------------------------------------

def setup_logging(level: str = "INFO", log_file: Optional[str] = None):
    handlers = [logging.StreamHandler(sys.stdout)]
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))

    logging.basicConfig(
        level=getattr(logging, level.upper()),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )

# ----------------------------------------------------------------------
# 命令行解析
# ----------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="AI电商换装视频生成流水线",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 完整流程 (换装 + 模板视频理解 + Seedance 图生视频)
  python main.py --mode full \
    --product 产品图.jpg \
    --model AI模特.jpg \
    --template-video 模板视频.mp4 \
    --output-dir output

  # 仅执行换装
  python main.py --mode tryon \
    --product 产品图.jpg \
    --model AI模特.jpg \
    --output output/tryon_result.jpg

  # 从已有换装图生成视频
  python main.py --mode video \
    --image output/tryon_result.jpg \
    --template-video 模板视频.mp4 \
    --output output/final_video.mp4

  # 仅提取模板视频 prompt（调试）
  python main.py --mode extract-prompt \
    --template-video 模板视频.mp4
        """,
    )

    parser.add_argument(
        "--mode",
        choices=["full", "tryon", "video", "shotwise", "extract-prompt"],
        default="full",
        help="运行模式 (默认: full)。shotwise=按模板切镜1:1复刻",
    )

    # 输入文件
    parser.add_argument("--product", type=str, help="产品图路径 (T恤平铺图)")
    parser.add_argument("--model", type=str, help="模特图路径")
    parser.add_argument("--image", type=str, help="已有换装图路径 (video 模式使用)")
    parser.add_argument(
        "--template-video",
        type=str,
        help="模板视频路径，用于提取动作/运镜描述",
    )

    # 输出
    parser.add_argument("--output", type=str, help="单文件输出路径")
    parser.add_argument("--output-dir", type=str, default="output", help="输出目录 (默认: output)")

    # 视频生成平台
    parser.add_argument(
        "--provider",
        type=str,
        default="seedance",
        choices=["seedance", "jimeng"],
        help="视频生成平台 (默认: seedance)",
    )

    # 换装后端
    parser.add_argument(
        "--backend",
        type=str,
        default="comfyui",
        choices=["comfyui"],
        help="换装后端 (默认: comfyui)",
    )

    # ComfyUI 连接
    parser.add_argument(
        "--comfyui-host",
        type=str,
        default=os.environ.get("COMFYUI_HOST", "127.0.0.1"),
        help="ComfyUI 主机",
    )
    parser.add_argument(
        "--comfyui-port",
        type=int,
        default=int(os.environ.get("COMFYUI_PORT", "8188")),
        help="ComfyUI 端口",
    )
    parser.add_argument(
        "--workflow-file",
        type=str,
        default="config/workflow_idm_vton.json",
        help="ComfyUI 工作流 JSON 文件路径",
    )

    # 视频规格
    parser.add_argument(
        "--target-size",
        type=str,
        default=os.environ.get("TARGET_SIZE", "720x1280"),
        help="输出视频尺寸 (默认: 720x1280)",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=int(os.environ.get("FPS", "25")),
        help="输出帧率 (默认: 25)",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=int(os.environ.get("DURATION", "10")),
        help="视频时长秒 (默认: 10)",
    )

    # Prompt
    parser.add_argument("--prompt", type=str, help="视频运动描述 Prompt（优先级高于模板视频提取）")
    parser.add_argument("--video-prompt", type=str, help="视频 Prompt 别名，同 --prompt")
    parser.add_argument(
        "--negative-prompt",
        type=str,
        default=os.environ.get("NEGATIVE_PROMPT", ""),
        help="Seedance 反向提示词（如：画面抖动、突兀变焦、变形）",
    )

    # Seedance / 即梦参数
    parser.add_argument(
        "--seedance-model",
        type=str,
        default=os.environ.get("SEEDANCE_MODEL", "doubao-seedance-1.5-pro"),
        help="Seedance 模型接入点 ID (默认: 1.5 Pro，规避 2.0 的真人脸检测限制)",
    )
    parser.add_argument(
        "--seedance-resolution",
        type=str,
        default=os.environ.get("SEEDANCE_RESOLUTION", "720p"),
        choices=["480p", "720p", "1080p"],
        help="Seedance 输出分辨率 (默认: 720p)",
    )
    parser.add_argument(
        "--generate-audio",
        action="store_true",
        default=os.environ.get("GENERATE_AUDIO", "").lower() in ("true", "1", "yes"),
        help="Seedance 是否生成音频（默认关闭，后处理会添加空音轨）",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=int(os.environ.get("SEED", "-1")),
        help="随机种子，固定值可提升生成一致性 (默认: -1 随机)",
    )
    parser.add_argument(
        "--sample-count",
        type=int,
        default=int(os.environ.get("SAMPLE_COUNT", "1")),
        choices=[1, 2, 3, 4],
        help="Seedance 同时生成视频数量 1~4，可挑选最佳结果 (默认: 1)",
    )

    # 视觉模型参数
    parser.add_argument(
        "--vision-model",
        type=str,
        default=os.environ.get("VISION_MODEL", "doubao-seed-2.0-pro"),
        help="多模态视频理解模型 (默认: doubao-seed-2.0-pro)",
    )
    parser.add_argument(
        "--num-frames",
        type=int,
        default=int(os.environ.get("NUM_FRAMES", "12")),
        help="视频理解抽帧数量，建议 12~16 帧以更好捕捉复杂运镜 (默认: 12)",
    )

    # shotwise 模式参数
    parser.add_argument(
        "--scene-threshold",
        type=float,
        default=float(os.environ.get("SCENE_THRESHOLD", "0.3")),
        help="shotwise 模式场景切换检测阈值 (0~1，越小越敏感，默认: 0.3)",
    )

    # shotwise v2 姿态迁移重绘参数
    parser.add_argument(
        "--repaint",
        action="store_true",
        default=True,
        help="shotwise v2: 启用 ComfyUI 姿态迁移重绘（默认开启，需 ComfyUI 在线）",
    )
    parser.add_argument(
        "--no-repaint",
        dest="repaint",
        action="store_false",
        help="禁用姿态重绘，回退到 shotwise v1 纯裁剪模式",
    )
    parser.add_argument(
        "--repaint-denoise",
        type=float,
        default=float(os.environ.get("REPAINT_DENOISE", "0.62")),
        help="姿态重绘强度 0~1 (默认: 0.62，低=保留人物身份/姿态迁移弱，高=姿态迁移强)",
    )
    parser.add_argument(
        "--repaint-strength",
        type=float,
        default=float(os.environ.get("REPAINT_STRENGTH", "0.9")),
        help="ControlNet 姿态约束强度 0~1 (默认: 0.9)",
    )

    # 其他
    parser.add_argument("--log-level", type=str, default="INFO", help="日志级别 (默认: INFO)")
    parser.add_argument("--log-file", type=str, help="日志文件路径")
    parser.add_argument("--dry-run", action="store_true", help="预览流程，不执行实际生成")

    return parser

# ----------------------------------------------------------------------
# 核心流程
# ----------------------------------------------------------------------

def run_full_pipeline(args) -> dict:
    """
    完整流程: 换装 -> 模板视频理解 -> 图生视频
    """
    logger = logging.getLogger("main.pipeline")
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. 准备路径
    product_path = Path(args.product) if args.product else None
    model_path = Path(args.model) if args.model else None
    template_video_path = Path(args.template_video) if args.template_video else None

    if not product_path or not model_path:
        raise ValueError("--mode full 需要 --product 和 --model 参数")
    if not template_video_path or not template_video_path.exists():
        raise ValueError("--mode full 需要有效的 --template-video 参数")

    tryon_output = output_dir / (args.output or "tryon_result.jpg")
    video_output = output_dir / (args.output or "final_showcase.mp4")
    if args.output:
        video_output = output_dir / (Path(args.output).stem + ".mp4")

    if args.dry_run:
        logger.info("[DRY RUN] 计划执行:")
        logger.info(f"  1. 换装: {product_path} + {model_path} -> {tryon_output}")
        logger.info(f"  2. 视频理解: {template_video_path} -> prompt")
        logger.info(f"  3. 视频: {tryon_output} -> {video_output}")
        return {
            "status": "dry_run",
            "tryon_path": str(tryon_output),
            "video_path": str(video_output),
        }

    # 2. 初始化引擎
    tryon_engine = TryOnEngine(
        backend=args.backend,
        workflow_config={
            "host": args.comfyui_host,
            "port": args.comfyui_port,
            "workflow_file": args.workflow_file,
        },
    )
    video_engine = VideoGenerator(provider=args.provider)
    prompt_extractor = VideoPromptExtractor(model=args.vision_model, num_frames=args.num_frames)

    # 3. 执行换装
    logger.info("=" * 60)
    logger.info("Stage 1: AI 虚拟换装")
    logger.info("=" * 60)
    tryon_result = tryon_engine.tryon_single(
        product_path=str(product_path),
        model_path=str(model_path),
        output_path=str(tryon_output),
    )
    logger.info(f"换装完成: {tryon_result}")

    # 4. 从模板视频提取 prompt
    logger.info("=" * 60)
    logger.info("Stage 2: 模板视频理解")
    logger.info("=" * 60)
    video_prompt = _resolve_video_prompt(args, prompt_extractor, template_video_path)
    logger.info(f"视频 Prompt: {video_prompt[:200]}...")

    # 5. 生成视频
    logger.info("=" * 60)
    logger.info("Stage 3: 图生视频")
    logger.info("=" * 60)
    tw, th = map(int, args.target_size.split("x"))

    video_kwargs = {
        "target_size": (tw, th),
        "target_fps": args.fps,
        "target_duration": args.duration,
    }
    if args.provider in ("seedance", "jimeng"):
        video_kwargs.update({
            "model": args.seedance_model,
            "resolution": args.seedance_resolution,
            "generate_audio": args.generate_audio,
            "negative_prompt": args.negative_prompt,
            "seed": args.seed,
            "sample_count": args.sample_count,
        })

    # 模板视频仅用于提取 prompt（运镜+动作描述），不作为参考视频传入
    # 采用纯 I2V（first_frame）模式，避免 Asset Service / 真人脸检测等限制
    video_result = video_engine.generate_from_image(
        image_path=tryon_result,
        prompt=video_prompt,
        output_path=str(video_output),
        reference_video_path=None,
        **video_kwargs,
    )
    logger.info(f"视频生成完成: {video_result}")

    # 6. 分析输出
    video_info = VideoGenerator.analyze_video(video_result)

    return {
        "status": "success",
        "tryon_path": tryon_result,
        "video_path": video_result,
        "video_prompt": video_prompt,
        "video_info": video_info,
    }


def run_tryon_only(args) -> dict:
    """仅执行换装"""
    if not args.product or not args.model:
        raise ValueError("--mode tryon 需要 --product 和 --model 参数")

    output_path = args.output or f"{args.output_dir}/tryon_result.jpg"

    engine = TryOnEngine(
        backend=args.backend,
        workflow_config={
            "host": args.comfyui_host,
            "port": args.comfyui_port,
            "workflow_file": args.workflow_file,
        },
    )
    result = engine.tryon_single(
        product_path=args.product,
        model_path=args.model,
        output_path=output_path,
    )
    return {"status": "success", "tryon_path": result}


def run_video_only(args) -> dict:
    """从已有换装图生成视频"""
    image_path = args.image
    if not image_path:
        raise ValueError("--mode video 需要 --image 参数")

    output_path = args.output or f"{args.output_dir}/final_showcase.mp4"

    engine = VideoGenerator(provider=args.provider)
    tw, th = map(int, args.target_size.split("x"))

    template_video_path = Path(args.template_video) if args.template_video else None
    if template_video_path and template_video_path.exists():
        prompt_extractor = VideoPromptExtractor(model=args.vision_model, num_frames=args.num_frames)
        video_prompt = _resolve_video_prompt(args, prompt_extractor, template_video_path)
    else:
        # 无模板视频时的默认 prompt：包含动作、运镜、场景三要素
        # 详细程度对齐 video_prompt_extractor 的输出质量
        video_prompt = (
            args.video_prompt
            or args.prompt
            or (
                "模特保持正面站姿，身体轻微 sway，双手自然垂放身侧，"
                "缓慢转头看向镜头，随后身体匀速向左转身约 45 度展示服装侧面细节，"
                "再缓慢转回正面，全程动作流畅自然，带有轻微的呼吸起伏。"
                "镜头从全身构图缓慢匀速推近至半身特写，随后固定机位停留，"
                "白色工作室背景，柔和均匀的面光，专业的电商时尚摄影风格，4k 超写实质感"
            )
        )

    video_kwargs = {
        "target_size": (tw, th),
        "target_fps": args.fps,
        "target_duration": args.duration,
    }
    if args.provider in ("seedance", "jimeng"):
        video_kwargs.update({
            "model": args.seedance_model,
            "resolution": args.seedance_resolution,
            "generate_audio": args.generate_audio,
            "negative_prompt": args.negative_prompt,
            "seed": args.seed,
            "sample_count": args.sample_count,
        })

    ref_video = str(template_video_path) if template_video_path and template_video_path.exists() else None
    result = engine.generate_from_image(
        image_path=image_path,
        prompt=video_prompt,
        output_path=output_path,
        reference_video_path=ref_video,
        **video_kwargs,
    )

    info = VideoGenerator.analyze_video(result)
    return {
        "status": "success",
        "video_path": result,
        "video_prompt": video_prompt,
        "video_info": info,
    }


def run_shotwise_pipeline(args) -> dict:
    """
    shotwise 模式：按模板视频的切镜结构 1:1 复刻。

    流程:
      Stage A: 分析模板视频 → 切镜点 + 各镜头景别/姿态/运镜
      Stage B: 按景别从换装图裁剪出每个镜头的首帧
      Stage C: 逐镜头 I2V 生成（固定2s + 裁剪到镜头时长）
      Stage D: 按模板时间轴硬切拼接
    """
    logger = logging.getLogger("main.shotwise")
    image_path = args.image
    if not image_path:
        raise ValueError("--mode shotwise 需要 --image 参数")
    if not Path(image_path).exists():
        raise FileNotFoundError(f"换装图不存在: {image_path}")

    template_video_path = Path(args.template_video) if args.template_video else None
    if not template_video_path or not template_video_path.exists():
        raise ValueError("--mode shotwise 需要有效的 --template-video 参数")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = args.output or str(output_dir / "final_shotwise.mp4")

    tw, th = map(int, args.target_size.split("x"))
    target_size = (tw, th)
    target_fps = args.fps

    # shotwise 专用临时目录
    shots_dir = output_dir / ".temp" / "shotwise"
    shots_dir.mkdir(parents=True, exist_ok=True)

    # ========== Stage A: 模板视频镜头分析 ==========
    logger.info("=" * 60)
    logger.info("Stage A: 模板视频镜头分析")
    logger.info("=" * 60)
    analyzer = ShotAnalyzer(model=args.vision_model)
    shots = analyzer.analyze(
        template_video_path,
        threshold=args.scene_threshold,
        temp_dir=shots_dir / "frames",
    )
    expected_total = sum(s.duration for s in shots)
    logger.info(f"模板共 {len(shots)} 个镜头，总时长 {expected_total:.2f}s")
    for s in shots:
        logger.info(f"  镜头{s.index}: {s.duration:.2f}s | 景别={s.framing} | {s.pose}")

    if args.dry_run:
        mode_desc = "姿态重绘" if args.repaint else "纯裁剪(v1)"
        logger.info("[DRY RUN] 计划逐镜头生成:")
        logger.info(f"  首帧构造方式: {mode_desc}")
        for s in shots:
            logger.info(f"  镜头{s.index} ({s.framing}, {s.duration:.2f}s): "
                        f"构造首帧 -> I2V -> 裁剪到{s.duration:.2f}s")
        logger.info(f"  拼接 {len(shots)} 个片段 -> {output_path}")
        return {"status": "dry_run", "shots": len(shots),
                "expected_duration": expected_total, "output_path": output_path}

    # ========== Stage B: 构造各镜头首帧 ==========
    logger.info("=" * 60)
    if args.repaint:
        logger.info("Stage B: ComfyUI 姿态迁移重绘 (shotwise v2)")
    else:
        logger.info("Stage B: 按景别裁剪换装图 (shotwise v1)")
    logger.info("=" * 60)

    shot_frames = []  # 每镜头首帧路径

    if args.repaint:
        # ---- v2: ComfyUI 姿态迁移重绘 ----
        repaint_engine = PoseRepaintEngine(workflow_config={
            "host": args.comfyui_host,
            "port": args.comfyui_port,
            "timeout": 600,
        })

        # 环境检查
        env = repaint_engine.check_environment()
        if not env["connected"]:
            logger.error("ComfyUI 未连接，无法进行姿态重绘。")
            logger.error(f"  请确认 ComfyUI 在 {args.comfyui_host}:{args.comfyui_port} 运行")
            logger.error("  或使用 --no-repaint 回退到 v1 纯裁剪模式")
            raise RuntimeError("ComfyUI 不可用，姿态重绘无法执行")
        missing_nodes = [n for n, ok in env["nodes"].items() if not ok]
        if missing_nodes:
            logger.error(f"ComfyUI 缺少必需节点: {missing_nodes}")
            logger.error("  请安装 comfyui_controlnet_aux 并放置 OpenPose ControlNet 模型")
            logger.error("  或使用 --no-repaint 回退到 v1 纯裁剪模式")
            raise RuntimeError(f"ComfyUI 缺少节点: {missing_nodes}")

        repaint_dir = shots_dir / "repaint"
        repaint_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"换装底图: {image_path}")

        for shot in shots:
            logger.info("-" * 40)
            logger.info(f"重绘镜头 {shot.index}/{len(shots)}: "
                        f"{shot.framing}, {shot.pose}")
            # 构造该镜头的 prompt：强调换装人物 + 目标姿态
            repaint_prompt = (
                f"a person wearing the same outfit as the reference image, "
                f"{shot.pose}, {shot.framing} composition, "
                f"professional e-commerce fashion photography, "
                f"clean white background, studio lighting, 4k"
            )
            frame_path = str(repaint_dir / f"repaint_{shot.index:02d}.jpg")
            repaint_engine.repaint_single(
                base_image_path=image_path,
                pose_ref_path=shot.first_frame_path,
                prompt=repaint_prompt,
                output_path=frame_path,
                denoise=args.repaint_denoise,
                target_size=target_size,
                control_strength=args.repaint_strength,
            )
            shot_frames.append(frame_path)
            logger.info(f"  镜头{shot.index} 重绘完成: {frame_path}")
    else:
        # ---- v1: 纯裁剪换装图 ----
        preprocessor = ImagePreprocessor()
        source_img = preprocessor.load_and_validate(image_path)
        logger.info(f"换装源图: {image_path} ({source_img.size})")
        for shot in shots:
            framed_img = preprocessor.crop_for_framing(source_img, shot.framing, target_size)
            frame_path = shots_dir / f"frame_{shot.index:02d}_{shot.framing}.jpg"
            preprocessor.save(framed_img, frame_path)
            shot_frames.append(str(frame_path))
            logger.info(f"  镜头{shot.index} ({shot.framing}): {frame_path}")

    # ========== Stage C: 逐镜头 I2V 生成 ==========
    logger.info("=" * 60)
    logger.info("Stage C: 逐镜头 I2V 生成")
    logger.info("=" * 60)
    video_engine = VideoGenerator(provider=args.provider)

    shot_kwargs = {
        "model": args.seedance_model,
        "resolution": args.seedance_resolution,
        "generate_audio": args.generate_audio,
        "negative_prompt": args.negative_prompt,
        "seed": args.seed,
        "sample_count": args.sample_count,
    }

    clip_paths = []
    for shot, frame_path in zip(shots, shot_frames):
        logger.info("-" * 40)
        logger.info(f"生成镜头 {shot.index}/{len(shots)}: "
                    f"{shot.framing}, {shot.duration:.2f}s")
        clip_path = str(shots_dir / f"clip_{shot.index:02d}.mp4")
        video_engine.generate_shot(
            image_path=frame_path,
            prompt=shot.prompt,
            output_path=clip_path,
            shot_duration=shot.duration,
            target_size=target_size,
            target_fps=target_fps,
            **shot_kwargs,
        )
        clip_paths.append(clip_path)
        logger.info(f"  镜头{shot.index} 完成: {clip_path}")

    # ========== Stage D: 硬切拼接 ==========
    logger.info("=" * 60)
    logger.info("Stage D: 按模板时间轴硬切拼接")
    logger.info("=" * 60)
    composer = ShotComposer()

    # 拼接前校验各片段规格
    composer.verify_clip_specs(clip_paths, expected_size=target_size,
                               expected_fps=float(target_fps))

    final_path = composer.compose(
        clip_paths=clip_paths,
        output_path=output_path,
        expected_duration=expected_total,
        tolerance=0.3,
    )

    # ========== 输出分析 ==========
    info = VideoGenerator.analyze_video(final_path)
    actual_duration = info.get("format", {}).get("duration", 0)
    logger.info("=" * 60)
    logger.info(f"shotwise 完成: {final_path}")
    logger.info(f"  镜头数: {len(shots)}")
    logger.info(f"  期望时长: {expected_total:.2f}s | 实际时长: {actual_duration:.2f}s")
    logger.info("=" * 60)

    return {
        "status": "success",
        "video_path": final_path,
        "shots": [s.to_dict() for s in shots],
        "shot_count": len(shots),
        "expected_duration": expected_total,
        "actual_duration": actual_duration,
        "video_info": info,
    }


def run_extract_prompt(args) -> dict:
    """仅从模板视频提取 prompt（调试用）"""
    if not args.template_video:
        raise ValueError("--mode extract-prompt 需要 --template-video 参数")

    template_video_path = Path(args.template_video)
    if not template_video_path.exists():
        raise FileNotFoundError(f"模板视频不存在: {template_video_path}")

    prompt_extractor = VideoPromptExtractor(model=args.vision_model, num_frames=args.num_frames)
    prompt_result = prompt_extractor.extract_prompt(template_video_path)

    # 可选保存到文件
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    prompt_file = output_dir / "extracted_prompt.txt"
    with open(prompt_file, "w", encoding="utf-8") as f:
        f.write(prompt_result["raw_prompt"])
    logger = logging.getLogger("main.extract_prompt")
    logger.info(f"Prompt 已保存: {prompt_file}")

    return {
        "status": "success",
        "prompt_file": str(prompt_file),
        "prompt": prompt_result,
    }


# ----------------------------------------------------------------------
# 工具函数
# ----------------------------------------------------------------------

def _resolve_video_prompt(args, prompt_extractor: VideoPromptExtractor, template_video_path: Path) -> str:
    """
    解析视频 Prompt。
    优先级：命令行 --prompt / --video-prompt > 从模板视频提取
    """
    explicit_prompt = args.video_prompt or args.prompt
    if explicit_prompt:
        return explicit_prompt

    prompt_result = prompt_extractor.extract_prompt(template_video_path)
    return prompt_result["motion_prompt"]


# ----------------------------------------------------------------------
# 主入口
# ----------------------------------------------------------------------

def main():
    parser = build_parser()
    args = parser.parse_args()

    setup_logging(args.log_level, args.log_file)
    logger = logging.getLogger("main")

    logger.info("=" * 60)
    logger.info("AI电商换装视频生成流水线")
    logger.info("=" * 60)
    logger.info(f"模式: {args.mode}")
    logger.info(f"视频平台: {args.provider}")
    logger.info(f"换装后端: {args.backend}")
    logger.info(f"目标尺寸: {args.target_size}")
    logger.info(f"帧率: {args.fps}fps")
    logger.info(f"时长: {args.duration}s")
    logger.info("=" * 60)

    try:
        if args.mode == "full":
            result = run_full_pipeline(args)
        elif args.mode == "tryon":
            result = run_tryon_only(args)
        elif args.mode == "video":
            result = run_video_only(args)
        elif args.mode == "shotwise":
            result = run_shotwise_pipeline(args)
        elif args.mode == "extract-prompt":
            result = run_extract_prompt(args)
        else:
            raise ValueError(f"未知模式: {args.mode}")

        logger.info("=" * 60)
        logger.info("处理完成!")
        logger.info("=" * 60)

        for k, v in result.items():
            if k == "video_info":
                continue
            if k == "prompt" and isinstance(v, dict):
                logger.info(f"  {k}:")
                for pk, pv in v.items():
                    logger.info(f"    {pk}: {pv[:200] if isinstance(pv, str) else pv}")
            else:
                logger.info(f"  {k}: {v}")

        if "video_info" in result:
            logger.info(f"  视频规格:")
            info = result["video_info"]
            if "video" in info:
                v = info["video"]
                logger.info(f"    分辨率: {v['width']}x{v['height']}")
                logger.info(f"    帧率: {v['fps']:.1f}fps")
                logger.info(f"    时长: {v['duration']:.1f}s")
            if "format" in info:
                f = info["format"]
                size_mb = f['size'] / 1024 / 1024
                logger.info(f"    文件大小: {size_mb:.1f}MB")
                logger.info(f"    码率: {f['bitrate']/1000:.0f}kbps")

        return 0

    except Exception as e:
        logger.error(f"流水线执行失败: {e}", exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
