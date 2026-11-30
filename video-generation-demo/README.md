# AI电商换装视频生成系统

## 项目概述

本项目是一套完整的 **AI虚拟换装 + 模板视频运镜提取+图生视频** 流水线，面向电商内容创作场景。

系统将产品平铺图（如T恤）通过 **ComfyUI + IDM-VTON** 合成到模特身上，再从模板视频中提取动作/运镜描述，最终通过 **火山方舟 Seedance 1.5 Pro** 的**图生视频（I2V）**能力，结合从模板视频中提取的详细运镜/动作描述prompt，生成动态展示视频。

> **核心升级**: 采用 Seedance 1.5 Pro 图生视频方案，通过详细的运镜/动作 prompt 描述实现模板视频的风格复刻，规避 2.0 的真人脸检测限制。

---

## 项目结构

```
video-generation-demo/
├── main.py                    # 一键运行入口
├── requirements.txt           # Python依赖清单
├── .env                       # 环境变量配置（敏感信息，已加入.gitignore）
├── .env.example               # .env 模板
├── .gitignore                 # Git忽略规则
├── config/
│   ├── settings.yaml          # 全局配置（路径、参数、API密钥）
│   └── prompts.yaml           # Prompt模板库
├── src/                       # 源代码（模块化设计）
│   ├── api_client.py          # 统一API封装（重试+限流+二进制下载）
│   ├── config_loader.py       # 配置文件加载器（.env + settings.yaml）
│   ├── image_preprocessor.py  # 图像预处理（PIL）
│   ├── tryon_engine.py        # 换装引擎（ComfyUI + IDM-VTON）
│   ├── video_generator.py     # 视频生成引擎（Seedance 1.5 Pro I2V）
│   └── video_prompt_extractor.py  # 视频理解模块（提取动作/运镜描述）
├── job_data/                  # 输入素材
│   ├── 产品图.jpg
│   ├── AI模特.jpg
│   └── 模板视频.mp4
├── output/                    # 输出目录
│   ├── tryon_result.jpg       # AI换装结果图
│   └── final_showcase.mp4     # 最终展示视频
└── docs/
    ├── architecture.md        # 架构设计文档
    └── deployment.md          # 部署指南
```

---

## 核心能力覆盖

| JD要求 | 本Demo实现 | 对应文件 |
|--------|----------|--------|
| **Python编程 + 自动化脚本** | 完整的Python项目，模块化设计，命令行入口 | `main.py` + `src/*.py` |
| **ComfyUI / SD / ControlNet** | IDM-VTON ComfyUI工作流 + API调用 | `src/tryon_engine.py` |
| **AI视频工具** | 火山方舟 Seedance 1.5 Pro 图生视频(I2V) | `src/video_generator.py` |
| **多模态视频理解** | 豆包 Seed 2.0 Pro 提取动作/运镜描述 | `src/video_prompt_extractor.py` |
| **API调用经验** (REST/HTTP) | 统一API封装层：同步/异步 + 重试 + 限流 | `src/api_client.py` |
| **GPU环境搭建 / 模型部署** | ComfyUI + IDM-VTON 云端/本地部署文档 | `docs/deployment.md` |
| **电商/短视频AI经验** | 完整的电商换装 + 模板视频运镜提取+图生视频流水线 | 全项目 |
| **技术文档撰写** | README + 架构文档 + 部署手册 + 注释 | `docs/` + 代码注释 |

---

## 流水线架构

```
产品图(T恤平铺图) + AI模特图
        │
        ▼
┌────────────────────────────────┐
│  Stage 1: AI虚拟换装          │
│  技术: IDM-VTON (ComfyUI)      │
│  输入: 768x1024 RGB 图像       │
│  输出: tryon_result.jpg        │
└──────────────────────┬─────────┘
                       │
        模板视频.mp4   │
              │        │
              ▼        ▼
┌────────────────────────────────┐
│  Stage 2: 模板视频理解         │
│  技术: doubao-seed-2.0-pro     │
│  输入: 模板视频关键帧(12帧)    │
│  输出: 动作/运镜/场景描述文本  │
└──────────────────────┬─────────┘
                       │
                       ▼
┌────────────────────────────────┐
│  Stage 3: 图生视频 (I2V)       │
│  技术: doubao-seedance-1.5-pro │
│  输入: 换装图(首帧) + 描述文本  │
│  输出: 动态展示视频             │
└──────────────────────┬─────────┘
                       │
                       ▼
┌────────────────────────────────┐
│  FFmpeg 后处理标准化          │
│  规格: 720x1280 / 10s / 25fps  │
│  编码: H.264 + AAC            │
└────────────────────────────────┘
```

---

## 快速开始

### 0) 离线一键演示（无需任何 API Key / 云账号）

`--mode demo` 不调用 OutfitAnyone / 万相 / OSS，用本地图片 + ffmpeg 产出确定性演示视频：

```bat
demo.cmd                                   :: = python main.py --mode demo
```

- Stage 1（Mock 换装）：把 `input/产品图.jpg` 缩略贴到 `input/AI模特.jpg` 右下角 → `output/tryon_result.jpg`
- Stage 2（Mock 视频）：ffmpeg 对换装图缓慢推近 → `output/final_showcase.mp4`（6 秒）

产物截图与演示视频：

![换装成果](demo/media/01-tryon-result.png)
![生成视频画面·前段](demo/media/02-showcase-frame.png)
![生成视频画面·后段](demo/media/03-showcase-frame-late.png)

演示视频（2 分 04 秒）：[`demo/media/vidsgen-demo.mp4`](demo/media/vidsgen-demo.mp4)

### 0.1 容器（本地起得来 + 健康检查通过）

```bat
docker compose up --build          :: 容器内跑 demo 并保活，健康检查看 output/final_showcase.mp4
docker compose ps                  :: 应显示 healthy
docker compose down
```

> 需 ffmpeg：镜像内已通过 apt 安装。国内可加 `--build-arg APT_MIRROR=mirrors.tuna.tsinghua.edu.cn` 加速。

### 0.2 公网发布（≤10 行，**未自动执行**）

```text
本 Demo 为批处理 CLI，无长期在线服务；如需公网展示，托管“演示产物”即可：
1. 服务器装 nginx
2. 上传 demo/media/vidsgen-demo.mp4 与 output/final_showcase.mp4
3. nginx 静态目录指向它们，自动 HTTPS
4. 访问 https://example.com/vidsgen-demo.mp4 直接播放
```

---

## 快速开始（真实模式：接阿里云）


### 1. 环境准备

```powershell
# 克隆项目
git clone <repo-url>
cd video-generation-demo

# 创建虚拟环境
python -m venv venv

# 激活环境（PowerShell）
venv\Scripts\Activate.ps1

# 安装依赖
pip install -r requirements.txt

# 安装FFmpeg (必需，用于视频抽帧和后处理)
# 从 https://ffmpeg.org/download.html 下载 Windows 版本，并添加到 PATH
```

### 2. 配置API密钥

复制模板并编辑 `.env`：

```powershell
Copy-Item .env.example .env
# 用文本编辑器打开 .env 填入真实 key，例如：
notepad .env
```

`.env` 示例：

```ini
# Seedance / 即梦 视频生成
# 端点选择（实测 2026-07）：
#   - Agent Plan 套餐 Key 用 /api/plan/v3（可同时调用视频生成 + 视频理解）
#   - 标准 API Key（非 Agent Plan）用 /api/v3
JIMENG_API_KEY=sk-你的ArkKey
JIMENG_BASE_URL=https://ark.cn-beijing.volces.com/api/plan/v3
SEEDANCE_MODEL=doubao-seedance-1.5-pro

# 视频理解（多模态模型）
VISION_API_KEY=sk-你的ArkKey
VISION_BASE_URL=https://ark.cn-beijing.volces.com/api/plan/v3
VISION_MODEL=doubao-seed-2.0-pro
NUM_FRAMES=12
```

> **注意**：端点取决于 API Key 类型。**Agent Plan 套餐 Key** 在 `/api/plan/v3` 上可同时调用视频生成与视频理解（本项目实测 `doubao-seedance-1.5-pro` 图生视频可用）；**标准 API Key** 则使用 `/api/v3`。两者可共用同一个 API Key。

### 3. 准备ComfyUI工作流

在 ComfyUI 中搭建 IDM-VTON 工作流，保存为 `config/workflow_idm_vton.json`。工作流中需要有两个 `LoadImage` 节点：
- 产品图占位：输入 `"PRODUCT_PLACEHOLDER"`
- 模特图占位：输入 `"MODEL_PLACEHOLDER"`

### 4. 运行Demo

```powershell
# 完整流程 (换装 + 模板视频理解 + Seedance I2V)
python main.py --mode full `
  --product "job_data/产品图.jpg" `
  --model "job_data/AI模特.jpg" `
  --template-video "job_data/模板视频.mp4" `
  --output-dir output

# 仅执行换装
python main.py --mode tryon `
  --product "job_data/产品图.jpg" `
  --model "job_data/AI模特.jpg" `
  --output output/tryon_result.jpg

# 从已有换装图生成视频（模板视频仅用于提取prompt）
python main.py --mode video `
  --image "output/tryon_result.jpg" `
  --template-video "job_data/模板视频.mp4" `
  --output output/final_showcase.mp4

# 仅提取模板视频 prompt（调试）
python main.py --mode extract-prompt `
  --template-video "job_data/模板视频.mp4"
```

---

## 模块说明

### `src/image_preprocessor.py` — 图像预处理

- 格式验证（JPG/PNG/WebP/BMP/TIFF）
- EXIF方向自动校正
- 等比缩放 + 边缘填充
- 中心裁剪
- base64编码（API传输）

### `src/api_client.py` — 统一API封装

- 同步/异步 REST 请求
- 自动重试（指数退避，3次）
- 简单限流控制
- 二进制下载（ComfyUI图片、Seedance视频）
- 工厂函数：`create_seedance_client`、`create_vision_client`、`create_comfyui_client`

### `src/tryon_engine.py` — 换装引擎

- 通过 ComfyUI API 调用 IDM-VTON
- 自动预处理产品图和模特图
- 工作流 JSON 加载与占位符替换
- 轮询任务状态并下载结果

### `src/video_prompt_extractor.py` — 视频理解

- 使用 FFmpeg 从模板视频均匀抽帧（默认12帧）
- 调用多模态 LLM 分析动作、运镜、场景
- 默认模型：`doubao-seed-2.0-pro`

### `src/video_generator.py` — 视频生成引擎（Seedance 1.5 Pro I2V）

- 支持 Seedance 1.5 Pro 图生视频（I2V，首帧模式）
- 换装图作为首帧，配合详细运镜/动作 prompt 生成视频
- 自动轮询任务状态
- FFmpeg 后处理标准化
- 视频元数据分析
- 支持参数：`negative_prompt`, `seed`, `sample_count`

### `src/config_loader.py` — 配置加载器

- 自动加载 `.env`（通过 `python-dotenv`）
- 加载 `config/settings.yaml`
- 将 api_keys 注入环境变量
- 优先级：环境变量 > `.env` > `settings.yaml`

---

## 配置说明

### `.env`（推荐）

```ini
# 视频生成（Seedance 1.5 Pro）
# Agent Plan 套餐 Key 用 /api/plan/v3；标准 API Key 用 /api/v3
JIMENG_API_KEY=sk-xxx
JIMENG_BASE_URL=https://ark.cn-beijing.volces.com/api/plan/v3
SEEDANCE_MODEL=doubao-seedance-1.5-pro
SEEDANCE_RESOLUTION=720p

# 视频理解（多模态模型）
VISION_API_KEY=sk-xxx
VISION_BASE_URL=https://ark.cn-beijing.volces.com/api/plan/v3
VISION_MODEL=doubao-seed-2.0-pro
NUM_FRAMES=12

# ComfyUI
COMFYUI_HOST=127.0.0.1
COMFYUI_PORT=8188

# 输出规格
TARGET_SIZE=720x1280
FPS=25
DURATION=10

# 可选：反向提示词、随机种子、生成数量
NEGATIVE_PROMPT=画面抖动, 突兀变焦, 镜头晃动, 变形, 扭曲
SEED=-1
SAMPLE_COUNT=1
```

### `config/settings.yaml`

支持在 YAML 中直接填写 key 或 `${ENV_VAR}` 形式引用环境变量。

---

## 示例输出

```powershell
PS> python main.py --mode full `
    --product job_data/产品图.jpg `
    --model job_data/AI模特.jpg `
    --template-video job_data/模板视频.mp4

============================================================
AI电商换装视频生成流水线
============================================================
模式: full
视频平台: seedance
换装后端: comfyui
目标尺寸: 720x1280
帧率: 25fps
时长: 10s
============================================================

Stage 1: AI 虚拟换装
  产品图: 产品图.jpg
  模特图: AI模特.jpg
  提交 ComfyUI 任务: prompt_id=abc123
  换装完成: output/tryon_result.jpg

Stage 2: 模板视频理解
  模板视频: 模板视频.mp4
  抽帧: 12 帧
  Prompt: 模特缓慢转身展示服装细节...

Stage 3: 图生视频 (I2V)
  输入: output/tryon_result.jpg (首帧)
  模型: doubao-seedance-1.5-pro
  提交 Seedance 任务: task_id=def456
  视频生成完成: output/final_showcase.mp4

视频规格:
  分辨率: 720x1280
  帧率: 25.0fps
  时长: 10.0s
```

---

## 技术栈

| 技术 | 用途 | 版本 |
|------|------|------|
| Python | 核心语言 | 3.10+ |
| Pillow | 图像处理 | >=9.5 |
| requests / httpx | HTTP 请求 | >=2.31 / >=0.27 |
| PyYAML | YAML 配置解析 | >=6.0 |
| python-dotenv | .env 加载 | >=1.0 |
| ComfyUI | 本地AI工作流 | latest |
| IDM-VTON | 虚拟换装模型 | latest |
| FFmpeg | 视频处理 | 6.0+ |
| 火山方舟 Seedance 1.5 Pro | 云端视频生成（I2V）| v1.5 |
| 豆包 Seed 2.0 Pro | 多模态视频理解 | latest |

---

## 注意事项

1. **API密钥安全**：`.env` 已加入 `.gitignore`，请勿将真实 key 提交到 Git。
2. **端点选择**：端点取决于 API Key 类型。**Agent Plan 套餐 Key** 用 `/api/plan/v3`（可同时调用视频生成与视频理解，本项目实测 `doubao-seedance-1.5-pro` 图生视频可用）；**标准 API Key** 用 `/api/v3`。当前 `.env` 默认 `/api/plan/v3`。
3. **模型权限**：Seedance 1.5 Pro 需要账户余额 > 200 元或购买资源包，需在控制台开通。
4. **ComfyUI工作流**：`config/workflow_idm_vton.json` 需要你自己在 ComfyUI 中搭建并保存。
5. **本地GPU**：你的笔记本（Intel核显）无法本地跑 ComfyUI，需要部署到云端 GPU。
6. **模型选择**：本项目使用 Seedance 1.5 Pro 而非 2.0，因为 2.0 不支持上传含真人人脸的参考图/视频，AI模特图可能被判定为真人脸而被拦截。1.5 Pro 无此限制。

---

**项目状态**: 已完成核心流程（AI换装 + 模板视频理解 + Seedance 1.5 Pro 图生视频）
**最后更新**: 2026-07-06
**版本**: v2.1.0
