# Task List

### 阶段一：环境与数据准备（目标：1小时）

**核心任务：把“地基”打牢，确保后续只关注业务逻辑。**

1. **项目骨架搭建（15min）**
   * **操作**：按我之前给的目录树创建文件夹（`src/rag`, `src/agents`, `src/tools`, `data/`, `ui/`）。
   * **技术点**：在根目录新建 `requirements.txt`，锁定关键版本（LangGraph>=0.2, Chromadb, Streamlit, sentence-transformers, mcp, langchain-mcp-adapters）。
   * **产出**：一个空的 Python 项目工程结构。

2. **模拟数据编写（25min）**
   * **操作**：在 `data/` 下新建 3 个 `.txt` 文件。不要复制真实公司资料，**捏造一个“虚拟出海SaaS公司”**（比如叫“GlowLink”）。
   * **关键逻辑**：**刻意制造信息交叉**。比如在产品手册里写“定价\$49/月”，在FAQ里写“支持14天免费试用，无需绑卡”。这能测试后续RAG的溯源能力。
   * **技术点**：纯文本即可，不用PDF（省去解析报错的麻烦），用 `utf-8` 编码。

3. **环境变量配置（10min）**
   * **操作**：配置 `.env` 文件。
   * **锁定决策**：**使用 DeepSeek（deepseek-chat）**。Base URL 设为 `https://api.deepseek.com/v1`，API Key 存入 `.env`。用 `ChatOpenAI(model="deepseek-chat", base_url="https://api.deepseek.com/v1")` 初始化，DeepSeek 支持 function calling。同时确认 Embedding 方案——DeepSeek 无 Embedding API，后续阶段二锁定使用本地 `BAAI/bge-small-zh`。

***

### 阶段二：RAG 检索系统（目标：2.5小时）

**核心任务：实现“查得准、排得对、能溯源”的知识库。这是面试必问点。**

1. **文档加载与智能分割（30min）**
   * **操作**：读取 `data/` 下所有 txt，合并为一个文档列表。
   * **技术方案**：使用 `RecursiveCharacterTextSplitter`。
   * **关键逻辑**：**分隔符优先级**按 `["\n\n", "\n", "。"， "！", "？", " ", ""]` 设置。**Chunk Size 设为 500，Overlap 设为 50**——这样既能保留上下文，又不至于让检索颗粒度太粗。不要用固定长度硬切。

2. **向量化存储（30min）**
   * **操作**：将分割好的文档块存入向量库。
   * **技术方案**：`Chroma`（轻量级，内存模式，无需单独安装数据库服务）。
   * **关键逻辑**：**锁定：Embedding 模型使用 `BAAI/bge-small-zh`（本地，通过 sentence-transformers 加载）**。DeepSeek 无 Embedding API，bge-small-zh 中文效果好且 CPU 可跑。**必须将文档块对应的文件名（如 `faq.txt`）作为 metadata 存入**，为后续"引用溯源"做准备。

3. **混合检索与重排序（1小时）—— 核心亮点**
   * **操作**：不只用向量检索。
   * **技术方案**：**Ensemble Retriever（集成检索）** = BM25（关键词精确匹配） + 向量检索（语义匹配），权重设为 4:6。
   * **重排序（已锁定，必做）**：召回 Top-10 文档后，**接入 Reranker**。使用 `CrossEncoder`（模型锁定 `BAAI/bge-reranker-base`，中文场景配套 bge-small-zh）对（问题，文档块）逐个打分，重排后只取 Top-3。这是面试亮点——纯向量检索搜不准"多少钱"命中"$49"，加 BM25 后命中率提升，再加 Reranker 后 Top-3 精度进一步提升。
   * **踩坑预防**：如果只做向量检索，问“多少钱”可能搜不到“\$49”。加上 BM25 就能精准命中。

4. **引用溯源封装（30min）**
   * **操作**：将上述流程封装成一个纯函数 `def get_knowledge(query)`。
   * **技术逻辑**：函数返回的不只是“拼接好的上下文”，**必须附带来源文件名和原文段落**。比如返回 `{"context": "...", "sources": ["faq.txt 第2段"]}`。
   * **目的**：让后续 Agent 在生成时，能底气十足地说“根据《产品手册》显示……”。

***

### 阶段三：多 Agent 协作调度（目标：3小时）

**核心任务：实现“一个领导带三个兵”的调度模式。**

1. **定义 Agent 状态（State）（30min）**
   * **操作**：用 TypedDict 定义全局消息传递格式。
   * **技术方案（LangGraph 核心）**：定义 `AgentState` 包含 `messages`（对话历史）、`current_agent`（当前执行者）、`intermediate_steps`（中间思考步骤）。
   * **关键逻辑（补丁 P1：记忆机制补强）**：必须定义**双层记忆**，不能只加一个字段敷衍：
     * `short_term_memory`：当前会话的完整 messages（LangGraph 自动维护），用于跨轮对话——用户第一轮说"我叫张三"，第二轮 Agent 输出中要能引用"张三"。
     * `cross_agent_memory`：跨 Agent 共享的"工作笔记"，每个 Agent 执行完后写入摘要（如 ContentAgent 写了什么帖子），后续 Agent 能读到。Supervisor 在路由决策时也可以参考。
     * **Demo 展示点**：两轮对话中，第二轮输出包含第一轮的信息 → 验证跨轮记忆生效。面试官追问"你的记忆机制怎么设计的"时，能讲出双层设计而非"加了个字段"。

2. **编写三个专家 Agent 的系统指令（Prompt）（45min）**
   * **操作**：不需要写复杂的代码逻辑，**重点是写三段极具业务针对性的 System Prompt**。
   * **ContentAgent 指令**：强调“必须引用阶段二返回的 sources，禁止编造数据，语气要符合年轻化出海品牌”。
   * **SocialAgent 指令**：强调“输出必须包含 `线索等级(HOT/WARM/COLD)` 和 `判断依据`”。
   * **SalesAgent 指令**：强调“HOT 线索要主动引导加微信/WhatsApp，WARM 线索发案例，COLD 线索自动回复模板”。

3. **构建 Supervisor 路由节点（1小时）**
   * **操作**：实现“领导”节点。
   * **技术方案**：利用 LLM 的 **Function Calling** 做路由。定义三个路由选项（content/social/sales），让 LLM 根据用户输入选一个，**强制 LLM 必须输出 JSON 格式**，如 `{"next_agent": "content"}`。
   * **关键逻辑**：如果用户问题模糊（如“帮帮我”），Supervisor 必须主动追问一句“您是想写帖子，还是想回复评论？”——这能展示“任务规划”能力。

4. **编排状态图（State Graph）（45min）**
   * **操作**：将 Supervisor 和三个 Agent 节点加入图。
   * **技术方案**：`add_conditional_edges` 实现从 Supervisor 动态跳转到指定 Agent，Agent 执行完后 **必须返回给 Supervisor**（循环），由 Supervisor 判断是否结束，而不是 Agent 直接结束。
   * **产出**：一个能在终端打印出“当前在哪个节点、调用了什么工具”的链路日志。

***

### 阶段四：工具调用（Function Calling / MCP）（目标：1.5小时）

**核心任务：让 Agent 不再是“只会动嘴的纯文本模型”，而是“能动手干活”的执行者。**

1. **封装“内部 RAG 工具”（30min）**
   * **操作**：将阶段二写好的 `get_knowledge` 函数，用 `@tool` 装饰器包裹。
   * **技术逻辑**：**务必写清楚该工具的 docstring（描述）**，比如：“当用户询问公司内部信息、价格、功能介绍时调用此工具”。因为 Agent 是靠 docstring 来决定是否调用这个工具的。

2. **封装外部工具：MCP server + @tool（45min → 调整为 60min）**
   * **操作**：制作 2 个外部工具。**搜索工具走 MCP 协议，CRM 工具走 @tool**——面试时能讲清两种工具调用方式的区别。
   * **技术方案**：
     * **工具 A（模拟搜索引擎 → MCP server）**：新建 `src/tools/mcp_search_server.py`，用 `mcp` Python SDK 写一个 MCP server，暴露 `search_web(query)` 工具。输入关键词，返回一段模拟的"2026年行业趋势文本"（硬编码）。新建 `src/tools/mcp_client.py`，用 `langchain-mcp-adapters` 把 MCP server 的工具加载为 LangChain tool，供 Agent 调用。
     * **工具 B（模拟 CRM → @tool）**：在 `src/tools/crm_tool.py` 中用 `@tool` 装饰器实现 `save_to_crm(name, phone, requirement)`，利用 Python 全局字典充当数据库，打印"保存成功"。
   * **关键逻辑**：在工具内部加 `print` 语句，以便在控制台清楚看到"Tool called: search_web (MCP)"和"Tool called: save_to_crm"。
   * **面试话术**：`search_web` 走 MCP 协议（跨进程标准协议），`get_knowledge` 和 `save_to_crm` 走 LangChain @tool（进程内函数装饰）。生产环境外部工具都应走 MCP 实现解耦。

3. **将工具绑定给 Agent（15min）**
   * **操作**：在初始化 Agent 时绑定工具。**注意搜索工具来自 MCP（需先启动 MCP server），其余来自 @tool。**
     * ContentAgent 绑定：RAG 工具（@tool） + 搜索工具（MCP）
     * SalesAgent 绑定：RAG 工具（@tool） + CRM 工具（@tool）
     * SocialAgent 绑定：RAG 工具（@tool）（可选加搜索）
   * **检查**：确保 ContentAgent 不调用 CRM，SalesAgent 不调用搜索——实现工具权限隔离（加分项）。启动前须先运行 `python src/tools/mcp_search_server.py` 启动 MCP server。

***

### 阶段五：评测体系与可视化界面（目标：1小时）

**核心任务：证明你的系统“有用”，且能让面试官肉眼可见。**

1. **评测脚本（30min）**
   * **操作**：编写一个不依赖 UI 的纯 Python 脚本。
   * **技术方案**：定义 3 个测试 Case。
     * Case 1（内容生成）：输入“写帖子”，检测输出内容是否包含企业名称。
     * Case 2（线索识别）：输入“多少钱？我想买”，检测输出是否识别为 HOT。
     * Case 3（RAG溯源）：输入“试用期多久？”，检测 RAG 返回的来源是否包含 `faq.txt`。
   * **产出**：运行脚本，直接打印出 **"准确率：当前 3/3 通过"** 这样一行硬数据。
   * **补丁 P2：归因 + 回归（JD 要求"有归因有回归测试"，不能只判 pass/fail）**：
     * **归因**：每个 Case 失败时打印定位信息——`路由错误`（Supervisor 选错 Agent）、`检索失败`（RAG 没召回）、`生成偏差`（输出格式不对）、`工具未调用`（该调没调）。故意改坏 Supervisor prompt → 评测输出"Case 2 失败：路由错误，期望 sales 实际 content"（证明归因生效）。
     * **回归**：脚本支持 `--regression` 参数，一键重跑全部 Case 并对比上次结果。历史结果保存到 `eval_results/` 目录（JSON 格式），能看到"Case 2 从 FAIL → PASS"。

2. **Streamlit 极简 UI（30min）**
   * **操作**：搭一个极丑但功能清晰的网页。
   * **技术方案**：左侧边栏放“运行日志”（展示 Supervisor 调用了哪个 Agent，调用了什么工具）。主界面放输入框和输出框。
   * **关键功能**：**加一个 “显示链路追踪” 的折叠框**，把 LangGraph 每次运行的完整轨迹以 JSON 字符串形式展示出来。面试官不需要你界面好看，**他要看的是中间链路是否跑通**。

***

### 阶段六：文档与面试弹药库（目标：1小时）

**核心任务：把你做的事情固化下来，防止面试时嘴跟不上手。**

1. **README.md 编写（30min）**
   * **必须包含**：
     * 一张用 **Mermaid** 语法画的架构图（在 Markdown 里直接渲染），包含“用户 -> Supervisor -> \[Content/Social/Sales] -> RAG/CRM工具”的流向。
     * **“为什么选这套技术栈”** 表格（比如：为什么用 Chroma？答：轻量级，无需 Docker，方便面试官本地跑起来）。
     * 运行截图（把 Streamlit 界面截图贴进去）。

2. **技术设计文档（design.md）（30min）**
   * **核心内容**：**专门写一节“踩坑与优化”**。
     * 坑 1：Agent 总是胡编价格 -> 解决方案：强制在 Prompt 中加入“如果 RAG 没搜到，请回答不知道”。
     * 坑 2：向量检索搜不到专有名词 -> 解决方案：引入 BM25 混合检索，准确率从 70% 提到 85%。
   * **目的**：面试官问“遇到最大困难”时，直接照着这页念都行。

***

### 【注】已结束的阶段在阶段名后使用 ✅ 标记已完成
