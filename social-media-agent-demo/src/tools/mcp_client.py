"""MCP Client — 通过 langchain-mcp-adapters 加载 MCP server 的工具

将 MCP search server 暴露的 search_web 工具加载为 LangChain tool，
供 Agent 通过 Function Calling 调用。

技术说明：
  - 使用 langchain-mcp-adapters 的 MultiServerMCPClient
  - 通过 stdio 传输与 MCP server 通信（子进程方式）
  - 面试展示点：MCP 是跨进程标准协议，@tool 是进程内函数装饰，
    生产环境外部工具应走 MCP 实现解耦

使用方式：
    import asyncio
    from src.tools.mcp_client import get_mcp_tools
    tools = asyncio.run(get_mcp_tools())
"""

import asyncio
import os
import sys
from typing import Optional

from langchain_core.tools import BaseTool


async def get_mcp_tools() -> list[BaseTool]:
    """异步获取 MCP search server 的工具列表。

    启动 MCP search server 子进程，通过 stdio 传输加载工具。

    Returns:
        LangChain tool 列表，包含 search_web 工具

    Raises:
        ImportError: langchain-mcp-adapters 未安装
        RuntimeError: MCP server 连接失败
    """
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient
    except ImportError:
        raise ImportError(
            "langchain-mcp-adapters 未安装。请运行: pip install langchain-mcp-adapters"
        )

    # MCP search server 的路径
    server_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "mcp_search_server.py",
    )

    # 配置 MCP client，通过 stdio 连接 search server
    config = {
        "search_server": {
            "command": sys.executable,  # 使用当前 Python 解释器
            "args": [server_path],
            "transport": "stdio",
        }
    }

    client = MultiServerMCPClient(config)

    try:
        # 加载工具（会自动启动 MCP server 子进程）
        all_tools = await client.get_tools()
        print(f"[MCP Client] 已加载 {len(all_tools)} 个 MCP 工具: {[t.name for t in all_tools]}")
        return all_tools
    except Exception as e:
        raise RuntimeError(f"MCP 工具加载失败: {e}")


def get_mcp_tools_sync() -> list[BaseTool]:
    """同步包装器，在 Agent 初始化时调用。

    Returns:
        LangChain tool 列表
    """
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # 在已有事件循环中运行（如 Jupyter）
            import nest_asyncio
            nest_asyncio.apply()
            return loop.run_until_complete(get_mcp_tools())
        return loop.run_until_complete(get_mcp_tools())
    except RuntimeError:
        # 没有事件循环，创建新的
        return asyncio.run(get_mcp_tools())
