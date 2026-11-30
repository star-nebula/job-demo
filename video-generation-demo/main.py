"""
AI电商换装视频生成流水线 — 主入口
==================================
一键运行: AI虚拟换装 → 分镜视频生成 → 标准化输出

技术栈:
  - AI换装: 阿里云 OutfitAnyone (aitryon / aitryon-plus)
  - 视频生成: 万相 wan2.2-animate-mix（视频换人，保留原运镜/动作/背景）
  - 失败回退: wan2.7-videoedit（指令式换人，不限视角）
  - 视频处理: FFmpeg（场景检测/分段/慢放补足/拼接）

PowerShell 示例:
  # 完整链路
  python main.py --mode full `
    --model-image input/AI模特.jpg `
    --garment-image input/产品图.jpg `
    --template-video input/模板视频.mp4 `
    --output-dir output

  # 仅换装
  python main.py --mode tryon `
    --model-image input/AI模特.jpg `
    --garment-image input/产品图.jpg `
    --output output/tryon_result.jpg

  # 分镜视频生成（需先有换装图）
  python main.py --mode shotwise `
    --image output/tryon_result.jpg `
    --template-video input/模板视频.mp4 `
    --output output/final_showcase.mp4

  # 单分镜逐步确认
  python main.py --mode shotwise --shot-index 0 `
    --image output/tryon_result.jpg `
    --template-video input/模板视频.mp4

  # 合并已生成的分镜片段
  python main.py --mode compose --output output/final.mp4

  # 列出分镜结构（调试）
  python main.py --mode list-shots `
    --template-video input/模板视频.mp4

支持模式:
  full:       完整链路 (换装 → 分镜视频生成)
  tryon:      仅 AI 换装
  shotwise:   分镜视频生成（逐段换人 → 拼接）
  compose:    合并已生成的分镜片段
  list-shots: 列出分镜结构
  resume:     续跑已提交的万相任务
"""

import argparse
import logging
import sys
import os
from pathlib import Path
from typing import Optional

# 确保能导入本地 src 目录
PROJECT_ROOT = Path(__file__).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

# 加载 .env
try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT_ROOT / ".env", override=False)
except ImportError:
    pass

from oss_uploader import OSSUploader, create_oss_uploader
from tryon_engine import TryOnEngine
from wan_engine import WanEngine
from shot_composer import ShotComposer

logger = logging.getLogger("main")


# ----------------------------------------------------------------------
# 配置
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


def _env_or(key: str, default: str) -> str:
    return os.environ.get(key, default)


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="AI电商换装视频生成流水线（阿里云 OutfitAnyone + 万相 animate-mix）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
PowerShell 示例:
  # 完整链路
  python main.py --mode full `
    --model-image input/AI模特.jpg --garment-image input/产品图.jpg `
    --template-video input/模板视频.mp4 --output-dir output

  # 仅换装
  python main.py --mode tryon `
    --model-image input/AI模特.jpg --garment-image input/产品图.jpg `
    --output output/tryon_result.jpg
        """,
    )

    parser.add_argument(
        "--mode",
        choices=["full", "tryon", "shotwise", "compose", "list-shots", "resume", "demo"],
        default="full",
        help="运行模式 (默认: full；demo=离线演示，不调云 API)",
    )

    # 输入
    parser.add_argument("--model-image", type=str, default="input/AI模特.jpg", help="模特图路径")
    parser.add_argument("--garment-image", type=str, default="input/产品图.jpg", help="产品图/服装平铺图路径")
    parser.add_argument("--image", type=str, default="output/tryon_result.jpg", help="换装结果图路径 (shotwise 模式用)")
    parser.add_argument("--template-video", type=str, default="input/模板视频.mp4", help="模板视频路径")

    # 输出
    parser.add_argument("--output", type=str, help="输出文件路径")
    parser.add_argument("--output-dir", type=str, default="output", help="输出目录 (默认: output)")

    # 续跑
    parser.add_argument("--task-id", type=str, help="续跑: 直接轮询已提交的万相任务")

    # 换装参数
    parser.add_argument("--tryon-model", type=str, default="aitryon-plus",
                        choices=["aitryon", "aitryon-plus"], help="试衣模型 (默认: aitryon-plus)")
    parser.add_argument("--resolution", type=int, default=-1,
                        help="换装输出分辨率: -1=原图, 1024=576x1024, 1280=720x1280 (默认: -1)")
    parser.add_argument("--no-restore-face", action="store_true", help="不保留原图人脸 (默认保留)")
    parser.add_argument("--garment-type", type=str, default="top", choices=["top", "bottom"],
                        help="服装类型: top=上装, bottom=下装 (默认: top)")

    # 万相视频参数
    parser.add_argument("--mix-mode", type=str, default="wan-std", choices=["wan-std", "wan-pro"],
                        help="animate-mix 模式 (默认: wan-std)")
    parser.add_argument("--watermark", action="store_true", help="添加水印 (默认关闭)")
    parser.add_argument("--clip-duration", type=int, default=0,
                        help="截取模板前 N 秒做运动参考，0=整段 (默认: 0)")

    # 分镜参数
    parser.add_argument("--shot-index", type=int, default=None,
                        help="单分镜模式: 只生成指定索引的分镜 (0开始)")
    parser.add_argument("--scene-threshold", type=float, default=0.3,
                        help="场景检测阈值 0~1，越小越敏感 (默认: 0.3)")
    parser.add_argument("--min-duration", type=float, default=2.0,
                        help="分镜最小时长(秒)，短于此的相邻段合并 (默认: 2)")
    parser.add_argument("--cut-points", type=str, default=None,
                        help="手动指定切镜点(秒)，逗号分隔，覆盖自动检测")
    parser.add_argument("--videoedit-shots", type=str, default=None,
                        help="指定分镜索引直接用 videoedit（逗号分隔），跳过 animate-mix")
    parser.add_argument("--keep-oss", action="store_true", help="保留 OSS 临时文件 (默认清理)")
    parser.add_argument("--poll-timeout", type=int, default=1800, help="万相轮询超时秒数 (默认: 1800)")

    # 日志
    parser.add_argument("--log-level", type=str, default="INFO", help="日志级别 (默认: INFO)")
    parser.add_argument("--log-file", type=str, help="日志文件路径")
    parser.add_argument("--dry-run", action="store_true", help="预览流程，不执行实际生成")

    return parser


# ----------------------------------------------------------------------
# 模式实现
# ----------------------------------------------------------------------

def run_tryon(args, oss: OSSUploader) -> dict:
    """AI换装模式。"""
    api_key = _env_or("DASHSCOPE_API_KEY", "")
    if not api_key:
        raise ValueError("缺少 DASHSCOPE_API_KEY，请在 .env 中配置")

    image = args.output or f"{args.output_dir}/tryon_result.jpg"
    if args.dry_run:
        logger.info("[DRY RUN] 换装: %s + %s -> %s", args.model_image, args.garment_image, image)
        return {"status": "dry_run", "output": image}

    engine = TryOnEngine(api_key=api_key, oss_uploader=oss, poll_timeout=args.poll_timeout)
    result = engine.tryon(
        model_image=args.model_image,
        garment_image=args.garment_image,
        output_path=image,
        model=args.tryon_model,
        resolution=args.resolution,
        restore_face=not args.no_restore_face,
        garment_type=args.garment_type,
        keep_oss=args.keep_oss,
    )
    return {"status": "success", "output": result}


def run_shotwise(args, oss: OSSUploader) -> dict:
    """分镜视频生成模式。"""
    api_key = _env_or("DASHSCOPE_API_KEY", "")
    workspace_id = _env_or("DASHSCOPE_WORKSPACE_ID", "")
    if not api_key or not workspace_id:
        raise ValueError("缺少 DASHSCOPE_API_KEY 或 DASHSCOPE_WORKSPACE_ID，请在 .env 中配置")

    ved_shots = None
    if args.videoedit_shots:
        ved_shots = [int(x.strip()) for x in args.videoedit_shots.split(",") if x.strip()]

    engine = WanEngine(
        api_key=api_key, workspace_id=workspace_id,
        oss_uploader=oss, temp_dir=f"{args.output_dir}/.temp/wan",
        poll_timeout=args.poll_timeout,
    )

    if args.shot_index is not None:
        # 单分镜模式
        if args.dry_run:
            logger.info("[DRY RUN] 单分镜: index=%d", args.shot_index)
            return {"status": "dry_run"}
        result = engine.process_single_shot(
            image_path=args.image,
            template_video=args.template_video,
            shot_index=args.shot_index,
            scene_threshold=args.scene_threshold,
            min_duration=args.min_duration,
            cut_points=args.cut_points,
            clip_duration=args.clip_duration,
            mix_mode=args.mix_mode,
            videoedit_shots=ved_shots,
            watermark=args.watermark,
            keep_oss=args.keep_oss,
        )
        return {"status": "success", "output": result}

    # 完整分镜模式
    output = args.output or f"{args.output_dir}/final_shotwise.mp4"
    if args.dry_run:
        logger.info("[DRY RUN] 分镜生成: %s + %s -> %s", args.image, args.template_video, output)
        return {"status": "dry_run", "output": output}

    result = engine.shotwise(
        image_path=args.image,
        template_video=args.template_video,
        output_path=output,
        scene_threshold=args.scene_threshold,
        min_duration=args.min_duration,
        cut_points=args.cut_points,
        clip_duration=args.clip_duration,
        mix_mode=args.mix_mode,
        videoedit_shots=ved_shots,
        watermark=args.watermark,
        keep_oss=args.keep_oss,
    )
    return {"status": "success", "output": result}


def run_compose(args) -> dict:
    """合并已生成的分镜片段。"""
    temp_dir = Path(args.output_dir) / ".temp" / "wan"
    clips = sorted(temp_dir.glob("result_*.mp4"))
    if not clips:
        raise FileNotFoundError(f"未找到已生成的分镜结果 ({temp_dir}/result_*.mp4)")

    clip_paths = [str(c) for c in clips]
    output = args.output or f"{args.output_dir}/final_composed.mp4"
    if args.dry_run:
        logger.info("[DRY RUN] 合并 %d 个片段 -> %s", len(clip_paths), output)
        return {"status": "dry_run", "output": output}

    composer = ShotComposer()
    result = composer.compose(clip_paths, output)
    return {"status": "success", "output": result}


def run_list_shots(args) -> dict:
    """列出分镜结构。"""
    api_key = _env_or("DASHSCOPE_API_KEY", "")
    workspace_id = _env_or("DASHSCOPE_WORKSPACE_ID", "")
    engine = WanEngine(
        api_key=api_key or "unused",
        workspace_id=workspace_id or "unused",
        oss_uploader=create_oss_uploader(),
        temp_dir=f"{args.output_dir}/.temp/wan",
    )

    segments = engine.list_shots(
        template_video=args.template_video,
        scene_threshold=args.scene_threshold,
        min_duration=args.min_duration,
        cut_points=args.cut_points,
        clip_duration=args.clip_duration,
    )

    print()
    print("=" * 60)
    print(f"模板视频: {args.template_video}")
    print(f"场景检测阈值: {args.scene_threshold}")
    print(f"共 {len(segments)} 个分镜:")
    print("-" * 60)
    for i, (sp, sd) in enumerate(segments):
        result_file = Path(args.output_dir) / ".temp" / "wan" / f"result_{i:02d}.mp4"
        status = "  [已生成]" if result_file.exists() else ""
        print(f"  索引{i}: {sd:.2f}s{status}")
    print("-" * 60)
    print("全部生成后合并: python main.py --mode compose")
    print("=" * 60)
    return {"status": "success", "shots": len(segments)}


def run_resume(args, oss: OSSUploader) -> dict:
    """续跑模式。"""
    if not args.task_id:
        raise ValueError("--mode resume 需要 --task-id 参数")

    api_key = _env_or("DASHSCOPE_API_KEY", "")
    workspace_id = _env_or("DASHSCOPE_WORKSPACE_ID", "")
    engine = WanEngine(
        api_key=api_key, workspace_id=workspace_id,
        oss_uploader=oss, poll_timeout=args.poll_timeout,
    )

    output = args.output or f"{args.output_dir}/resumed_video.mp4"
    result = engine.resume(args.task_id, output)
    return {"status": "success", "output": result}


def run_full(args, oss: OSSUploader) -> dict:
    """完整链路: 换装 → 分镜视频生成。"""
    logger.info("=" * 60)
    logger.info("Stage 1: AI 虚拟换装 (OutfitAnyone)")
    logger.info("=" * 60)
    tryon_result = run_tryon(args, oss)
    tryon_path = tryon_result.get("output", "")
    logger.info("换装完成: %s", tryon_path)

    logger.info("=" * 60)
    logger.info("Stage 2: 分镜视频生成 (万相 animate-mix)")
    logger.info("=" * 60)
    # 将 --image 指向换装结果
    args.image = tryon_path
    video_result = run_shotwise(args, oss)

    return {
        "status": "success",
        "tryon_path": tryon_path,
        "video_path": video_result.get("output", ""),
    }


# ----------------------------------------------------------------------
# 离线演示模式（不调用任何云 API）
# ----------------------------------------------------------------------
def run_demo(args) -> dict:
    """离线演示：用本地素材 + Pillow + ffmpeg 产出确定性演示视频。

    不触发 OutfitAnyone / 万相 / OSS / FFmpeg 之外的任何网络调用，无需任何 Key：
      Stage 1（Mock 换装）：把产品图缩略贴到模特图右下角，输出 tryon_result.jpg
      Stage 2（Mock 视频）：用 ffmpeg 对换装图做缓慢推近，生成 6 秒演示视频
    产出的文件与真实链路同名同目录，便于替换后直接对接。
    """
    import shutil
    import subprocess

    from PIL import Image

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    logger.info("[DEMO] 离线演示模式：不调用 OutfitAnyone / 万相 / OSS")
    logger.info("=" * 60)
    logger.info("Stage 1: Mock 换装（模特图 + 产品图 合成）")
    model_path = Path(args.model_image)
    if not model_path.exists():
        raise FileNotFoundError(f"缺少模特图: {model_path}")
    base = Image.open(model_path).convert("RGB")
    # 统一到 720x1280（竖屏），保持比例填充
    tw, th = 720, 1280
    ratio = max(tw / base.width, th / base.height)
    base = base.resize((int(base.width * ratio), int(base.height * ratio)))
    left = (base.width - tw) // 2
    top = (base.height - th) // 2
    base = base.crop((left, top, left + tw, top + th))

    garment_path = Path(args.garment_image)
    if garment_path.exists():
        g = Image.open(garment_path).convert("RGB")
        g.thumbnail((280, 280))
        # 贴到右下角，白边
        px, py = tw - g.width - 30, th - g.height - 40
        base.paste(g, (px, py))
        logger.info("已叠加产品图缩略: %s", garment_path.name)

    tryon_path = Path(args.output) if args.output else (out_dir / "tryon_result.jpg")
    base.save(tryon_path, quality=90)
    logger.info("换装完成: %s (%dx%d)", tryon_path, tw, th)

    logger.info("=" * 60)
    logger.info("Stage 2: Mock 视频生成（ffmpeg 对换装图缓慢推近，6 秒）")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("未找到 ffmpeg，请先安装并加入 PATH（演示视频合成需要）")
    video_path = Path(args.output) if (args.output and args.output.endswith(".mp4")) else (out_dir / "final_showcase.mp4")
    vf = (
        "scale=720:1280,"
        "zoompan=z='min(zoom+0.0012,1.25)':d=150:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=720x1280:fps=25,"
        "format=yuv420p"
    )
    cmd = [
        ffmpeg, "-y", "-loop", "1", "-i", str(tryon_path),
        "-t", "6", "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
        "-movflags", "+faststart", str(video_path),
    ]
    logger.info("执行: %s", " ".join(cmd))
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    size_kb = video_path.stat().st_size // 1024 if video_path.exists() else 0
    logger.info("视频完成: %s (%d KB)", video_path, size_kb)
    return {
        "status": "success",
        "tryon_path": str(tryon_path),
        "video_path": str(video_path),
    }


# ----------------------------------------------------------------------
# 主入口
# ----------------------------------------------------------------------
def main():
    parser = build_parser()
    args = parser.parse_args()
    setup_logging(args.log_level, args.log_file)

    logger.info("=" * 60)
    logger.info("AI电商换装视频生成流水线")
    logger.info("  换装: 阿里云 OutfitAnyone")
    logger.info("  视频: 万相 animate-mix + videoedit 回退")
    logger.info("  模式: %s", args.mode)
    logger.info("=" * 60)

    try:
        if args.mode == "demo":
            # 离线演示：完全不触碰 OSS / 云 API
            result = run_demo(args)
        else:
            oss = create_oss_uploader()
            if args.mode == "full":
                result = run_full(args, oss)
            elif args.mode == "tryon":
                result = run_tryon(args, oss)
            elif args.mode == "shotwise":
                result = run_shotwise(args, oss)
            elif args.mode == "compose":
                result = run_compose(args)
            elif args.mode == "list-shots":
                result = run_list_shots(args)
            elif args.mode == "resume":
                result = run_resume(args, oss)
            else:
                raise ValueError(f"未知模式: {args.mode}")

        logger.info("=" * 60)
        logger.info("处理完成!")
        for k, v in result.items():
            logger.info("  %s: %s", k, v)
        logger.info("=" * 60)
        return 0

    except Exception as e:
        logger.error("流水线执行失败: %s", e, exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
