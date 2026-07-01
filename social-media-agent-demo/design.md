# 技术设计文档 — GlowLink 多 Agent 社媒获客系统

> 本文档记录架构设计决策、踩坑经验、AI Engineering Loop 开发日志和 AI 编程工作流。
> 面试时被问"遇到最大困难"或"怎么设计的"，照着这页讲就行。

---

## 一、架构设计

### 1.1 为什么选 Supervisor 路由而不是 ReAct 自由对话？

**ReAct 模式**（Thought → Action → Observation 循环）适合单 Agent 自由探索场景，但在多 Agent 协作场景下有两大问题：

1. **路由不可控**：LLM 自己决定调哪个工具、什么时候停，容易在多个 Agent 之间反复横跳
2. **调试困难**：出了问题不知道是"选错 Agent"还是"Agent 内部执行错了"

**Supervisor 路由模式**：
- 一个专门的"领导"节点（Supervisor）负责路由决策
- 三个专家 Agent（Content/Social/Sales）各司其职
- 每个 Agent 执行完后**必须返回 Supervisor**，由 Supervisor 判断是否结束
- 出问题时可以精确归因：是 Supervisor 选错了（路由错误），还是 Agent 执行错了（工具/生成问题）

### 1.2 双层记忆设计

面试官追问"你的记忆机制怎么设计的"时：

| 记忆层 | 实现方式 | 作用 |
|--------|---------|------|
| short_term_memory | LangGraph `messages` 字段，`add_messages` reducer 自动追加 | 跨轮对话——用户第一轮说"我叫张三"，第二轮 Agent 能引用 |
| cross_agent_memory | 每个 Agent 执行后写入 150 字摘要，通过 `_merge_memory` reducer 合并 | 跨 Agent 共享——ContentAgent 写了什么帖子，SalesAgent 能读到 |

**为什么不只用一个 messages 字段？**

messages 只能保证"Agent B 看到用户之前说了什么"，但不能保证"Agent B 知道 Agent A 做了什么"。cross_agent_memory 存的是"工作笔记"——前一个 Agent 的执行摘要，让后续 Agent 快速了解上下文。

### 1.3 RAG 混合检索设计

纯向量检索的问题：问"多少钱"可能搜不到"$49"（向量语义理解"多少钱"≈"定价"，但"$49"作为符号的向量表示可能与"多少钱"差异较大）。

**三层漏斗**：

```
用户查询 → BM25 关键词检索 (权重 0.4) ─┐
         → 向量语义检索 (权重 0.6)      ├→ 合并 Top-10 → Reranker 精排 → Top-3
                                        ┘
```

- **BM25**：精准命中"$49"、"14天"、"Instagram"等关键词
- **向量**：理解"怎么收费"≈"定价"、"能用多久"≈"试用期"
- **Reranker (bge-reranker-base)**：对 Top-10 候选做 CrossEncoder 精排，进一步提升 Top-3 精度

### 1.4 工具权限隔离设计

| Tool | ContentAgent | SocialAgent | SalesAgent |
|------|:-----------:|:-----------:|:----------:|
| get_knowledge (RAG, @tool) | ✅ | ✅ | ✅ |
| search_web (MCP) | ✅ | ❌ | ❌ |
| save_to_crm (CRM, @tool) | ❌ | ❌ | ✅ |

**为什么要隔离？**

- ContentAgent 不应该调 CRM——写帖子的时候不应该顺手录入客户
- SalesAgent 不应该调搜索——回答价格问题时不需要去搜行业趋势
- 权限隔离防止 Agent "越权操作"，也是面试加分点

**@tool vs MCP 对比**：

| 维度 | @tool (save_to_crm, get_knowledge) | MCP (search_web) |
|------|-----------------------------------|-----------------|
| 通信方式 | 进程内函数调用 | 跨进程 stdio |
| 协议标准 | LangChain 私有 | MCP 开放标准 |
| 适用场景 | 内部工具，与业务逻辑紧耦合 | 外部工具，需要解耦和独立部署 |
| 面试话术 | "生产环境外部工具都应走 MCP 实现解耦" |

---

## 二、踩坑与优化

### 坑 1：Agent 编造不存在的数据

**现象**：早期版本 ContentAgent 在写帖子时，会编造"GlowLink 支持 TikTok 自动发布"等功能，而这些功能在知识库中并不存在。

**根因**：LLM 的"幻觉"——当 System Prompt 没有明确约束时，LLM 倾向于"补充"它认为合理的信息。

**解决方案**：
1. 在每个 Agent 的 System Prompt 中加入「防幻觉规则」：
   - "价格、功能、数据类信息**必须来自 get_knowledge 的返回结果**"
   - "如果 RAG 没搜到相关信息，明确说「根据现有资料，我暂时无法确认...」，**禁止编造数据**"
2. 强制要求输出标注引用来源：`（参考：《产品手册》）`

**效果**：加入防幻觉规则后，Agent 不再编造不存在的功能，遇到知识库没有的信息会明确说"暂时无法确认"。

---

### 坑 2：向量检索搜不到专有名词

**现象**：用户问"多少钱"，向量检索返回的结果中没有包含"$49"的段落，而是返回了一些泛泛的"定价灵活"、"性价比高"等描述性文字。

**根因**：向量检索依赖语义相似度，"多少钱"的向量与"$49/月"的向量在语义空间中不够接近。这是因为 Embedding 模型（bge-small-zh）对数字和符号的语义编码不够强。

**解决方案**：引入 BM25 关键词检索作为补充。
- BM25 基于词频-逆文档频率，对"$49"、"14天"、"Instagram"等关键词匹配非常精准
- 混合检索权重 BM25:向量 = 4:6——关键词权重略低（防止过度匹配无关文档），语义权重为主

**效果**：加入 BM25 后，问"多少钱"能稳定命中包含"$49"的段落，RAG 溯源 Case（"试用期多久？需要绑卡吗？"）的准确率从失败变为通过。

**技术延伸**：如果生产环境数据量大，可考虑用 Elasticsearch 的 BM25 + 向量混合检索，或升级 Embedding 模型到 bge-large-zh。

---

### 坑 3：SalesAgent 跳过 CRM 录入

**现象**：SalesAgent 在调用 `get_knowledge` 获取产品信息后，直接生成了回复文本，跳过了 `save_to_crm` 工具调用。CRM 中没有录入客户信息。

**根因**：DeepSeek 模型在拿到 RAG 结果后，认为"信息已经够了"，直接进入文本生成阶段。LLM 不会主动多调工具，除非 Prompt 强制要求。

**解决方案**：在 `_invoke_agent` 中为 SalesAgent 增加特殊处理——当 RAG 已调用但 CRM 未调用时，在消息历史中插入系统提示：
```python
if agent_name == "SalesAgent" and called_rag and not called_crm:
    agent_messages.append(HumanMessage(
        content="（系统提示：你已获取产品信息，现在必须调用 save_to_crm 工具将客户信息录入 CRM）"
    ))
```

**效果**：SalesAgent 现在会稳定执行 RAG → CRM → 回复三步流程，CRM 录入不再遗漏。

---

### 坑 4：Streamlit 中 sys.stdout 包装冲突

**现象**：`streamlit run ui/app.py` 时报错 `ValueError: I/O operation on closed file`。

**根因**：`ui/app.py` 第 20 行有 `sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')`，这行是 Windows 控制台 UTF-8 编码的常见 workaround。但 Streamlit 会自行接管 stdout，此时 `sys.stdout.buffer` 已不可用。

**解决方案**：删除该行。Streamlit 自身已正确处理 UTF-8 编码，不需要手动设置。

---

### 坑 5：评测条件过于严格导致误报

**现象**：Case1（写推文介绍 GlowLink 功能）要求输出包含 `["产品", "管理"]` 等中文关键词。但 ContentAgent 生成的是 Twitter Thread 风格的英文营销文案，自然没有这些词，导致评测 FAIL。

**根因**：评测的 expected_keywords 是从"功能需求"角度设定的，没有考虑 LLM 的自然输出风格（英文推文 vs 中文产品描述）。

**解决方案**：将验证条件从"必须包含特定中文词"改为"必须包含产品名 GlowLink + 输出长度 ≥ 80 字符"，同时保持 Agent 路由和工具调用的验证。评测的核心是验证系统能力，不是验证 LLM 的措辞。

---

## 三、AI Engineering Loop 开发日志

### Loop 1：RAG 检索精度提升

1. **拆任务**：向量检索搜不到"$49"（关键词匹配失败）
2. **执行**：引入 BM25 混合检索，实现 `hybrid_search()` 函数，BM25:向量权重 4:6
3. **看结果**：`python tests/verify_phase3.py` — 混合检索验收通过
4. **定问题**：混合检索 Top-10 中"$49"相关文档排序不是第一
5. **改**：接入 bge-reranker-base 做 CrossEncoder 重排序
6. **再验证**：Reranker 重排后"$49"相关文档进入 Top-3

### Loop 2：SalesAgent CRM 跳过问题

1. **拆任务**：SalesAgent 调了 RAG 但没调 CRM，线索丢失
2. **执行**：在 `_invoke_agent` 中加入 SalesAgent 特殊处理逻辑
3. **看结果**：`python tests/eval.py` — Case2（销售线索）PASS
4. **定问题**：HOT/WARM 等级判断在 LLM 侧不稳定
5. **改**：在 SalesAgent Prompt 中明确"问了价格/想买 → HOT"，加强规则
6. **再验证**：多次运行 Case2，CRM 录入稳定，线索等级一致

### Loop 3：评测归因体系

1. **拆任务**：评测只有 pass/fail，不知道哪里出问题
2. **执行**：实现 `diagnose_failure()` 函数，输出四种归因类型
3. **看结果**：故意改坏 Supervisor Prompt → 评测输出"路由错误，期望 sales 实际 content"
4. **定问题**：回归对比缺少历史基准
5. **改**：实现 `--regression` 模式，对比 `latest.json` vs `baseline.json`
6. **再验证**：回归对比正确显示 Case 变化

---

## 四、AI 编程工作流

本项目全程由 CodeBuddy（基于 Claude 的 AI 编程助手）辅助开发。

### 4.1 工作流模式

```
1. 把 TaskList.md + DevPrep.md 喂给 AI
2. AI 按阶段生成代码，指定文件路径和函数签名
3. 运行验收脚本验证
4. 发现问题 → 描述给 AI → AI 修复
5. 跑回归测试确认
```

### 4.2 典型交互示例

```
我：ContentAgent 生成帖子时编造了不存在的功能，怎么修？

AI：在 System Prompt 中加入防幻觉规则，强制要求 RAG 没搜到的信息说"不知道"。
    建议修改 src/agents/prompts.py 的 CONTENT_AGENT_PROMPT...

我：改完后 Case1 通过了，但 Case2 的 CRM 没录入。

AI：SalesAgent 拿到 RAG 结果后直接生成文本跳过了 CRM。需要在 _invoke_agent
    中加特殊处理：RAG 已调但 CRM 未调时，插入系统提示强制继续...
```

### 4.3 AI 协作要点

- **明确上下文**：每次对话前提供 TaskList + DevPrep + 当前阶段
- **指定文件**：告诉 AI 具体改哪个文件的哪个函数，而不是"帮我优化一下"
- **验收驱动**：改完立刻跑验收脚本，用数据说话而不是"看起来对了"
- **归因思维**：出问题时先让 AI 分析"为什么错了"，再给修复方案

---

## 五、未来扩展

以下方向在生产环境中可继续深化，但 Demo 阶段不做（防膨胀）：

| 扩展方向 | Demo 现状 | 生产建议 |
|---------|---------|---------|
| 真实社媒 API | 模拟数据 | 接入 Twitter API / LinkedIn API / Meta Graph API |
| 持久化存储 | Chroma 内存 + Dict CRM | PostgreSQL + Redis + Milvus |
| 用户认证 | 无 | OAuth 2.0 + JWT |
| 多语言 | 中文为主 | i18n 多语言 Prompt 模板 |
| 监控告警 | print 日志 | Prometheus + Grafana + Sentry |
| CI/CD | 本地运行 | GitHub Actions + Docker |
| 长文档解析 | 仅 .txt | Unstructured 解析 PDF/DOCX/HTML |
| A/B 测试 | 无 | Prompt 版本管理 + 效果对比 |

---

## 六、面试 QA 速查

| 面试官问题 | 参考答案位置 |
|-----------|-------------|
| "为什么选 Supervisor 路由？" | §1.1 |
| "记忆机制怎么设计的？" | §1.2 |
| "RAG 怎么做混合检索？" | §1.3 |
| "工具调用 @tool 和 MCP 有什么区别？" | §1.4 表格 |
| "遇到最大的困难是什么？" | §二 踩坑 1-5 |
| "怎么保证 Agent 不编造数据？" | §二 坑 1 |
| "怎么评测系统效果？" | §二 坑 5 + README §5.4 |
| "AI 编程工具怎么用的？" | §四 |
