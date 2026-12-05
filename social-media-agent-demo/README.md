# GlowLink 多 Agent 社媒获客系统

> 出海 SaaS 品牌「GlowLink」的 AI Agent Demo — 内容生产 → 社媒运营 → 销售转化全链路自动化

---

## 一、架构总览

![系统架构总览](docs/diagrams/architecture-overview.png)

### RAG 混合检索 Pipeline

![RAG Pipeline 混合检索](docs/diagrams/rag-pipeline.png)

**核心设计**：Supervisor 路由模式（非 ReAct 自由路由），一个"领导"带三个"兵"，每个 Agent 执行后必须返回 Supervisor 判断是否结束。工具权限隔离：ContentAgent 不调 CRM，SalesAgent 不调搜索。

---

## 二、技术选型

| 技术决策 | 选定方案 | 为什么选这个 |
|---------|---------|-------------|
| LLM | DeepSeek (deepseek-chat) | 国内直连，成本低，支持 Function Calling，OpenAI 兼容接口 |
| Agent 框架 | LangChain + LangGraph | StateGraph 可视化编排，add_conditional_edges 实现动态路由 |
| Agent 模式 | Supervisor 路由 | 展示"任务规划"能力，路由可控，不会乱窜 |
| Embedding | BAAI/bge-small-zh-v1.5 | 本地离线，中文效果好，CPU 可跑（< 100ms） |
| 向量库 | Chroma（内存模式） | 轻量级，无需 Docker，本地直接跑 |
| Reranker | BAAI/bge-reranker-base | 中文场景配套，CrossEncoder 精排 Top-3 |
| 混合检索 | BM25 + 向量，权重 4:6 | "多少钱"命中"$49"靠 BM25 关键词匹配 |
| 工具调用(进程内) | LangChain @tool | 原生 Function Calling，RAG 和 CRM 工具 |
| 工具调用(跨进程) | MCP (Model Context Protocol) | 搜索工具走 MCP，展示跨进程标准协议理解 |
| UI | Streamlit | 极简，30 分钟搭完，重点是链路可追踪 |
| 评测 | 纯 Python 脚本 + JSON | 3 Case + 归因诊断 + 回归对比，不依赖 pytest |

---

## 三、离线一键演示（无需 Key / 无需下载模型）

演示模式 `DEMO_MODE=1` 用**确定性 Mock LLM**（`src/agents/mock_llm.py`）替换 DeepSeek，
并跳过 RAG/MCP/CRM 的工具加载，因此不联网、不读 Key、不下载 embedding 模型即可跑通
「Supervisor → Content/Social/Sales」整条链路（多轮 + 跨 Agent 记忆保留）。

### 3.0.1 起 UI（一条命令）

```bat
demo.cmd            :: DEMO_MODE=1 起 Streamlit，默认 http://127.0.0.1:8601
```

首次需先建演示 venv：`python -m venv .venv-demo && .venv-demo\Scripts\pip install -r requirements-demo.txt`
（`requirements-demo.txt` 只含 Mock 链路所需的最小依赖，不装 torch/chromadb）。

**注意**：分功能演示视频（`demo/media/01-content-production.mp4` 等三条）为 `DEMO_MODE=1` 的确定性 Mock 输出；RAG 混合检索与 MCP 工具调用需真实 Key 与本地模型，未在演示视频中展示。

### 3.0.2 跑演示脚本（三轮回放）

```bat
set DEMO_MODE=1
.venv-demo\Scripts\python.exe scripts\demo_run.py   :: 依次跑 内容→社媒→销售 三轮，RC=0
```

三张实跑截图（内容生产 / 社媒运营 / 销售转化）：

![内容生产](demo/media/01-content-agent.png)
![社媒运营](demo/media/02-social-agent.png)
![销售转化](demo/media/03-sales-agent.png)

完整录屏（2 分 23 秒）：[`demo/media/glowlink-demo.mp4`](demo/media/glowlink-demo.mp4)，逐字稿 [`demo/media/transcript.md`](demo/media/transcript.md)

### 3.0.3 容器（本地起得来 + 健康检查通过）

```bat
docker compose up --build
curl.exe http://127.0.0.1:8501/_stcore/health     :: 返回 ok
docker compose down
```

> 拉不到 docker.io 时：`docker build --build-arg BASE_IMAGE=docker.1ms.run/library/python:3.12-slim -t glowlink-demo .`

### 3.0.4 公网发布（≤10 行，**未自动执行**）

```text
1. 服务器装 docker + compose 插件
2. 拉本仓，docker compose up -d --build（DEMO_MODE=1 已内置）
3. 前面挂 Caddy 反代 127.0.0.1:8501，自动 HTTPS：
4.   example.com { reverse_proxy 127.0.0.1:8501 }
5. caddy reload；curl https://example.com/_stcore/health 应为 ok
```

---

## 三、快速开始（真实模式：接 DeepSeek）

### 3.1 环境准备

```bash
# 克隆/进入项目
cd social-media-agent-demo

# 创建虚拟环境
python -m venv venv
venv\Scripts\activate   # Windows
# source venv/bin/activate  # macOS/Linux

# 安装依赖
pip install -r requirements.txt

# 配置 API Key（需要 DeepSeek API Key）
cp .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY=sk-xxx
```

### 3.2 首次运行（下载模型）

```bash
# 连接网络下载 Embedding 模型（仅首次）
python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-zh-v1.5')"
```

### 3.3 启动 UI

```bash
# 终端1：启动 Streamlit（自动加载 Graph + RAG + MCP）
streamlit run ui/app.py

# 浏览器访问 http://localhost:8501
```

### 3.4 演示对话

在 UI 中依次发送以下三条消息，展示「内容生产 → 社媒运营 → 销售转化」完整闭环：

1. **内容生产**：`我叫Mike，是做3C出海品牌的，帮我写一条LinkedIn帖子介绍GlowLink，突出它能帮我们这种小团队提效`
2. **社媒运营**：`我的LinkedIn帖子下面收到一条评论："We're a DTC brand selling on Amazon, does GlowLink support automated replies in Spanish? Also curious about pricing." 帮我分析这条评论并生成回复`
3. **销售转化**：`刚才那位问西班牙语和价格的客户给我发了私信："Hi Mike, I'm Carlos from Mexico City. We run a skincare brand with 5 Instagram accounts. The $49/month plan looks good - can we start the free trial? Do we need a credit card?"`

### 3.5 运行评测

```bash
# 单次评测（3 Case）
python tests/eval.py

# 详细输出
python tests/eval.py --verbose

# 回归对比
python tests/eval.py --regression
```

---

## 四、项目结构

```
social-media-agent-demo/
├── src/
│   ├── agents/
│   │   ├── graph.py          # StateGraph 编排 + Supervisor 路由 + 3 Agent 节点
│   │   ├── state.py          # AgentState 定义（双层记忆）
│   │   └── prompts.py        # ContentAgent / SocialAgent / SalesAgent System Prompt
│   ├── rag/
│   │   └── knowledge_base.py # RAG：文档加载 → 分割 → BM25+向量混合检索 → Reranker → 溯源
│   ├── tools/
│   │   ├── rag_tool.py       # get_knowledge @tool 封装
│   │   ├── crm_tool.py       # save_to_crm @tool（模拟 CRM 录入）
│   │   ├── mcp_search_server.py  # MCP server：暴露 search_web 工具
│   │   └── mcp_client.py     # MCP client：加载 search_web 为 LangChain tool
│   └── __init__.py
├── data/
│   ├── product_manual.txt    # 产品手册（功能、定价、套餐）
│   ├── faq.txt               # 常见问题（试用期、绑卡、平台支持）
│   └── social_playbook.txt   # 社媒运营手册（策略、回复模板）
├── tests/
│   ├── verify_phase1_2.py    # 阶段一+二验收
│   ├── verify_phase3.py      # 阶段三验收
│   ├── verify_phase4.py      # 阶段四验收
│   ├── verify_phase5.py      # 阶段五验收
│   ├── eval.py               # 评测脚本（3 Case + 归因 + 回归）
│   └── eval_results/         # 评测结果存档
├── ui/
│   └── app.py                # Streamlit 界面
├── design.md                 # 技术设计文档（踩坑记录 + 开发日志）
├── TESTING.md                # 验收与测试指南
├── requirements.txt          # 依赖清单
├── TaskList.md               # 六阶段任务拆解
└── DevPrep.md                # 开发前置准备（边界声明 + 技术决策 + 验收标准）
```

---

## 五、核心亮点

### 5.1 RAG 混合检索 + 重排序

不是简单的"调 API 查向量库"：
- **BM25 关键词检索**（权重 0.4）：精准命中"$49"、"试用期"等专有名词
- **向量语义检索**（权重 0.6）：理解"怎么收费"和"定价"是同一回事
- **BGE Reranker 重排序**：对 Top-10 候选逐个 CrossEncoder 打分，精排后只取 Top-3
- **引用溯源**：每条回答附带来源文件名，如 `（参考：《faq.txt》）`

### 5.2 双层记忆机制

- **short_term_memory**：LangGraph 自动维护完整 messages 历史，支持跨轮对话
- **cross_agent_memory**：每个 Agent 执行后写入工作摘要，后续 Agent 可读取前序 Agent 做了什么

### 5.3 工具权限隔离

| Tool | ContentAgent | SocialAgent | SalesAgent |
|------|:-----------:|:-----------:|:----------:|
| get_knowledge (RAG) | ✅ | ✅ | ✅ |
| search_web (MCP) | ✅ | ❌ | ❌ |
| save_to_crm (CRM) | ❌ | ❌ | ✅ |

### 5.4 评测体系（有数据 + 有归因 + 有回归）

- 3 个测试 Case 覆盖内容生成、线索识别、RAG 溯源
- 失败归因：路由错误 / 检索失败 / 生成偏差 / 工具未调用
- 回归测试：`--regression` 对比历史结果，追踪改进效果

---

## 六、演示脚本

详细演示脚本见 [DevPrep.md 六](DevPrep.md#六demo-演示脚本)，含四幕演示 + 讲解要点。

---

## 七、开发方式

本项目全程由 AI 编程工具（CodeBuddy）辅助开发，遵循 AI Engineering Loop：

```
拆任务 → 写代码 → 跑验收 → 看结果 → 定问题 → 改 → 再验证
```

完整开发日志见 [design.md](design.md)。
