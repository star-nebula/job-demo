# DevPrep.md — 开发前置准备

> 本文档与 TaskList.md 配合使用。TaskList 回答「怎么建」，DevPrep 回答「边界在哪、建成什么算完、为什么这么选」。
> 开发时左边开 TaskList，右边开 DevPrep。

---

## 一、需求追溯矩阵

把招聘 JD 的每条要求映射到 TaskList 的具体任务。
**原则：有要求没任务的 → 补；有任务没要求的 → 砍或标记为演示辅助。**

### 1.1 职责要求 → 任务映射

| JD 职责 | 关键词 | TaskList 对应 | 状态 |
|---------|--------|--------------|------|
| 从零搭建Agent系统 | 任务规划 | 阶段三 Step 3 Supervisor 路由+追问 | OK |
| | 工具调用 | 阶段四 全部 | OK |
| | 上下文管理 | 阶段三 Step 1 AgentState.messages | OK |
| | **记忆机制** | 阶段三 Step 1 "记忆字段" | **薄，见补丁 P1** |
| 海外社媒获客矩阵Agent | 内容/运营/销售协作 | 阶段三 三个Agent + Graph | OK |
| 搭RAG系统 | 文档解析 | 阶段二 Step 1 | OK |
| | 向量检索 | 阶段二 Step 2 | OK |
| | 重排序 | 阶段二 Step 3 Reranker | OK |
| | 引用溯源 | 阶段二 Step 4 | OK |
| 接外部工具 | 搜索 | 阶段四 工具A (MCP server) | OK |
| | 数据库 | 阶段四 工具B (Dict 模拟) | OK |
| | CRM | 阶段四 工具B (save_to_crm) | OK |
| | 企业知识库 | 阶段四 RAG 工具 | OK |
| 建评测体系 | 有数据 | 阶段五 3/3 通过 | OK |
| | **有归因** | — | **缺，见补丁 P2** |
| | **有回归测试** | — | **缺，见补丁 P2** |

### 1.2 能力要求 → 映射

| JD 能力要求 | 映射方式 | 状态 |
|------------|---------|------|
| Python 后端开发 | demo 代码本身 | OK |
| Agent/LLM 框架经验 | LangChain + LangGraph | OK |
| Claude Code/Codex 日常使用 | 开发过程使用 AI 编程工具，文档记录 | 过程项，见 §7.2 |
| Agent 系统全链路搭建 | 阶段三 + 四 | OK |
| AI Engineering Loop | 开发日志体现拆→执行→看结果→定问题→改→再验证 | 过程项，见 §7.1 |
| Tool Use / Function Calling / MCP | 阶段四 @tool + MCP server | OK |
| RAG 实操经验 | 阶段二 | OK |

### 1.3 加分项 → 映射

| JD 加分项 | 映射方式 | 状态 |
|----------|---------|------|
| 海外社媒获客项目 | demo 本身就是 | OK |
| 多 Agent 协作 | 阶段三 Supervisor 模式 | OK |
| Claude Code/Codex 工作流展示 | 文档 + 开发日志 | 过程项，见 §7.2 |

### 1.4 TaskList 中无 JD 映射的任务（防膨胀检查）

| TaskList 任务 | 定性 | 处理 |
|--------------|------|------|
| 阶段五 Streamlit UI | 演示辅助，JD 未要求 UI | 保留，时间控制 30min，不美化 |
| 阶段六 Mermaid 架构图 | 文档辅助 | 保留，面试展示用 |
| 阶段六 design.md 踩坑节 | 文档辅助 | 保留，面试讲述用 |

**结论：没有纯浪费的任务，但有 3 个「演示辅助」需控制投入，不在上面死磕。**

---

## 二、覆盖缺口与补丁任务

### P1：记忆机制补强（挂在阶段三 Step 1）

**问题**：TaskList 只提"加一个记忆字段"，面试官追问"你的记忆机制怎么设计的"会接不住。

**补丁**：在 AgentState 中显式定义两层记忆：

```
short_term_memory:   当前会话的完整 messages（LangGraph 自动维护）
cross_agent_memory:  跨 Agent 共享的"工作笔记"，每个 Agent 执行后写入摘要
```

**Demo 展示点**：用户先说"我叫张三"，再说"帮我写帖子" → ContentAgent 生成的帖子中引用了"张三"这个名字（证明跨轮记忆生效）。

**验收**：两轮对话中，第二轮输出包含第一轮的信息。

### P2：评测体系补强（挂在阶段五 Step 1）

**问题**：JD 要求"有归因有回归测试"，TaskList 只有 3 个一次性 pass/fail Case。

**补丁**：

1. **归因**：每个 Case 不只判 pass/fail，还要打印失败时的定位信息：
   - `路由错误`：Supervisor 选错 Agent
   - `检索失败`：RAG 没召回相关文档
   - `生成偏差`：Agent 输出不符合预期格式
   - `工具未调用`：应该调工具但没调

2. **回归**：评测脚本支持 `--regression` 参数，改完代码后一键重跑全部 Case，对比上次结果。在 `eval_results/` 下保存历史 JSON，能看到"Case 2 从 fail → pass"。

**验收**：故意把 Supervisor prompt 改坏 → 评测脚本输出"Case 2 失败：路由错误，期望 sales 实际 content"。

---

## 三、范围边界声明

### 3.1 这个 Demo 做什么

- 多 Agent 协作（Supervisor + 3 个专家 Agent）
- RAG 混合检索（BM25 + 向量 + Reranker + 溯源）
- 工具调用（@tool Function Calling + 1 个 MCP server）
- 评测脚本（3 Case + 归因 + 回归）
- Streamlit 极简界面 + 链路追踪
- 技术文档（README + design.md）

### 3.2 这个 Demo 不做什么（防膨胀红线）

| 不做 | 原因 | 面试问起怎么答 |
|-----|------|--------------|
| 不接真实社媒 API（Twitter/Meta） | demo 不需要真实数据，模拟即可 | "生产环境用各平台官方 API，demo 用模拟数据降低复杂度" |
| 不做用户认证 / 多租户 | 非 Agent 能力考点 | "认证是基础设施层，和 Agent 能力正交" |
| 不做生产部署（Docker/CI/CD） | demo 跑本地即可 | "部署方案在 design.md 有规划，demo 优先展示 Agent 能力" |
| 不用真实 CRM 数据库 | 内存 Dict 足够展示工具调用 | "demo 用 Dict 模拟，生产换 PostgreSQL + ORM 即可" |
| 不做前端美化 | Streamlit 能跑就行 | "重点在中间链路，不在 UI" |
| Embedding 不上 GPU | bge-small-zh CPU 够快 | "小模型 CPU 推理 < 100ms" |
| 不做多语言切换 | 中文场景够用 | "Prompt 模板预留了多语言扩展位" |
| 不做长文本 / PDF 解析 | txt 够用 | "生产用 Unstructured 解析 PDF，demo 省去解析报错" |

### 3.3 功能膨胀检查规则

开发过程中想加新功能时，对照以下三条判断：

1. **这个功能对应 JD 哪条要求？** → 查 §1 追溯矩阵，没有对应 → 砍
2. **不加这个功能，demo 演示路径能跑通吗？** → 能跑通 → 砍
3. **加这个功能需要超过 30 分钟吗？** → 超过 → 砍或放到"未来扩展"

---

## 四、技术决策锁定表

> 以下决策在开发前锁定，开发中途不更改。如需更改，在 .memory/context/decisions.md 记录原因。

| 决策项 | 选定方案 | 备选 | 锁定理由 |
|-------|---------|------|---------|
| LLM 提供商 | DeepSeek (deepseek-chat) | OpenAI / 火山引擎 | 用户确认，国内直连，成本低，支持 function calling |
| LLM Base URL | `https://api.deepseek.com/v1` | — | DeepSeek 官方 |
| LLM 初始化方式 | `ChatOpenAI(model="deepseek-chat", base_url=...)` | — | OpenAI 兼容接口，LangChain 原生支持 |
| Embedding 模型 | BAAI/bge-small-zh (本地) | ada-002 | DeepSeek 无 Embedding API，bge-small-zh 中文效果好，CPU 可跑 |
| Embedding 加载 | sentence-transformers | HuggingFace 直接 | LangChain 集成更顺 |
| 向量库 | Chroma（内存模式） | FAISS / Milvus | TaskList 已定，无需 Docker |
| Reranker | BAAI/bge-reranker-base | ms-marco-MiniLM | 中文场景，与 embedding 配套 |
| 混合检索 | BM25 + 向量，权重 4:6 | 纯向量 | "多少钱"命中"$49"靠 BM25 |
| Agent 框架 | LangChain + LangGraph | LlamaIndex / Dify | TaskList 已定，Graph 可视化好 |
| Agent 模式 | Supervisor 路由（非自由对话） | ReAct 自由路由 | 展示"任务规划"能力，路由可控 |
| 工具调用(进程内) | LangChain @tool (Function Calling) | — | LangChain 原生 |
| 工具调用(跨进程) | MCP server (搜索工具) | 全部 @tool | 用户确认，展示 MCP 理解 |
| MCP SDK | mcp (Python) + langchain-mcp-adapters | — | 官方 SDK，与 LangChain 集成 |
| UI | Streamlit | Gradio | TaskList 已定 |
| 评测 | 纯 Python 脚本 + JSON 输出 | pytest | 简单直接，面试演示方便 |
| 数据格式 | .txt (UTF-8) | PDF/DOCX | 省去解析报错 |
| Python 版本 | 3.11+ | — | LangGraph 要求 |

### MCP 实现方案细化

**选定**：将「模拟搜索引擎」工具改写为 MCP server，其余工具保持 @tool。

**理由**：
- 搜索工具是"只读"操作，MCP server 实现简单（不需要复杂状态管理）
- 能展示 MCP server/client 完整链路
- 不影响其他工具的开发进度

**文件规划**：
- `src/tools/mcp_search_server.py` — 用 `mcp` SDK 写 server，暴露 `search_web(query)` 工具
- `src/tools/mcp_client.py` — 用 `langchain-mcp-adapters` 把 MCP server 的工具加载为 LangChain tool
- ContentAgent 绑定工具时，搜索工具来自 MCP，RAG 工具来自 @tool

**面试话术**："`search_web` 走 MCP 协议，`get_knowledge` 和 `save_to_crm` 走 LangChain @tool。区别是：MCP 是跨进程的标准协议，@tool 是进程内函数装饰。生产环境外部工具都应该走 MCP，实现解耦。"

---

## 五、阶段验收标准

> 每个阶段完成后，对照验收标准打勾。全部通过才算阶段结束。

### 阶段一：环境与数据准备

| # | 验收条件 | 验证方式 |
|---|---------|---------|
| 1.1 | 项目骨架目录存在 | `ls src/rag src/agents src/tools data/ ui/` |
| 1.2 | 依赖可导入 | `python -c "import langgraph, chromadb, streamlit, sentence_transformers, mcp"` 无报错 |
| 1.3 | 3 个 txt 含交叉信息 | `grep "49" data/*.txt` 和 `grep "试用期" data/*.txt` 有结果 |
| 1.4 | .env 配置正确 | DeepSeek API 初始化 + 一次调用返回非空响应 |

### 阶段二：RAG 检索系统

| # | 验收条件 | 验证方式 |
|---|---------|---------|
| 2.1 | 文档分割成功 | 打印 chunk 数量 > 5，每个 chunk < 600 字符 |
| 2.2 | 向量化入库成功 | Chroma collection 中文档数 = chunk 数 |
| 2.3 | metadata 含文件名 | 打印任意 chunk 的 metadata，包含 `source` 字段 |
| 2.4 | 混合检索生效 | `get_knowledge("多少钱")` 返回结果中包含含 `$49` 的段落 |
| 2.5 | Reranker 重排生效 | 打印重排前 Top-3 vs 重排后 Top-3，顺序有变化 |
| 2.6 | 引用溯源可用 | `get_knowledge("试用期多久")` 返回 `sources` 含 `faq.txt` |

### 阶段三：多 Agent 协作

| # | 验收条件 | 验证方式 |
|---|---------|---------|
| 3.1 | State 定义完整 | AgentState 含 messages, current_agent, intermediate_steps, cross_agent_memory |
| 3.2 | 三个 Agent Prompt 到位 | 每个 Prompt 包含对应 JD 要求的关键指令 |
| 3.3 | Supervisor 路由正确 | "写帖子"→content, "多少钱我想买"→sales, "回复评论"→social |
| 3.4 | Supervisor 能追问 | "帮帮我" → 返回追问而非直接路由 |
| 3.5 | Graph 循环工作 | Agent 执行后返回 Supervisor，不直接结束 |
| 3.6 | 跨 Agent 记忆生效 | ContentAgent 输出后，SalesAgent 能看到 ContentAgent 的摘要 |
| 3.7 | 链路日志可见 | 控制台打印"当前节点: Supervisor → ContentAgent" |

### 阶段四：工具调用

| # | 验收条件 | 验证方式 |
|---|---------|---------|
| 4.1 | RAG 工具可调用 | ContentAgent 被问产品信息时调用 get_knowledge |
| 4.2 | CRM 工具可调用 | SalesAgent 识别 HOT 线索时调用 save_to_crm |
| 4.3 | MCP 工具可调用 | ContentAgent 被问趋势时调用 search_web (via MCP) |
| 4.4 | 工具调用日志可见 | 控制台打印 "Tool called: xxx" |
| 4.5 | 工具权限隔离 | ContentAgent 不调用 CRM（可选，加分） |
| 4.6 | MCP server 独立运行 | MCP server 可单独启动，`mcp dev` 可调试 |

### 阶段五：评测与界面

| # | 验收条件 | 验证方式 |
|---|---------|---------|
| 5.1 | 3 个 Case 通过 | `python eval.py` 输出 "3/3 通过" |
| 5.2 | 失败可归因 | 故意改坏 Supervisor → 评测输出"路由错误，期望 sales 实际 content" |
| 5.3 | 回归可跑 | `python eval.py --regression` 对比历史 JSON |
| 5.4 | Streamlit 可运行 | `streamlit run ui/app.py` 浏览器能打开 |
| 5.5 | 链路追踪可见 | UI 中展开折叠框，能看到 LangGraph JSON 轨迹 |
| 5.6 | 运行日志可见 | UI 侧边栏显示 Supervisor 调度了哪个 Agent |

### 阶段六：文档

| # | 验收条件 | 验证方式 |
|---|---------|---------|
| 6.1 | README 有架构图 | Mermaid 代码可渲染，包含完整链路 |
| 6.2 | README 有技术选型表 | "为什么选 Chroma"等问答 |
| 6.3 | design.md 有踩坑节 | 至少 2 个"坑 → 解决方案" |
| 6.4 | 文档体现 AI Engineering Loop | design.md 中可见"拆 → 执行 → 定问题 → 改 → 验证"痕迹 |

---

## 六、Demo 演示脚本

> 终点线定义：以下 4 幕全部能跑通，demo 就算完成。所有开发都服务于这条路径。

### 演示前准备

```bash
# 终端1：启动 MCP server
python src/tools/mcp_search_server.py

# 终端2：启动 Streamlit
streamlit run ui/app.py

# 终端3：跑评测（演示用）
python eval.py
```

### 幕一：内容生成 + RAG 溯源（核心展示）

**操作**：在 Streamlit 输入框输入 `帮我写一条推特长文，介绍GlowLink的功能`

**预期展示**：
1. 侧边栏日志：`Supervisor → ContentAgent`
2. ContentAgent 调用 `get_knowledge` 工具
3. 控制台打印：`Tool called: get_knowledge`
4. 输出帖子内容，包含"根据《产品手册》..."的引用
5. 展开链路追踪：完整 JSON 轨迹可见

**面试官关注点**：RAG 能不能查准、Agent 能不能引用来源而不是编造。

### 幕二：销售线索 + CRM + 跨 Agent 记忆

**操作**：接着输入 `我叫张三，你们产品多少钱？我想买`

**预期展示**：
1. 侧边栏日志：`Supervisor → SalesAgent`
2. SalesAgent 调用 `get_knowledge` 查到价格 $49/月
3. 识别为 HOT 线索，调用 `save_to_crm("张三", ..., "HOT")`
4. 控制台打印：`Tool called: save_to_crm`
5. 输出中引用了"张三"这个名字（证明跨轮记忆生效）

**面试官关注点**：工具调用、线索识别、记忆机制。

### 幕三：MCP 工具调用（加分展示）

**操作**：输入 `帮我搜一下2026年SaaS出海的行业趋势`

**预期展示**：
1. 侧边栏日志：`Supervisor → ContentAgent`
2. ContentAgent 调用 `search_web`（via MCP）
3. 控制台打印：`Tool called: search_web (MCP)`
4. 输出包含模拟的行业趋势文本

**面试官关注点**：MCP 理解、工具链路完整性。

### 幕四：评测体系（数据说话）

**操作**：切换到终端，运行 `python eval.py`

**预期展示**：
```
Case 1 (内容生成):   PASS
Case 2 (线索识别):   PASS — 识别为 HOT
Case 3 (RAG溯源):   PASS — sources: [faq.txt]
-----------------------------------------
准确率：3/3 通过

# 回归演示
python eval.py --regression
→ 对比上次结果：Case 2 从 FAIL → PASS
```

**面试官关注点**：不是凭感觉说"效果不错"，有数据有归因。

### 演示话术要点

| 幕 | 强调点 |
|----|-------|
| 幕一 | 混合检索 + 重排序，不是简单调 API |
| 幕二 | 跨 Agent 记忆 + 工具调用，Agent 在动手干活 |
| 幕三 | MCP 是标准协议，外部工具解耦 |
| 幕四 | 有归因有回归，AI Engineering Loop |

---

## 七、开发方式约定

### 7.1 AI Engineering Loop 体现

JD 明确要求"跑过完整的 AI Engineering Loop"。开发过程中需保留以下痕迹（写入 design.md）：

```
每次改 Prompt / 改代码时记录：
1. 拆任务：这次要解决什么问题（如"Supervisor 把'多少钱'路由到了 ContentAgent"）
2. 执行：改了什么（如"Supervisor prompt 增加'价格/购买 → sales'规则"）
3. 看结果：评测脚本的输出变化（如"Case 2 从 FAIL → PASS"）
4. 定问题：还有没有新问题（如"但 Case 1 的引用格式变了"）
5. 再验证：跑回归测试确认
```

**落地方式**：在 `design.md` 的"开发日志"节，至少记录 2-3 轮完整的 Loop。

### 7.2 Claude Code / Codex 工作流

JD 加分项要求"能展示你用 Claude Code / Codex 的真实工作流"。

**落地方式**：
- 开发过程使用 AI 编程工具（Claude Code / Cursor / Codex）
- 在 design.md 或 README 中附"AI 工作流"节，包含：
  - 怎么拆任务（把 TaskList 喂给 AI）
  - 怎么让 AI 写代码（指定文件路径和函数签名）
  - 怎么验证（跑评测脚本 + 人工检查）
- 截图 1-2 张真实工作流

### 7.3 .memory/ 项目记忆

在项目根目录维护 `.memory/` 目录，跨会话保持上下文：

```
.memory/
  AGENTS.md              — 项目身份 / 技术栈 / 关键规则（核心）
  context/
    decisions.md         — 技术决策记录（附日期）
  working/
    todo.md              — 任务进度（对应 TaskList 六个阶段打勾）
```

**收尾规则**：每次开发会话结束时：
1. 更新 `todo.md`（标记完成阶段）
2. 新决策追加到 `decisions.md`（附日期）

### 7.4 代码规范

- Python 3.11+，类型注解必写（TypedDict, `-> dict` 等）
- 函数 docstring 必写（@tool 的 docstring 决定 Agent 是否调用）
- 文件命名：snake_case
- AgentState 字段用 snake_case，工具名用动词开头
- 每个 `src/` 下的 .py 文件顶部写一行模块注释

---

> 本文档版本：v1.0 | 日期：2026-07-01
> 技术决策有变更时，更新 §4 锁定表并在 .memory/context/decisions.md 记录原因。
