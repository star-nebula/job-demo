"""agents — 多 Agent 协作调度模块

导出：
  - build_graph(): 构建 LangGraph StateGraph
  - AgentState: 全局状态类型
"""

from src.agents.graph import build_graph
from src.agents.state import AgentState

__all__ = ["build_graph", "AgentState"]
