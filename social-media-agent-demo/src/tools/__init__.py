"""tools — 工具调用模块 (Function Calling / MCP)

工具清单：
  - rag_tool.py:      get_knowledge — RAG 知识库检索 (@tool, 进程内)
  - crm_tool.py:      save_to_crm — CRM 客户录入 (@tool, 进程内)
  - mcp_search_server.py:  search_web — 模拟搜索引擎 (MCP server, 跨进程)
  - mcp_client.py:     MCP client — 加载 MCP server 工具为 LangChain tool

工具权限隔离：
  ┌──────────────┬────────────────┬───────────┬──────────┐
  │ Tool         │ ContentAgent   │ SocialAgent│ SalesAgent│
  ├──────────────┼────────────────┼───────────┼──────────┤
  │ get_knowledge │ ✅             │ ✅         │ ✅       │
  │ search_web    │ ✅ (MCP)       │ ❌         │ ❌       │
  │ save_to_crm   │ ❌             │ ❌         │ ✅       │
  └──────────────┴────────────────┴───────────┴──────────┘

设计说明：
  search_web 走 MCP 协议（跨进程标准协议），get_knowledge 和 save_to_crm
  走 LangChain @tool（进程内函数装饰）。生产环境外部工具都应走 MCP 实现解耦。
"""
