"""AgentState 定义 — LangGraph 全局状态（含双层记忆）

双层记忆设计（对应 DevPrep P1 补丁）：
  - short_term_memory: 当前会话完整消息历史（LangGraph 自动维护），
    用于跨轮对话——用户第一轮说"我叫张三"，第二轮 Agent 输出能引用。
  - cross_agent_memory: 跨 Agent 共享的"工作笔记"，
    每个 Agent 执行完后写入摘要，后续 Agent 能读到前一个 Agent 做了什么。
    Supervisor 在路由决策时也会参考，避免重复调度。
"""

import operator
from typing import Annotated, Any, Sequence
from typing_extensions import TypedDict
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage


def _merge_steps(left: list[dict[str, Any]], right: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reducer：将新的中间步骤追加到已有步骤列表后。"""
    return (left or []) + (right or [])


def _merge_memory(left: dict[str, str], right: dict[str, str]) -> dict[str, str]:
    """Reducer：将新的跨 Agent 记忆合并到已有记忆中。"""
    merged = dict(left or {})
    merged.update(right or {})
    return merged


class AgentState(TypedDict):
    """LangGraph 全局状态，所有节点共享此结构。

    Attributes:
        messages: 对话历史（LangGraph 用 add_messages reducer 自动追加）
        current_agent: 当前被调度的 Agent 名称（content/social/sales/supervisor）
        intermediate_steps: 中间步骤列表，记录节点执行轨迹（链路日志用）
        cross_agent_memory: 跨 Agent 共享摘要，每个 Agent 执行后写入
    """
    messages: Annotated[Sequence[BaseMessage], add_messages]
    current_agent: str
    intermediate_steps: Annotated[list[dict[str, Any]], _merge_steps]
    cross_agent_memory: Annotated[dict[str, str], _merge_memory]
