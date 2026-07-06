# AI电商换装视频生成系统 — 技术设计方案

## 1. 项目概述

### 1.1 项目背景

针对电商内容创作场景，构建一套 **AI虚拟换装 + 模板视频运镜提取+图生视频** 的完整流水线。

将商品平铺图（T恤）通过 AI 换装技术合成到模特身上，再从参考模板视频中提取动作和运镜描述，最终通过 **火山方舟 Seedance 1.5 Pro 图生视频（I2V）**，结合从模板视频中提取的详细运镜/动作描述prompt，生成动态展示视频。

> **方案选择**：采用 Seedance 1.5 Pro 图生视频方案（而非 2.0 V2V），因为 2.0 不支持上传含真人人脸的参考图/视频，且 V2V 需要 Asset Service。通过详细的运镜/动作 prompt 描述实现模板视频的风格复刻。

### 1.2 核心目标

| 目标 | 描述 | 对应JD要求 |
|------|------|-----------|
| 虚拟换装 | 产品图 -> 模特穿装效果 | ComfyUI / SD / ControlNet |
| 视频理解 | 模板视频 -> 动作/运镜/场景描述 | 多模态大模型 |
| 视频生成 | 换装结果图(首帧) + 运镜/动作描述 -> 动态视频 | Seedance 1.5 Pro I2V |
| 自动化脚本 | 全流程Python自动化 | Python编程 + 自动化脚本 |
| 工程化部署 | 可复用、可扩展、可配置 | API对接 + GPU部署 + 文档 |

### 1.3 输入输出规格

```
输入:
  - 产品图: BOTU黑色T恤平铺图 (产品图.jpg)
  - 模特图: AI生成的男性全身模特照 (AI模特.jpg) — 虚拟人物，非真人
  - 模板视频: 720x1280 / 10s / 25fps (模板视频.mp4) — 用于提取运镜/动作描述prompt

输出:
  - 换装结果图: 模特穿BOTU T恤效果图
  - 展示视频: 720x1280 / 10s / 25fps / H.264，基于模板视频提取的运镜/动作描述生成
```

---

## 2. 技术架构

### 2.1 整体流水线

```
┌─────────────────────────────────────────────────────────────────────┐
│                      数据输入层 (Input)                              │
│  ┌──────────┐    ┌──────────┐    ┌──────────────┐                  │
│  │ 产品T恤图 │    │ AI模特图  │   │ 模板参考视频   │                  │
│  └────┬─────┘    └────┬─────┘    └──────┬───────┘                  │
│       └──────────────┼──────────────────┘                          │
│                      ▼                                              │
├─────────────────────────────────────────────────────────────────────┤
│                 Stage 1: AI虚拟换装 (Virtual Try-On)                │
│  ┌──────────────────────────────────────────────────────────┐      │
│  │  图像预处理 -> ComfyUI API -> IDM-VTON -> 换装结果图      │      │
│  └──────────────────────────┬───────────────────────────────┘      │
│                             ▼                                       │
│                     换装结果图 (tryon_result.jpg)                    │
├─────────────────────────────────────────────────────────────────────┤
│               Stage 2: 模板视频理解 (Video Understanding)            │
│  ┌──────────────────────────────────────────────────────────┐      │
│  │  FFmpeg抽帧(12帧) -> 多模态LLM(doubao-seed-2.0-pro)      │      │
│  │  -> 结构化Prompt (动作/运镜/场景)                        │      │
│  └──────────────────────────┬───────────────────────────────┘      │
│                             ▼                                       │
│              动作/运镜/场景描述文本 (video_prompt)                   │
├─────────────────────────────────────────────────────────────────────┤
│          Stage 3: 图生视频 (Image-to-Video)                          │
│  ┌──────────────────────────────────────────────────────────┐      │
│  │  首帧图 + 运镜/动作 Prompt                                │      │
│  │  -> Seedance 1.5 Pro API (/api/plan/v3)                  │      │
│  │  -> 原始视频 -> FFmpeg后处理                              │      │
│  └──────────────────────────┬───────────────────────────────┘      │
│                             ▼                                       │
│                   最终展示视频 (final_showcase.mp4)                  │
│                   (基于模板视频运镜/动作描述生成)                     │
├─────────────────────────────────────────────────────────────────────┤
│                    Python自动化脚本层                                │
│  图像预处理 │ API封装 │ ComfyUI编排 │ 视频理解 │ 视频生成 │ 配置管理  │
└─────────────────────────────────────────────────────────────────────┘
```

### 2.2 模块依赖关系

```
main.py
  ├── src/config_loader.py       # 加载 .env + settings.yaml
  ├── src/image_preprocessor.py  # 图像预处理
  ├── src/tryon_engine.py        # ComfyUI + IDM-VTON 换装
  ├── src/video_prompt_extractor.py  # 视频理解 -> Prompt
  └── src/video_generator.py     # Seedance 1.5 Pro I2V 视频生成
      └── src/api_client.py      # 统一 HTTP 客户端

config/
  ├── settings.yaml              # 全局配置
  └── prompts.yaml               # Prompt 模板

.env                             # 环境变量（敏感信息）
requirements.txt                 # Python 依赖
```

---

## 3. Stage 1: AI虚拟换装 — 技术方案

### 3.1 方案对比

| 方案 | 技术栈 | 优势 | 劣势 | 推荐度 |
|------|--------|------|------|--------|
| **A: IDM-VTON** | 开源模型 + ComfyUI | 效果最佳、免费、可本地/云端部署 | 需要GPU显存(>6GB) | ★★★★★ |
| **B: OOTDiffusion** | SD + ControlNet | 成熟稳定、社区活跃 | 换装精度一般 | ★★★★ |
| C: CatVTON | 轻量级开源 | 显存需求低(4GB) | 效果略逊于IDM-VTON | ★★★★ |
| D: 商业API (Kolors等) | 云端API | 无需GPU、接入快 | 有成本、数据出境 | ★★★ |

### 3.2 推荐方案: IDM-VTON (ComfyUI工作流)

**为什么选IDM-VTON？**
- 当前开源效果最好的虚拟试衣模型
- 完美适配ComfyUI，可通过API远程调用
- 支持保持人物身份特征的同时精确替换服装
- 适合电商场景，能保留衣服细节（如 BOTU 字样）

**ComfyUI工作流核心节点：**
1. `LoadImage` — 加载产品图和模特图（使用占位符）
2. `IDMVTON` — 执行换装
3. `KSampler` — 采样生成
4. `VAEDecode` — VAE解码
5. `SaveImage` — 保存结果

### 3.3 代码实现

```python
from tryon_engine import TryOnEngine

engine = TryOnEngine(backend="comfyui")
result = engine.tryon_single(
    product_path="产品图.jpg",
    model_path="AI模特.jpg",
    output_path="output/tryon_result.jpg",
)
```

---

## 4. Stage 2: 模板视频理解 — 技术方案

### 4.1 方案对比

| 方案 | 模型 | 优势 | 劣势 |
|------|------|------|------|
| **豆包 Seed 2.0 Pro** | 字节多模态模型 | 强视频理解、长上下文、中文友好 | 需要 Ark API |
| GPT-4o | OpenAI | 多模态能力强 | 可能需要海外网络 |
| 通义千问 Qwen2-VL | 阿里 | 中文优化好 | 需单独接入 |

### 4.2 推荐方案: 豆包 Seed 2.0 Pro

通过 OpenAI 兼容接口调用：
- Endpoint: `POST /chat/completions`
- Base URL: `https://ark.cn-beijing.volces.com/api/plan/v3`（Agent Plan 端点）
- 输入：模板视频均匀抽取的 **12 帧**图片（较8帧更利于捕捉复杂运镜）
- 输出：结构化动作/运镜/场景描述（三段式格式）

**Prompt 优化策略：**
- 要求模型输出 `[动作描述]`、`[运镜描述]`、`[场景光线]` 三段式结构
- 强调"优先保证运镜和动作的准确性"
- 自动拼接三段内容作为最终 video prompt

### 4.3 视频理解流程

```python
from video_prompt_extractor import extract_prompt_from_video

prompt = extract_prompt_from_video(
    video_path="模板视频.mp4",
    model="doubao-seed-2.0-pro",
    num_frames=12,
)
print(prompt["motion_prompt"])  # 拼接后的运动描述
print(prompt["camera_motion"])  # 运镜描述
print(prompt["scene"])          # 场景/光线描述
```

---

## 5. Stage 3: 多模态参考生视频 — 技术方案

### 5.1 方案对比

| 方案 | 分辨率 | 时长 | V2V支持 | 效果 | 推荐度 |
|------|--------|------|---------|------|--------|
| **Seedance 2.0** | 1080p | 4-15s | ✅ 多模态参考 | 极佳，音画同步 | ★★★★（V2V需Asset Service+真人脸限制） |
| Seedance 1.5 Pro | 1080p | 2-12s | ❌ 仅I2V | 优秀 | ★★★★★（推荐，无真人脸限制） |
| Runway Gen-3 | 1080p | 5-10s | ❌ | 优秀 | ★★★★☆ |

### 5.2 推荐方案: 火山方舟 doubao-seedance-1.5-pro

**I2V 核心能力：**
- 支持首帧图片 + 文本提示词生成视频
- 输入组合：`text + image_url(first_frame)`
- 输出：基于运镜/动作描述prompt生成的动态视频

**API 调用：**
- 创建任务：`POST /contents/generations/tasks`
- 查询任务：`GET /contents/generations/tasks/{task_id}`
- 模型 ID：`doubao-seedance-1.5-pro`

> **端点选择**（实测 2026-07）：端点取决于 API Key 类型。Agent Plan 套餐 Key 在 `/api/plan/v3` 上可同时调用视频生成与视频理解，本项目实测 `doubao-seedance-1.5-pro` 图生视频可用；标准 API Key（非 Agent Plan）则用 `/api/v3`。默认使用 `/api/plan/v3`。

**为何选择 1.5 Pro 而非 2.0：**
- Seedance 2.0 不支持上传含真人人脸的参考图/视频，AI模特图可能被拦截
- 2.0 的 V2V 参考视频需要公网URL或 asset://ID（需开通 Asset Service）
- 1.5 Pro 无真人脸检测限制，流程更简单
- 1.5 Pro 支持 I2V（首帧模式），满足电商换装视频需求

### 5.3 视频后处理流程

```python
from video_generator import VideoGenerator

gen = VideoGenerator(provider="seedance")
gen.generate_from_image(
    image_path="tryon_result.jpg",
    prompt="模特缓慢转身展示服装细节",
    output_path="output/video.mp4",
)
```

### 5.4 FFmpeg 后处理

```powershell
ffmpeg -i generated.mp4 `
  -f lavfi -i anullsrc=r=44100:cl=mono `
  -vf "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,fps=25" `
  -c:v libx264 -preset medium -crf 18 `
  -c:a aac -b:a 128k -shortest `
  -movflags +faststart `
  output_final.mp4
```

---

## 6. Python自动化脚本设计

### 6.1 核心模块说明

#### `api_client.py` — API统一封装

```python
# 功能清单:
# - REST API请求封装 (requests/httpx)
# - 同步/异步请求支持
# - 重试机制 (指数退避, 最大重试3次)
# - 限流控制
# - API Key安全管理 (环境变量/.env/settings.yaml)
# - 二进制下载 (ComfyUI图片、Seedance视频)
# - 端点选择: Agent Plan Key 用 /api/plan/v3（视频生成+视频理解）；标准 Key 用 /api/v3
```

#### `tryon_engine.py` — 换装引擎

```python
# 功能清单:
# - ComfyUI API对接 (prompt提交/状态查询/结果下载)
# - 图像预处理与尺寸适配
# - 工作流JSON占位符替换
# - 结果后处理
```

#### `video_prompt_extractor.py` — 视频理解

```python
# 功能清单:
# - FFmpeg均匀抽帧 (默认12帧)
# - 多模态LLM分析动作、运镜、场景
# - 结构化Prompt输出（三段式）
# - 自动拼接 motion_prompt
```

#### `video_generator.py` — 视频生成（Seedance 1.5 Pro I2V）

```python
# 功能清单:
# - Seedance 1.5 Pro API对接 (图生视频 I2V)
# - 换装图作为首帧 (first_frame)
# - 视频参数配置 (duration/resolution/ratio/negativePrompt/seed/sampleCount)
# - FFmpeg后处理封装
# - 视频元数据分析
```

#### `config_loader.py` — 配置加载器

```python
# 功能清单:
# - 加载 .env 环境变量
# - 加载 settings.yaml
# - 解析 ${ENV_VAR} 形式
# - 自动注入 api_keys 到环境变量
```

### 6.2 关键代码模式示例

```python
# 统一API调用 with 重试 + 限流
from api_client import APIClient, retry

@retry(max_attempts=3)
def call_api(client: APIClient, endpoint: str, payload: dict) -> dict:
    return client.post(endpoint, payload)

# ComfyUI workflow submission
from tryon_engine import TryOnEngine
engine = TryOnEngine(backend="comfyui")
result = engine.tryon_single("product.jpg", "model.jpg", "output/tryon.jpg")

# Video understanding
from video_prompt_extractor import extract_prompt_from_video
prompt = extract_prompt_from_video("template.mp4", num_frames=12)

# Video generation
from video_generator import VideoGenerator
gen = VideoGenerator(provider="seedance")
gen.generate_from_image(
    "tryon.jpg",
    prompt["motion_prompt"],
    "output/video.mp4",
)
```

---

## 7. JD能力映射矩阵

| JD要求 | 本Demo覆盖方式 | 证明材料 |
|--------|--------------|---------|
| Python编程 + 自动化脚本 | 完整的Python项目，6个核心模块 | `src/*.py` |
| ComfyUI / SD / ControlNet | IDM-VTON ComfyUI工作流 + API调用 | `src/tryon_engine.py` |
| AI视频工具 | Seedance 1.5 Pro 图生视频(I2V) | `src/video_generator.py` |
| 多模态AI | 豆包Seed 2.0 Pro视频理解 | `src/video_prompt_extractor.py` |
| API调用经验(REST/HTTP) | 统一API封装层 + 重试 + 限流 + 端点管理 | `src/api_client.py` |
| GPU环境搭建/模型部署 | ComfyUI部署文档 | `docs/deployment.md` |
| 电商/短视频AI经验 | 完整的电商换装 + 模板视频运镜提取+图生视频流水线 | 整个项目 |
| 技术文档撰写 | README + 架构文档 + 部署手册 + 注释 | `docs/` + 代码注释 |

---

## 8. 项目交付物清单

```
video-generation-demo/
├── README.md              # 项目说明（核心展示文档）
├── main.py                # 一键运行入口
├── requirements.txt       # Python依赖
├── .env                   # 环境变量（不提交Git）
├── .env.example           # 环境变量模板
├── config/
│   ├── settings.yaml      # 全局配置
│   └── prompts.yaml       # Prompt模板
├── src/                   # 源代码
│   ├── api_client.py
│   ├── config_loader.py
│   ├── image_preprocessor.py
│   ├── tryon_engine.py
│   ├── video_generator.py
│   └── video_prompt_extractor.py
├── job_data/              # 输入素材
├── output/                # 生成的成果
└── docs/
    ├── architecture.md    # 架构设计文档
    └── deployment.md      # 部署指南
```

---

## 9. 版本演进

### v1.0.0 (初始版本)
- ✅ Stage 1: AI虚拟换装 (IDM-VTON)
- ✅ Stage 2: 模板视频理解 (doubao-seed-2.0-pro)
- ✅ Stage 3: 图生视频 (Seedance 1.5 Pro I2V)

### v2.0.0 (V2V升级)
- ✅ 升级到 Seedance 2.0 (`doubao-seedance-2-0-260128`)
- ✅ 新增多模态参考生视频 (V2V)：首帧图 + 参考视频
- ⚠️ 视频生成端点从 `/api/plan/v3` 改为 `/api/v3`（后实测撤销，见 v2.1.1）
- ✅ 视频理解抽帧从 8 帧优化为 12 帧
- ✅ 新增反向提示词、随机种子、生成数量控制
- ✅ 新增 V2V 兼容性检查
- ✅ 删除 Kling 平台支持，简化代码

### v2.1.0 (I2V方案回归)
- ✅ 从 Seedance 2.0 V2V 回归到 Seedance 1.5 Pro I2V（首帧模式）
- ✅ 模板视频仅用于提取运镜/动作描述prompt，不再作为参考视频传入
- ✅ 规避 Seedance 2.0 的真人脸检测限制（AI模特图可能被判定为真人）
- ✅ 避免 Asset Service 开通复杂流程
- ✅ 增强默认 prompt（无模板视频时包含动作+运镜+场景三要素）

### v2.1.1 (端点修正)
- ✅ 视频生成端点改回 `/api/plan/v3`（实测：Agent Plan 套餐 Key 在 `/api/v3` 返回 401，在 `/api/plan/v3` 上 `doubao-seedance-1.5-pro` 图生视频正常）
- ✅ 同步修正 README / settings.yaml / .env.example / api_client.py / deployment.md 中的端点描述
- ✅ 端点选择改为按 API Key 类型区分：Agent Plan Key 用 `/api/plan/v3`，标准 Key 用 `/api/v3`

---

*文档版本: v2.1.0 | 创建日期: 2026-07-06 | 对应JD: AI自动化开发工程师*
