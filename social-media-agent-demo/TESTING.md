# 验收与测试指南

本项目采用分阶段验收，每阶段完成后运行对应的验证脚本。

---

## 目录结构

```
social-media-agent-demo/
├── tests/                       # 所有验收与评测脚本
│   ├── verify_phase1_2.py      # 阶段一+二：项目骨架 + Graph 编排
│   ├── verify_phase3.py        # 阶段三：知识库与RAG
│   ├── verify_phase4.py        # 阶段四：工具调用与MCP
│   ├── verify_phase5.py        # 阶段五：评测体系与可视化
│   ├── eval.py                 # 评测脚本（3 Case + 归因 + 回归）
│   ├── eval_results/           # 评测结果存档
│   ├── result_phase3.txt       # 阶段三运行结果参考
│   └── __init__.py
└── ui/
    └── app.py                  # Streamlit 可视化界面
```

---

## 阶段一+二：项目骨架 + Graph 编排

验收内容：项目结构、Graph 拓扑、Supervisor 路由、多 Agent 协作。

```bash
# 在项目根目录运行
cd social-media-agent-demo
python tests/verify_phase1_2.py
```

验收标准（DevPrep §1-§2）：
- 项目文件结构完整
- Graph 包含 Supervisor → Router → ContentAgent / SalesAgent
- Supervisor 能正确分析用户意图并路由
- 多轮对话不会死循环

---

## 阶段三：知识库与 RAG

验收内容：文档加载、Chroma 向量库、BM25 混合检索、BGE Embedding。

```bash
python tests/verify_phase3.py
```

验收标准（DevPrep §3）：
- RAG 工具 `get_knowledge` 可调用
- 返回结果包含文档来源信息
- 检索结果与查询语义相关
- 防幻觉：输出信息来自知识库而非编造

---

## 阶段四：工具调用与 MCP

验收内容：@tool 工具绑定、MCP Server/Client、工具调用链。

```bash
python tests/verify_phase4.py
```

验收标准（DevPrep §4）：
- ContentAgent 能调用 `get_knowledge` 工具获取产品信息
- SalesAgent 能调用 `get_knowledge` + `save_to_crm` 录入线索
- MCP 工具 `search_web` 可被 ContentAgent 调用
- 工具调用日志完整可追踪

---

## 阶段五：评测体系与可视化

### 验收脚本

```bash
python tests/verify_phase5.py
```

验收标准（DevPrep §5）：
- 评测脚本 `eval.py` 包含 3 个 Case
- 支持归因诊断（路由错误 / 检索失败 / 生成偏差 / 工具未调用）
- 支持回归测试（`--regression`）
- Streamlit UI 可启动

### 评测脚本

```bash
# 单次评测（3 个 Case）
python tests/eval.py

# 详细输出每个 Case 的中间结果
python tests/eval.py --verbose

# 回归对比（对比 baseline.json）
python tests/eval.py --regression
```

评测 Case 说明：

| Case | 输入 | 验证点 |
|------|------|--------|
| Case1 | "帮我写一条推特长文，介绍GlowLink的功能" | ContentAgent + RAG + 产品信息 |
| Case2 | "我叫张三，你们产品多少钱？我想买" | SalesAgent + RAG + CRM + 客户名 |
| Case3 | "试用期多久？需要绑卡吗？" | RAG溯源 + 试用期信息 |

归因类型：
- **路由错误** — Supervisor 选错 Agent
- **检索失败** — RAG 没召回相关文档
- **生成偏差** — Agent 输出不符合预期格式/内容
- **工具未调用** — 应该调工具但没调

### Streamlit 可视化界面

```bash
streamlit run ui/app.py
```

功能：
- 对话界面（发送消息、查看回复）
- 侧边栏：系统状态 + 实时运行日志
- 可展开的链路追踪 JSON
- 5 个快捷测试按钮

### Streamlit 演示问题（出海社媒获客全链路）

在 UI 中**依次**发送以下三条消息，展示「内容生产 → 社媒运营 → 销售转化」完整闭环：

**第一问 — 内容生产（LinkedIn 帖子撰写）**

```
我叫Mike，是做3C出海品牌的，帮我写一条LinkedIn帖子介绍GlowLink，突出它能帮我们这种小团队提效
```

期望效果：
- Supervisor 路由到 ContentAgent
- ContentAgent 调用 `get_knowledge` 获取产品信息
- 输出 LinkedIn 风格专业长文，呼应"Mike"和"3C出海品牌"
- 侧边栏日志显示完整调用链

**第二问 — 社媒运营（评论分析与回复）**

```
我的LinkedIn帖子下面收到一条评论："We're a DTC brand selling on Amazon, does GlowLink support automated replies in Spanish? Also curious about pricing." 帮我分析这条评论并生成回复
```

期望效果：
- Supervisor 路由到 SocialAgent
- SocialAgent 调用 `get_knowledge` 查产品信息（多语言支持、定价）
- 输出结构化评论分析：意图判断 → 线索等级（WARM/HOT）→ 判断依据 → 建议回复 → 后续动作

**第三问 — 销售转化（CRM 录入与线索跟进）**

```
刚才那位问西班牙语和价格的客户给我发了私信："Hi Mike, I'm Carlos from Mexico City. We run a skincare brand with 5 Instagram accounts. The $49/month plan looks good - can we start the free trial? Do we need a credit card?"
```

期望效果：
- Supervisor 路由到 SalesAgent（识别为 HOT 线索）
- SalesAgent 依次调用 `get_knowledge`（查试用政策）→ `save_to_crm`（录入 Carlos 信息）
- 回复包含客户名"Carlos"、试用无需绑卡、引导下一步
- 回复末尾标注「✅ 已录入CRM系统」
- **跨轮记忆验证**：回复中能关联第二问的上下文（西班牙语回复功能）

**三问串联效果**：

| 问题 | 展示环节 | 关键验证点 |
|------|---------|-----------|
| 第一问 | 内容生产 | RAG 溯源、平台风格适配、客户信息呼应 |
| 第二问 | 社媒运营 | 评论意图分析、线索分级(HOT/WARM/COLD)、多语言能力 |
| 第三问 | 销售转化 | CRM 录入、客户名记忆、跨轮记忆、试用政策引用 |

---

## 运行全部验收

```bash
# 在项目根目录依次运行
cd social-media-agent-demo

python tests/verify_phase1_2.py
python tests/verify_phase3.py
python tests/verify_phase4.py
python tests/verify_phase5.py

# 评测脚本
python tests/eval.py
```
