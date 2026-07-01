# 技术决策记录

> 格式：[日期] 决策项 → 选定方案 | 原因

## 2026-07-01 初始决策（DevPrep.md v1.0 锁定）

- [2026-07-01] LLM 提供商 → DeepSeek (deepseek-chat) | 用户确认，国内直连，支持 function calling
- [2026-07-01] Embedding → BAAI/bge-small-zh (本地) | DeepSeek 无 Embedding API，bge-small-zh 中文效果好
- [2026-07-01] Reranker → BAAI/bge-reranker-base | 用户确认加上，中文场景与 embedding 配套
- [2026-07-01] MCP → 真接一个（搜索工具） | 用户确认，展示 MCP 理解，搜索是只读操作实现简单
- [2026-07-01] Agent 模式 → Supervisor 路由 | 展示任务规划能力，路由可控
- [2026-07-01] 混合检索 → BM25 + 向量 4:6 | "多少钱"命中"$49"靠 BM25
- [2026-07-01] 记忆机制 → 双层 (short_term + cross_agent) | 补丁 P1，JD 要求记忆机制不能只是"加个字段"
- [2026-07-01] 评测体系 → 3 Case + 归因 + 回归 | 补丁 P2，JD 要求"有归因有回归测试"
