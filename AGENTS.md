# job-demo · 仓内约定

面向求职展示的两个 Demo 合集。本文件是本仓的实现约定正本，任何 agent 进仓先读这一份。

## 一、仓库地图

| 子项目 | 作用 | 入口 |
|---|---|---|
| `social-media-agent-demo/` | GlowLink 多 Agent 社媒获客（内容→社媒→销售） | `demo.cmd`（Streamlit，127.0.0.1:8601） |
| `video-generation-demo/` | AI 电商换装 + 图生视频流水线 | `demo.cmd`（`main.py --mode demo`） |
| `docs/` | GitHub Pages 单页（在线演示） | https://star-nebula.github.io/job-demo/ |

## 二、验证入口

**本仓没有仓级统一验证入口**（无 `repo-verify.json`、无仓根 `run-verify.ps1`）。验证按子项目走：

| 子项目 | 离线演示 | 容器 | 测试 |
|---|---|---|---|
| social-media-agent-demo | `demo.cmd` | `docker compose up --build`，健康检查 `/_stcore/health` | `tests/verify_phase*.py`、`tests/eval.py` |
| video-generation-demo | `demo.cmd` | `docker compose up --build`，健康检查看 `output/final_showcase.mp4` | `test/` 下为开发期探针脚本，**不是回归测试** |

不得以「本仓没有统一入口」为由放宽 gate；需要仓级入口时先报总幕僚定方案，不自行新建。

## 三、实现约定

本节由项目 owner 维护。改动若需偏离本节，先在任务单内报总幕僚，不得自行破例；确需演进约定的，同一次改动里同步更新本节。

### 3.1 技术栈与版本

- Python 3.10+，容器统一 `python:3.12-slim`（`BASE_IMAGE` 构建参数可覆盖）。
- social-media-agent-demo：LangChain / LangGraph / langchain-openai、Streamlit；RAG 侧 chromadb + sentence-transformers + rank-bm25；MCP 走 `mcp` + `langchain-mcp-adapters`。
- video-generation-demo：requests / httpx、PyYAML、python-dotenv、Pillow；系统依赖 ffmpeg。
- 依赖分两套，不要混用：`requirements.txt` 是真实模式全量；`requirements-demo.txt` 只含离线 Mock 链路最小集（不装 torch / sentence-transformers / chromadb）。演示与容器一律走 demo 那套。

### 3.2 目录与命名

- 源码只进 `src/`，按职责分模块；social 侧分 `agents/` `rag/` `tools/` 三层。
- 入口只有两个：各子项目根 `demo.cmd`（离线演示）与 `main.py`（video 真实模式）。不新增第三个入口。
- 产物只写 `output/`（video）或 Streamlit 运行时；不往源码目录写生成物。
- 临时文件只走系统临时目录，不写 `X:\tmp`，不在盘根建目录。
- 文档命名沿用现有 `<领域>-<主题>-<kind>-<日期>.md`。

### 3.3 错误处理与日志

- 演示态（`DEMO_MODE=1` / `--mode demo`）必须不联网、不读 Key、不下载模型；缺依赖时报明确错误，不静默降级。
- 外部 API 调用统一走 `src/api_client.py`：重试（指数退避，3 次）+ 限流 + 二进制下载，不散落裸 `requests`。
- 轮询任务要有超时上限，不得无限循环。
- 日志用 `print` 到 stdout 即可（容器场景），不引入日志框架；敏感值（Key、token）一律不打印。

### 3.4 测试写法

- 测试脚本用纯 Python + 显式断言，退出码 0 表示通过；不引入 pytest（social 侧 `tests/` 已按此写）。
- 每个验证脚本要能在无网络、无 Key 的演示态跑通，或者显式声明需要真实 Key 并在缺 Key 时跳过并给出提示。
- 新增验证脚本必须放进对应子项目的 `tests/` / `test/`，不得放仓根。

### 3.5 禁用手法

- 禁用：硬编码 API Key / token 进任何被 git 跟踪的文件（`.env` 已 gitignore，`.env.example` 只放占位符）。
- 禁用：`as any` 之类绕过类型检查的写法（本仓为 Python，对应的是禁用 `# type: ignore` 掩盖真实类型错误）。
- 禁用：跳过测试、注释掉断言、用 `try/except: pass` 吞掉失败来让 gate 变绿。
- 禁用：新增第三方依赖不报批；demo 链路禁止引入重型依赖（torch / chromadb / sentence-transformers）。
- 禁用：在仓根新建脚本、临时证据 md、探针文件。

## 四、已知偏差（待修，不计入放行）

- ~~`video-generation-demo/test/` 三个脚本硬编码 API Key~~ —— 已于 2026-12-02 改为从 `JIMENG_API_KEY` 读取、缺 Key 时跳过。**但旧 Key 仍在 git 历史里（提交 `00256a7` 及之后），且远端是公开仓**：需在火山方舟控制台吊销/轮换对应 Key；是否清理历史（force push 公开仓，不可逆）由用户决定。在吊销完成前，这三个脚本不得用于任何真实调用。
