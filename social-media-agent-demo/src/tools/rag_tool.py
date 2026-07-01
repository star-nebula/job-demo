"""RAG 知识库检索工具 — 用 @tool 装饰器封装 get_knowledge

该工具供 ContentAgent / SocialAgent / SalesAgent 调用，
用于查询 GlowLink 内部知识库（产品信息、定价、FAQ、运营策略等）。

Agent 通过 Function Calling 自动决定何时调用此工具：
  - 用户询问产品功能/价格/试用期 → 自动触发
  - 用户要求写含产品信息的帖子 → 自动触发
"""

from typing import Optional

from langchain_core.tools import tool

from src.rag.knowledge_base import get_knowledge as _get_knowledge


@tool
def get_knowledge_tool(query: str) -> str:
    """查询 GlowLink 内部知识库，获取产品信息、价格、功能、FAQ 等内容。

    当用户询问公司内部信息、价格、功能介绍、试用期、套餐方案、
    社媒运营策略等需要从内部知识库获取答案的问题时，必须调用此工具。

    Args:
        query: 用户的具体问题或查询关键词，例如 "产品价格"、"试用期多久"、"支持哪些平台"

    Returns:
        包含知识库检索结果和引用来源的文本
    """
    print(f"[Tool] Tool called: get_knowledge (RAG) — query={query[:80]}")
    result = _get_knowledge(query)
    context = result.get("context", "")
    sources = result.get("sources", [])

    output = context
    if sources:
        output += f"\n\n【参考来源】{', '.join(sources)}"

    print(f"[Tool] get_knowledge 返回 {len(context)} 字符，{len(sources)} 个来源")
    return output


def ensure_knowledge_base_ready(data_dir: str = "data") -> None:
    """确保知识库已构建（用于预热，避免首次调用时阻塞）。

    Args:
        data_dir: 数据目录路径
    """
    from src.rag.knowledge_base import build_knowledge_base
    build_knowledge_base(data_dir)
