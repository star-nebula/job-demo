# AGENTS.md — 项目身份与技术栈

## 项目概述

- **项目名称**：social-media-agent-demo
- **目标**：AI Agent demo 项目（出海社媒获客矩阵 Agent 系统）
- **定位**：面向技术展示，演示多 Agent 协作、RAG、MCP 等核心能力

## 技术栈

| 层 | 选型 |
|----|------|
| LLM | DeepSeek (deepseek-chat), OpenAI 兼容接口 |
| Embedding | BAAI/bge-small-zh (本地, sentence-transformers) |
| Reranker | BAAI/bge-reranker-base (CrossEncoder) |
| 向量库 | Chroma (内存模式) |
| Agent 框架 | LangChain + LangGraph |
| Agent 模式 | Supervisor 路由 (非 ReAct 自由路由) |
| 工具调用 | @tool (进程内) + MCP server (跨进程, 搜索工具) |
| MCP SDK | mcp (Python) + langchain-mcp-adapters |
| UI | Streamlit |
| 评测 | 纯 Python 脚本 + JSON 输出 |
| 数据 | .txt (UTF-8), 虚拟公司 GlowLink |
| Python | 3.11+ |

## 关键规则

1. **防膨胀**：新功能对照 DevPrep.md §3.3 三条规则判断，不满足就砍
2. **验收驱动**：每个阶段做完对照 DevPrep.md §5 验收标准，全部通过才算结束
3. **AI Engineering Loop**：每次改代码记录"拆→执行→看结果→定问题→改→验证"，写入 design.md
4. **技术决策锁定**：DevPrep.md §4 锁定表中的决策不中途改，要改先记 .memory/context/decisions.md
5. **代码规范**：类型注解必写，@tool 的 docstring 必写（决定 Agent 是否调用）
6. **演示路径**：DevPrep.md §6 四幕演示脚本定义了终点线，所有开发服务于这条路径

## 文档索引

| 文档 | 用途 |
|------|------|
| TaskList.md | 执行清单——怎么建（6 个阶段） |
| DevPrep.md | 前置护栏——边界、验收、决策、演示脚本 |
| .memory/DevHandoff_Prompt.md | 开发交接 Prompt——新会话入口模板 |
| .memory/context/decisions.md | 技术决策变更记录 |
| .memory/working/todo.md | 阶段进度跟踪 |
