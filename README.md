> 在线演示：https://star-nebula.github.io/job-demo/

# Job Demo AI Showcase

这是一个基于JD并面向求职与项目展示的 AI Demo 作品集，汇总了两个可演示、可讲解、可扩展的项目，重点展示大模型、Agent、RAG、视频生成等在真实业务场景中的应用能力。

## 仓库包含的两个 Demo

### 1. 社媒智能 Agent Demo

项目目录：[social-media-agent-demo](social-media-agent-demo)

这是一个面向品牌营销场景的多 Agent 系统，演示从内容生成、社媒运营到销售转化的完整链路。

主要能力：
- 多 Agent 协同完成任务
- 接入 RAG 检索产品资料与 FAQ
- 支持工具调用与 MCP 搜索
- 通过对话完成内容生成、评论回复和客户线索处理

### 2. AI 视频生成 Demo

项目目录：[video-generation-demo](video-generation-demo)

这是一个面向电商内容创作的 AI 视频生成项目，演示如何把商品图片、模特图和模板视频结合起来，生成动态展示视频。

主要能力：
- 图像预处理与 AI 换装
- 模板视频理解与 prompt 提取
- 基于视频生成模型生成展示视频
- 统一 API 封装、配置管理与任务流处理

---

## 仓库结构

```text
job-demo/
├── social-media-agent-demo/   # 社媒 Agent 演示项目
├── video-generation-demo/     # AI 视频生成演示项目
├── TODO.txt                   # 任务与开发记录
└── README.md                  # 项目总览说明
```

## 分功能演示视频

在线页面：<https://star-nebula.github.io/job-demo/>（按两个子项目分节，一条视频一个功能）

| 序号 | 功能 | 子项目 | 时长 | 文件 |
|---|---|---|---|---|
| 1 | 内容生产 | 社媒智能 Agent Demo | 28s | `social-media-agent-demo/demo/media/01-content-production.mp4` |
| 2 | 社媒运营 | 社媒智能 Agent Demo | 32s | `social-media-agent-demo/demo/media/02-social-ops.mp4` |
| 3 | 销售转化 | 社媒智能 Agent Demo | 35s | `social-media-agent-demo/demo/media/03-sales-conversion.mp4` |
| 4 | 一键换装 + 成片 | AI 视频生成 Demo | 25s | `video-generation-demo/demo/media/04-offline-pipeline.mp4` |
| 5 | 真实换装 → 图生视频 | AI 视频生成 Demo | 21s | `video-generation-demo/demo/media/05-real-tryon-i2v.mp4` |

社媒三条为 `DEMO_MODE=1` 的确定性 Mock 输出，画面全程标注「演示态 Mock 输出」；
第 5 条需付费云 API，回放已生成的真实产物，画面全程标注「历史真实产物回放，非本次实时生成」。
RAG 混合检索与 MCP 工具调用需真实 Key 与本地模型，未在演示视频中展示。

