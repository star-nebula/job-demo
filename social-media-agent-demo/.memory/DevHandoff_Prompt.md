# Codebuddy 开发交接 Prompt

> **使用方式**：复制以下分隔线内的全部内容，粘贴到 Codebuddy 新会话的第一条消息中。

---

## 项目背景

我正在做一个面向招聘展示的 AI Agent demo 项目，目标公司是「乘峰出海」——一家用 AI Agent 服务出海企业的团队。招聘 JD 要求的核心能力包括：从零搭建 Agent 系统、RAG 检索、外部工具调用（含 MCP）、评测体系（有归因有回归）、AI Engineering Loop 工作方式、Claude Code/Codex 日常使用。

demo 的业务场景：**出海社媒获客矩阵 Agent**——一个 Supervisor 路由调度 ContentAgent（写帖子）、SocialAgent（回评论/识别线索）、SalesAgent（跟进/沉淀 CRM），配合 RAG 知识库 + 外部工具（搜索、CRM）的完整协作系统。

虚拟公司名叫 **GlowLink**（出海 SaaS），所有数据都是模拟的 .txt 文件。

## 项目位置

```
E:\BaiduSyncdisk\Project\job-demo\social-media-agent-demo\
```

## 当前状态

前置准备已全部完成，代码为零。**下一步从阶段一开始写代码。**

已完成的前置准备：
- TaskList.md — 6 阶段执行清单（含补丁已织入）
- DevPrep.md — 开发护栏文档（追溯矩阵、范围边界、验收标准、技术决策、演示脚本）
- .memory/ — 项目记忆结构（AGENTS.md、context/decisions.md、working/todo.md）

## 你必须先读的文件（按顺序）

1. **`.memory/AGENTS.md`** — 项目身份、技术栈、关键规则（核心，每次会话必读）
2. **`DevPrep.md`** — §4 技术决策锁定表、§5 验收标准、§6 演示脚本、§3 范围边界
3. **`TaskList.md`** — 6 阶段执行清单，每个 step 的操作、技术方案、关键逻辑

## 技术决策（已锁定，不要中途改）

| 决策项 | 选定方案 |
|-------|---------|
| LLM | DeepSeek (deepseek-chat), base_url=https://api.deepseek.com/v1 |
| Embedding | BAAI/bge-small-zh（本地, sentence-transformers） |
| Reranker | BAAI/bge-reranker-base（CrossEncoder，必做不是进阶） |
| 向量库 | Chroma（内存模式） |
| Agent 框架 | LangChain + LangGraph |
| Agent 模式 | Supervisor 路由（非 ReAct） |
| 工具调用 | @tool（进程内 RAG/CRM） + MCP server（跨进程搜索工具） |
| MCP SDK | mcp (Python) + langchain-mcp-adapters |
| UI | Streamlit（极简，不美化） |
| 数据 | .txt UTF-8，虚拟公司 GlowLink |
| Python | 3.11+ |

## 关键规则

1. **防膨胀**：新功能对照 DevPrep.md §3.3 三条规则——无 JD 映射砍、演示路径能跑通砍、超 30min 砍
2. **验收驱动**：每个阶段做完对照 DevPrep.md §5 验收标准打勾，全部通过才进下一阶段
3. **AI Engineering Loop**：每次改 Prompt/代码时记录"拆→执行→看结果→定问题→改→验证"，写入 design.md
4. **代码规范**：类型注解必写、@tool 的 docstring 必写（决定 Agent 是否调用）、snake_case
5. **补丁已织入**：TaskList.md 已包含 P1（双层记忆）和 P2（评测归因+回归），不要遗漏
6. **演示终点**：DevPrep.md §6 四幕演示脚本定义终点线，所有开发服务于这条路径能跑通

## 开发任务

**请从阶段一开始，按 TaskList.md 逐步执行。**

阶段一：环境与数据准备
1. 项目骨架搭建（创建目录结构 + requirements.txt）
2. 模拟数据编写（3 个 .txt，虚拟公司 GlowLink，刻意制造信息交叉）
3. 环境变量配置（.env，DeepSeek API Key）

完成后对照 DevPrep.md §5 阶段一验收标准验证，全部通过后进阶段二。

## 会话收尾要求

每次会话结束时：
1. 更新 `.memory/working/todo.md`（标记完成阶段）
2. 新决策追加到 `.memory/context/decisions.md`（附日期）
3. 如果做了实质性代码变更，在 `design.md` 的开发日志节记录 AI Engineering Loop 痕迹

---

> 开始吧。先读 .memory/AGENTS.md，然后从阶段一 Step 1 动手。
