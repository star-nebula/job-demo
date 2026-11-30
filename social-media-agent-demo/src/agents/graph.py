"""多 Agent 协作调度 — Supervisor 路由 + State Graph 编排

架构：
  Supervisor（路由节点）→ ContentAgent / SocialAgent / SalesAgent → Supervisor（循环）

Supervisor 利用 LLM Function Calling 做路由决策：
  - "写帖子" → content
  - "回复评论"/"分析评论" → social
  - "多少钱"/"我想买"/"购买" → sales
  - 模糊问题 → 追问（不路由，直接让 LLM 追问）

每个 Agent 执行完后必须返回 Supervisor，由 Supervisor 判断是否结束。

工具权限隔离（阶段四）：
  - ContentAgent: get_knowledge + search_web (MCP)
  - SocialAgent:  get_knowledge
  - SalesAgent:   get_knowledge + save_to_crm
  - ContentAgent 不调 CRM，SalesAgent 不调搜索 — 权限隔离
"""

import json
import os
import re
from typing import Literal, Optional

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI
from langgraph.graph import StateGraph, END

from src.agents.state import AgentState
from src.agents.prompts import (
    CONTENT_AGENT_PROMPT,
    SOCIAL_AGENT_PROMPT,
    SALES_AGENT_PROMPT,
    _format_prompt,
)

load_dotenv()

# 演示模式：DEMO_MODE=1 时改用离线确定性 Mock LLM + 空工具集，
# 无需 DeepSeek Key、无需下载 embedding/reranker 模型即可跑通整条链路。
_DEMO_MODE = os.getenv("DEMO_MODE", "").strip().lower() in ("1", "true", "yes", "on", "mock", "offline")

# ============================================================
# LLM 基础配置
# ============================================================
_LLM_CONFIG = {
    "model": os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
    "api_key": os.getenv("DEEPSEEK_API_KEY"),
    "base_url": os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
    "temperature": 0.3,
}


def _create_llm() -> ChatOpenAI:
    """创建基础 LLM 实例（无工具绑定，Supervisor 用）。"""
    if _DEMO_MODE:
        from src.agents.mock_llm import get_mock_llm
        return get_mock_llm()  # type: ignore[return-value]
    return ChatOpenAI(**_LLM_CONFIG)


def _create_llm_with_tools(tools: list[BaseTool]) -> ChatOpenAI:
    """创建绑定了工具的 LLM 实例（Agent 用）。

    Args:
        tools: LangChain tool 列表

    Returns:
        绑定了工具的 ChatOpenAI 实例
    """
    if _DEMO_MODE:
        from src.agents.mock_llm import get_mock_llm
        return get_mock_llm()  # type: ignore[return-value]
    llm = ChatOpenAI(**_LLM_CONFIG)
    if tools:
        return llm.bind_tools(tools)
    return llm


# 基础 LLM（Supervisor 用，不需要工具）
_llm = _create_llm()


def _log(node_name: str, detail: str = "") -> None:
    """统一日志输出，便于追踪链路。"""
    print(f"[Graph] 当前节点: {node_name}", end="")
    if detail:
        print(f" → {detail}", end="")
    print()


# ============================================================
# 辅助函数：构建跨 Agent 记忆的上下文文本
# ============================================================
def _build_user_context(state: AgentState) -> str:
    """从 cross_agent_memory 和 messages 中提取用户上下文。

    优先使用 cross_agent_memory 中的摘要；
    如果用户之前透露了名字等信息，从最近的消息中提取。
    """
    parts: list[str] = []

    # 跨 Agent 记忆（前一个 Agent 的工作摘要）
    if state.get("cross_agent_memory"):
        parts.append("【前序 Agent 工作摘要】")
        for agent_name, summary in state["cross_agent_memory"].items():
            parts.append(f"- {agent_name}: {summary}")

    # 从消息历史中提取用户可能提过的个人信息
    user_messages = [
        msg.content for msg in state.get("messages", [])
        if isinstance(msg, HumanMessage)
    ]
    if user_messages:
        recent_user_msgs = user_messages[-3:]  # 最近 3 条用户消息
        parts.append("【用户近期消息】")
        for i, msg in enumerate(recent_user_msgs):
            parts.append(f"- 第{i+1}轮: {msg[:200]}")

    return "\n".join(parts) if parts else "（暂无上下文信息）"


# ============================================================
# Supervisor 路由节点
# ============================================================
SUPERVISOR_SYSTEM_PROMPT = """你是 GlowLink 多 Agent 系统的**调度中心（Supervisor）**。

你需要根据用户的输入，决定将任务分配给哪个专家 Agent。

## 可用的 Agent
- **content**: 内容创作专家 — 写帖子、写文案、生成社交媒体内容、搜索行业趋势
- **social**: 社媒运营专家 — 分析评论、回复评论、判断用户意图、评估线索等级
- **sales**: 销售转化专家 — 回答价格/购买问题、处理购买意向、引导成交

## 路由规则
1. 用户想写帖子/文案/内容 → content
2. 用户想回复评论/分析评论/判断意图 → social
3. 用户问价格/购买/想买/多少钱 → sales
4. 用户问产品功能/介绍公司 → content（先查知识库再生成内容）
5. 用户提到"线索"/"客户意向"/"跟进" → sales

## 追问规则（重要！）
如果用户的问题**过于模糊**，无法判断应该分配给哪个 Agent，你必须追问而不是强行路由。
模糊问题示例："帮帮我"、"在吗"、"有个问题"
此时回复格式为：`{"next_agent": "clarify", "clarify_question": "您好！请问您是想写帖子、回复评论，还是咨询产品相关问题？"}`

## 输出格式（严格遵守）
你必须只输出一行 JSON，不要输出任何其他内容：

正常路由：
```json
{"next_agent": "content", "reason": "用户想写一篇推广帖子"}
```

需要追问：
```json
{"next_agent": "clarify", "clarify_question": "您是想写帖子，还是想回复评论？"}
```

直接结束（用户说谢谢/再见/好的）：
```json
{"next_agent": "finish", "reason": "用户表示对话结束"}
```
"""


def supervisor_node(state: AgentState) -> dict:
    """Supervisor 路由节点：分析用户意图，决定下一个 Agent。

    Args:
        state: 当前全局状态

    Returns:
        包含 current_agent、intermediate_steps 等更新的状态字段
    """
    _log("Supervisor", "开始分析用户意图...")

    messages = state.get("messages", [])
    if not messages:
        return {"current_agent": "finish", "intermediate_steps": [{"node": "Supervisor", "action": "无消息，结束"}]}

    # 找到最新一条**未被 AIMessage 回复的** HumanMessage
    # 逻辑：收集 HumanMessage 和 AIMessage 的索引，用指针匹配
    human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    ai_indices = [i for i, m in enumerate(messages) if isinstance(m, AIMessage)]

    # 指针法：跳过已被 AIMessage 回复过的 HumanMessage，取第一条未处理的
    ai_ptr = 0
    next_user_msg = ""
    for h_idx in human_indices:
        while ai_ptr < len(ai_indices) and ai_indices[ai_ptr] <= h_idx:
            ai_ptr += 1
        if ai_ptr < len(ai_indices):
            # 这条 HumanMessage 已被回复，跳过
            ai_ptr += 1
        else:
            # 这条 HumanMessage 未被回复，就是我们要处理的
            next_user_msg = messages[h_idx].content
            break

    if not next_user_msg:
        # 所有 HumanMessage 都已处理
        _log("Supervisor", "所有用户消息已处理完毕")
        return {"current_agent": "finish",
                "intermediate_steps": [{"node": "Supervisor", "action": "所有消息已处理，结束"}]}

    # 构建 Supervisor 的消息列表
    supervisor_messages = [
        SystemMessage(content=SUPERVISOR_SYSTEM_PROMPT),
        HumanMessage(content=f"用户输入：{next_user_msg}\n\n请决定路由到哪个 Agent。"),
    ]

    # 调用 LLM 做路由决策
    response = _llm.invoke(supervisor_messages)
    raw = response.content.strip()
    print(f"[Graph] Supervisor 原始输出: {raw[:200]}")

    # 解析 JSON
    try:
        # 尝试提取 JSON（可能包裹在 ```json 中）
        json_match = re.search(r'\{[^{}]*"next_agent"[^{}]*\}', raw, re.DOTALL)
        if json_match:
            decision = json.loads(json_match.group())
        else:
            decision = json.loads(raw)
    except json.JSONDecodeError:
        # fallback：如果 LLM 没返回合法 JSON，尝试关键词匹配
        print("[Graph] Supervisor JSON 解析失败，使用关键词 fallback")
        raw_lower = raw.lower()
        if any(kw in raw_lower for kw in ["content", "写帖子", "写文案", "内容"]):
            decision = {"next_agent": "content", "reason": "fallback: 关键词匹配"}
        elif any(kw in raw_lower for kw in ["social", "评论", "回复"]):
            decision = {"next_agent": "social", "reason": "fallback: 关键词匹配"}
        elif any(kw in raw_lower for kw in ["sales", "价格", "买", "多少钱", "线索"]):
            decision = {"next_agent": "sales", "reason": "fallback: 关键词匹配"}
        else:
            decision = {"next_agent": "clarify", "clarify_question": "您好！请问您是想写帖子、回复评论，还是咨询产品相关问题？"}

    next_agent = decision.get("next_agent", "clarify")
    reason = decision.get("reason", "")

    step = {
        "node": "Supervisor",
        "action": f"路由到 {next_agent}",
        "reason": reason,
    }

    if next_agent == "clarify":
        _log("Supervisor", f"需要追问: {decision.get('clarify_question', '')[:80]}")
        step["clarify_question"] = decision.get("clarify_question", "")

    _log("Supervisor", f"决策: {next_agent}" + (f" ({reason})" if reason else ""))

    return {
        "current_agent": next_agent,
        "intermediate_steps": [step],
    }


def supervisor_router(state: AgentState) -> Literal["content", "social", "sales", "clarify", "finish"]:
    """条件边路由函数：根据 Supervisor 的决策跳转到对应节点。"""
    current = state.get("current_agent", "finish")
    valid = {"content", "social", "sales", "clarify", "finish"}
    if current not in valid:
        print(f"[Graph] 未知 Agent: {current}，默认追问")
        return "clarify"
    return current  # type: ignore[return-value]


# ============================================================
# 工具初始化（模块级缓存，避免重复创建）
# ============================================================
# RAG + CRM 工具（@tool，进程内）
_tools_rag: Optional[BaseTool] = None
_tools_crm: Optional[BaseTool] = None
# MCP 工具列表（跨进程）
_mcp_tools: list[BaseTool] = []
_mcp_loaded: bool = False
_mcp_error: Optional[str] = None


def _init_rag_tool() -> BaseTool:
    """懒加载 RAG 检索工具。"""
    global _tools_rag
    if _tools_rag is None:
        from src.tools.rag_tool import get_knowledge_tool, ensure_knowledge_base_ready
        ensure_knowledge_base_ready()
        _tools_rag = get_knowledge_tool
    return _tools_rag


def _init_crm_tool() -> BaseTool:
    """懒加载 CRM 工具。"""
    global _tools_crm
    if _tools_crm is None:
        from src.tools.crm_tool import save_to_crm
        _tools_crm = save_to_crm
    return _tools_crm


def _init_mcp_tools() -> list[BaseTool]:
    """懒加载 MCP 搜索工具（尝试启动 MCP server 子进程）。

    如果 MCP server 不可用，优雅降级为不使用 MCP 工具，
    并记录错误信息供诊断。

    Returns:
        MCP 工具列表（可能为空）
    """
    global _mcp_tools, _mcp_loaded, _mcp_error
    if _mcp_loaded:
        return _mcp_tools

    _mcp_loaded = True
    try:
        from src.tools.mcp_client import get_mcp_tools_sync
        _mcp_tools = get_mcp_tools_sync()
        print(f"[Graph] MCP 工具加载成功: {[t.name for t in _mcp_tools]}")
    except Exception as e:
        _mcp_error = str(e)
        _mcp_tools = []
        print(f"[Graph] MCP 工具加载失败（降级运行，不影响核心功能）: {e}")

    return _mcp_tools


def _get_agent_tools(agent_name: str) -> list[BaseTool]:
    """根据 Agent 名称获取对应的工具列表，实现工具权限隔离。

    ┌──────────────┬────────────────┬───────────┬──────────┐
    │ Tool         │ ContentAgent   │ SocialAgent│ SalesAgent│
    ├──────────────┼────────────────┼───────────┼──────────┤
    │ get_knowledge │ ✅             │ ✅         │ ✅       │
    │ search_web    │ ✅ (MCP)       │ ❌         │ ❌       │
    │ save_to_crm   │ ❌             │ ❌         │ ✅       │
    └──────────────┴────────────────┴───────────┴──────────┘

    Args:
        agent_name: Agent 名称 (ContentAgent/SocialAgent/SalesAgent)

    Returns:
        该 Agent 可用的工具列表
    """
    tools: list[BaseTool] = []

    # 演示模式：不加载 RAG/MCP/CRM（避免下载模型、起 MCP 子进程），Mock LLM 直接产出成品
    if _DEMO_MODE:
        return tools

    # 所有 Agent 都可以使用 RAG 工具
    tools.append(_init_rag_tool())

    if agent_name == "ContentAgent":
        # ContentAgent: RAG + MCP 搜索（不调 CRM）
        mcp_tools = _init_mcp_tools()
        tools.extend(mcp_tools)

    elif agent_name == "SalesAgent":
        # SalesAgent: RAG + CRM（不调搜索）
        tools.append(_init_crm_tool())

    elif agent_name == "SocialAgent":
        # SocialAgent: 仅 RAG（不调 CRM，不调搜索）
        pass

    return tools


# ============================================================
# 三个专家 Agent 节点
# ============================================================
def _invoke_agent(
    state: AgentState,
    system_prompt: str,
    agent_name: str,
    tools: Optional[list[BaseTool]] = None,
) -> dict:
    """通用 Agent 调用逻辑，支持 Function Calling 工具调用。

    当 LLM 返回 tool_calls 时，执行对应工具并将结果返回给 LLM 继续处理。
    支持最多 3 轮工具调用循环，防止无限循环。

    Args:
        state: 当前全局状态
        system_prompt: 该 Agent 的 System Prompt（已填充 user_context）
        agent_name: Agent 名称，用于日志和跨 Agent 记忆
        tools: 该 Agent 绑定的工具列表

    Returns:
        更新后的状态字段
    """
    _log(agent_name, "开始执行...")

    # 创建带工具的 LLM
    llm = _create_llm_with_tools(tools or [])
    tool_map = {t.name: t for t in (tools or [])}

    # 构建消息列表
    agent_messages: list = [SystemMessage(content=system_prompt)]
    recent = list(state.get("messages", []))[-10:]
    agent_messages.extend(recent)

    # 工具调用循环（最多 4 轮）
    max_tool_rounds = 4
    tool_call_log: list[str] = []
    final_output = ""
    total_tool_calls = 0
    called_rag = False      # 追踪是否已调用 RAG
    called_crm = False      # 追踪是否已调用 CRM（SalesAgent 专用）

    for round_num in range(max_tool_rounds):
        response = llm.invoke(agent_messages)

        # 检查是否有 tool_calls
        if hasattr(response, "tool_calls") and response.tool_calls:
            # LLM 请求调用工具
            agent_messages.append(response)

            for tc in response.tool_calls:
                tool_name = tc.get("name", "unknown")
                tool_args = tc.get("args", {})
                total_tool_calls += 1

                # 追踪工具调用
                if "get_knowledge" in tool_name:
                    called_rag = True
                if "save_to_crm" in tool_name:
                    called_crm = True

                # 判断工具类型
                tool_source = "MCP" if tool_name == "search_web" else "@tool"
                print(f"[Tool] Tool called: {tool_name} ({tool_source}) — args={str(tool_args)[:80]}")

                # 执行工具
                if tool_name in tool_map:
                    tool = tool_map[tool_name]
                    try:
                        result = tool.invoke(tool_args)
                        result_str = str(result)
                    except Exception as e:
                        result_str = f"工具调用失败: {e}"
                        print(f"[Tool] {tool_name} 调用异常: {e}")
                else:
                    result_str = f"未知工具: {tool_name}"

                tool_call_log.append(f"{tool_name}({tool_source})")

                # 将工具结果追加到消息历史
                from langchain_core.messages import ToolMessage
                agent_messages.append(ToolMessage(
                    content=result_str,
                    tool_call_id=tc.get("id", f"call_{tool_name}"),
                ))

            # SalesAgent 特殊处理：RAG 已调但 CRM 未调时，追加提示强制 LLM 继续
            if agent_name == "SalesAgent" and called_rag and not called_crm and "save_to_crm" in tool_map:
                print("[Graph] SalesAgent: RAG 已完成，提示 LLM 继续调用 save_to_crm...")
                from langchain_core.messages import HumanMessage
                agent_messages.append(HumanMessage(
                    content="（系统提示：你已获取产品信息，现在必须调用 save_to_crm 工具将客户信息录入 CRM，"
                            "然后再生成最终回复。不要跳过这一步！）"
                ))
        else:
            # 没有 tool_calls，LLM 直接返回文本
            final_output = response.content or ""
            break
    else:
        # 达到最大轮次，LLM 还在请求工具？取最后一轮的文本内容
        final_output = response.content or f"[达到最大工具调用轮次 ({max_tool_rounds})]"

    # 写入跨 Agent 记忆（工作摘要）
    summary = final_output[:150].replace("\n", " ") + ("..." if len(final_output) > 150 else "")

    action_detail = f"执行完成"
    if tool_call_log:
        action_detail += f"，调用工具: {', '.join(tool_call_log)}"

    _log(agent_name, f"执行完成，输出 {len(final_output)} 字符，工具调用 {total_tool_calls} 次")

    return {
        "messages": [AIMessage(content=final_output)],
        "current_agent": "supervisor",
        "cross_agent_memory": {agent_name: summary},
        "intermediate_steps": [{
            "node": agent_name,
            "action": action_detail,
            "output_len": len(final_output),
            "tool_calls": tool_call_log,
            "total_tool_calls": total_tool_calls,
        }],
    }


def content_agent_node(state: AgentState) -> dict:
    """ContentAgent：内容创作，绑定 RAG + MCP 搜索工具。"""
    user_context = _build_user_context(state)
    prompt = _format_prompt(CONTENT_AGENT_PROMPT, user_context)
    tools = _get_agent_tools("ContentAgent")
    return _invoke_agent(state, prompt, "ContentAgent", tools)


def social_agent_node(state: AgentState) -> dict:
    """SocialAgent：社媒运营/评论分析，绑定 RAG 工具。"""
    user_context = _build_user_context(state)
    prompt = _format_prompt(SOCIAL_AGENT_PROMPT, user_context)
    tools = _get_agent_tools("SocialAgent")
    return _invoke_agent(state, prompt, "SocialAgent", tools)


def sales_agent_node(state: AgentState) -> dict:
    """SalesAgent：销售转化，绑定 RAG + CRM 工具。"""
    user_context = _build_user_context(state)
    prompt = _format_prompt(SALES_AGENT_PROMPT, user_context)
    tools = _get_agent_tools("SalesAgent")
    return _invoke_agent(state, prompt, "SalesAgent", tools)


# ============================================================
# 追问 / 结束节点
# ============================================================
def clarify_node(state: AgentState) -> dict:
    """追问节点：Supervisor 无法确定意图时，生成追问消息。"""
    steps = state.get("intermediate_steps", [])
    clarify_question = "您好！请问您是想写帖子、回复评论，还是咨询产品相关问题？"

    # 从 Supervisor 的 intermediate_steps 中获取追问文本
    for step in steps:
        if step.get("node") == "Supervisor" and "clarify_question" in step:
            clarify_question = step["clarify_question"]
            break

    _log("Clarify", f"追问: {clarify_question[:80]}")

    return {
        "messages": [AIMessage(content=clarify_question)],
        "current_agent": "supervisor",
        "intermediate_steps": [{"node": "Clarify", "action": "追问用户"}],
    }


def after_agent_router(state: AgentState) -> Literal["supervisor", "finish"]:
    """Agent 执行完后决定：返回 Supervisor 继续循环，还是结束。

    判断逻辑：
    - 检查 messages 中是否还有**未被 AIMessage 直接回复的 HumanMessage**
    - 有未处理的 → 返回 supervisor 继续调度
    - 全部已处理 → finish

    具体做法：逐条遍历 HumanMessage，检查其后面是否有 AIMessage 覆盖。
    如果有任何一条 HumanMessage 后面没有 AIMessage，说明还需要继续处理。
    """
    messages = state.get("messages", [])
    if not messages:
        return "finish"

    # 收集所有 HumanMessage 和 AIMessage 的位置
    human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    ai_indices = [i for i, m in enumerate(messages) if isinstance(m, AIMessage)]

    if not human_indices:
        return "finish"

    # 用指针法：对于每一条 HumanMessage，尝试匹配一条 AIMessage
    ai_idx = 0
    unprocessed = 0
    for h_idx in human_indices:
        # 找到第一条在 h_idx 之后的 AIMessage
        while ai_idx < len(ai_indices) and ai_indices[ai_idx] <= h_idx:
            ai_idx += 1
        if ai_idx < len(ai_indices):
            # 这条 HumanMessage 后面有 AIMessage，消耗掉这条 AIMessage
            ai_idx += 1
        else:
            # 没有足够的 AIMessage 来覆盖这条 HumanMessage
            unprocessed += 1

    if unprocessed > 0:
        _log("Router", f"还有 {unprocessed} 条用户消息未处理，返回 Supervisor")
        return "supervisor"

    _log("Router", "所有用户消息已处理，本轮结束")
    return "finish"


# ============================================================
# 构建 State Graph
# ============================================================
def build_graph() -> StateGraph:
    """构建并返回 LangGraph StateGraph。

    Graph 结构：
        supervisor ──→ content ──→ supervisor（循环）
                    ├─→ social  ──→ supervisor（循环）
                    ├─→ sales   ──→ supervisor（循环）
                    ├─→ clarify ──→ finish（追问后等待用户回复）
                    └─→ finish  ──→ END

    Returns:
        编译后的 StateGraph
    """
    workflow = StateGraph(AgentState)

    # 添加节点
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("content", content_agent_node)
    workflow.add_node("social", social_agent_node)
    workflow.add_node("sales", sales_agent_node)
    workflow.add_node("clarify", clarify_node)

    # 入口
    workflow.set_entry_point("supervisor")

    # Supervisor → 条件跳转到各 Agent / clarify / finish
    workflow.add_conditional_edges(
        "supervisor",
        supervisor_router,
        {
            "content": "content",
            "social": "social",
            "sales": "sales",
            "clarify": "clarify",
            "finish": END,
        },
    )

    # Agent 执行完后 → 返回 supervisor（循环）或结束
    workflow.add_conditional_edges(
        "content",
        after_agent_router,
        {"supervisor": "supervisor", "finish": END},
    )
    workflow.add_conditional_edges(
        "social",
        after_agent_router,
        {"supervisor": "supervisor", "finish": END},
    )
    workflow.add_conditional_edges(
        "sales",
        after_agent_router,
        {"supervisor": "supervisor", "finish": END},
    )

    # clarify 后等待用户回复
    workflow.add_edge("clarify", END)

    return workflow.compile()


# ============================================================
# 自检入口
# ============================================================
if __name__ == "__main__":
    import io
    import sys
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

    print("=" * 60)
    print("Agent Graph 自检（含阶段四：工具调用）")
    print("=" * 60)

    graph = build_graph()
    print("Graph 构建完成")

    # 测试用例（覆盖工具调用场景）
    test_inputs = [
        # 原有路由测试
        ("帮我写一条推特长文，介绍GlowLink的功能", "路由: ContentAgent + RAG"),
        ("这个评论怎么回复：'你们产品太贵了'", "路由: SocialAgent"),
        ("你们产品多少钱？我想买", "路由: SalesAgent + RAG + CRM"),
        ("帮帮我", "路由: Clarify"),
        # 阶段四新增：工具调用测试
        ("帮我搜一下2026年SaaS出海的行业趋势", "ContentAgent + MCP搜索"),
    ]

    for user_input, desc in test_inputs:
        print(f"\n{'─'*60}")
        print(f">>> [{desc}] 用户: {user_input}")
        initial_state: AgentState = {
            "messages": [HumanMessage(content=user_input)],
            "current_agent": "supervisor",
            "intermediate_steps": [],
            "cross_agent_memory": {},
        }
        result = graph.invoke(initial_state, config={"recursion_limit": 10})

        # 打印最终输出
        final_msgs = result.get("messages", [])
        if final_msgs:
            last_ai = [m for m in final_msgs if isinstance(m, AIMessage)]
            if last_ai:
                output = last_ai[-1].content
                safe_output = output[:300].encode('ascii', errors='replace').decode('ascii')
                print(f">>> 系统: {safe_output}...")
                if len(output) > 300:
                    print(f"    （总长度: {len(output)} 字符）")

        # 打印链路日志（含工具调用信息）
        steps = result.get("intermediate_steps", [])
        print(f">>> 链路: {' → '.join(s['node'] for s in steps)}")
        for s in steps:
            if s.get("tool_calls"):
                print(f"    [{s['node']}] 调用工具: {', '.join(s['tool_calls'])}")
        print(f">>> 跨 Agent 记忆: {list(result.get('cross_agent_memory', {}).keys())}")
