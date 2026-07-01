"""MCP 模拟搜索引擎 — 通过 MCP 协议暴露 search_web 工具

技术说明：
  - 使用 mcp Python SDK 创建 MCP server
  - 暴露 search_web(query) 工具，返回模拟的行业趋势数据
  - 面试展示点：搜索工具走 MCP 协议（跨进程标准），与 @tool（进程内）形成对比

启动方式：
    python src/tools/mcp_search_server.py

或使用 mcp dev 调试：
    mcp dev src/tools/mcp_search_server.py
"""

import asyncio
import json
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

# ============================================================
# 模拟搜索结果数据
# ============================================================
_MOCK_SEARCH_RESULTS: dict[str, str] = {
    "SaaS": """【2026年SaaS出海行业趋势报告】

1. AI-First 成为标配：超过 70% 的出海 SaaS 产品已集成 AI 能力，
   包括智能客服、自动化营销、数据分析等模块。

2. 社媒获客 ROI 持续走高：LinkedIn 和 TikTok 成为 B2B SaaS 
   获客的主战场，短视频内容获客成本比传统广告低 40%。

3. 本地化能力决定成败：多语言支持、本地支付方式、合规性
   成为海外客户选择 SaaS 产品的 Top 3 考量因素。

4. PLG（产品驱动增长）模式主流化：免费试用 + 自助升级的
   模式在北美市场渗透率超过 65%，远高于传统销售驱动模式。

5. 东南亚和中东成为新增长极：2026 年 Q1 东南亚 SaaS 市场
   同比增长 35%，中东市场增长 28%。""",

    "社媒营销": """【2026年社媒营销趋势分析】

1. 短内容为王：60 秒以内的短视频占社媒总流量的 80%，
   TikTok、Instagram Reels、YouTube Shorts 是核心阵地。

2. AI 内容生成普及：超过 50% 的出海企业已使用 AI 工具
   辅助社媒内容创作，效率提升 3-5 倍。

3. 社交电商爆发：TikTok Shop 2026 年 GMV 预计突破
   500 亿美元，社媒从"种草"到"拔草"全链路闭环。

4. 社区运营价值凸显：Discord、WhatsApp 群组成为
   高价值用户运营的核心渠道，用户 LTV 提升 2-3 倍。

5. 数据驱动决策：社媒分析工具的采用率同比增长 45%，
   从"拍脑袋发帖"到"数据指导内容策略"。""",

    "跨境电商": """【2026年跨境电商行业洞察】

1. 全托管模式退潮，品牌出海回归：Temu/SHEIN 全托管模式
   利润空间压缩，越来越多商家转向品牌独立站 + 社媒矩阵。

2. AI 客服渗透率超 60%：智能客服处理 80% 的售前咨询，
   人工客服专注于高价值客户转化。

3. 社交信任成为转化核心：UGC（用户生成内容）和 KOC
   种草内容的转化率是品牌广告的 3-5 倍。

4. 合规成本上升：GDPR、CCPA 等数据隐私法规趋严，
   合规成为出海企业的基础门槛而非加分项。""",

    "AI营销": """【2026年AI营销自动化趋势】

1. 多 Agent 协作系统兴起：单一 AI 助手已不够用，
   多 Agent 协作（内容+运营+销售）成为主流架构。

2. 个性化触达：AI 驱动的千人千面营销，邮件/社媒
   推送的打开率提升 40%，转化率提升 25%。

3. 预测性分析：基于历史数据预测客户流失、购买意向，
   提前干预将客户留存率提升 20%。

4. 内容生成 + 分发一体化：AI 不仅生成内容，还能
   自动选择最佳发布时间、平台和受众定向。

5. 合规性 AI：自动检测营销内容是否符合当地法规，
   降低出海企业的合规风险。""",
}


# ============================================================
# MCP Server 定义
# ============================================================
# 创建 MCP Server 实例
server = Server("search-server")


@server.list_tools()
async def list_tools() -> list[Tool]:
    """列出 MCP server 提供的所有工具。"""
    return [
        Tool(
            name="search_web",
            description=(
                "搜索互联网获取最新的行业趋势、市场数据、竞品分析等外部信息。"
                "当用户询问行业趋势、市场动态、竞品情况、最新技术发展等需要外部信息"
                "的问题时，使用此工具。支持搜索关键词：SaaS、社媒营销、跨境电商、AI营销等。"
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "搜索关键词，例如 'SaaS出海趋势'、'社媒营销'、'跨境电商'",
                    },
                },
                "required": ["query"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    """执行工具调用，返回模拟搜索结果。

    Args:
        name: 工具名称
        arguments: 工具参数

    Returns:
        文本内容列表
    """
    if name != "search_web":
        return [TextContent(type="text", text=f"未知工具: {name}")]

    query = arguments.get("query", "")
    print(f"[MCP Server] Tool called: search_web (MCP) — query={query[:80]}")

    # 匹配关键词到模拟数据
    matched_results: list[str] = []
    for keyword, content in _MOCK_SEARCH_RESULTS.items():
        if keyword.lower() in query.lower() or any(
            kw in query for kw in ["趋势", "行业", "市场", "营销", "出海", "跨境", "SaaS"]
        ):
            matched_results.append(content)

    if not matched_results:
        # 没有精确匹配时，返回最相关的几条
        matched_results = list(_MOCK_SEARCH_RESULTS.values())[:2]

    # 限制返回长度
    result = "\n\n---\n\n".join(matched_results[:3])

    # 截断过长的结果
    if len(result) > 2000:
        result = result[:2000] + "\n\n...(结果已截断)"

    print(f"[MCP Server] search_web 返回 {len(result)} 字符")
    return [TextContent(type="text", text=result)]


# ============================================================
# 启动入口
# ============================================================
async def main() -> None:
    """启动 MCP search server（stdio 传输）。"""
    print("[MCP Server] 启动 search-server (stdio)...")
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


if __name__ == "__main__":
    asyncio.run(main())
