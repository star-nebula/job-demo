"""Streamlit 极简 UI — GlowLink 多 Agent 社媒获客系统

功能：
  - 左侧边栏：运行日志（Supervisor 调度记录 + 工具调用记录）
  - 主界面：输入框 + 输出框
  - 链路追踪：可展开的 JSON 轨迹

用法:
    streamlit run ui/app.py
"""

import json
import os
import sys
import traceback
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import streamlit as st
from langchain_core.messages import HumanMessage, AIMessage

# ============================================================
# 页面配置
# ============================================================
st.set_page_config(
    page_title="GlowLink Agent Demo",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ============================================================
# 初始化（缓存，只执行一次）
# ============================================================
@st.cache_resource
def init_system():
    """初始化 Graph 和知识库。"""
    from src.agents.graph import build_graph

    demo = os.getenv("DEMO_MODE", "").strip().lower() in ("1", "true", "yes", "on", "mock", "offline")
    if not demo:
        from src.tools.rag_tool import ensure_knowledge_base_ready
        ensure_knowledge_base_ready()
    graph = build_graph()
    return graph


@st.cache_resource
def get_session_history():
    """全局对话历史（跨 Streamlit session）。"""
    return []


# ============================================================
# 侧边栏 — 运行日志
# ============================================================
def render_sidebar():
    """渲染左侧边栏：系统状态 + 运行日志。"""
    with st.sidebar:
        st.markdown("## 🤖 GlowLink Agent")
        st.markdown("—— 出海社媒获客矩阵 Demo ——")
        st.divider()

        st.markdown("### 📊 系统状态")
        st.markdown("- **LLM**: DeepSeek Chat")
        st.markdown("- **RAG**: BM25 + 向量 + Reranker")
        st.markdown("- **工具**: @tool + MCP")
        st.markdown("- **模式**: Supervisor 路由")

        st.divider()

        st.markdown("### 📋 运行日志")
        log_container = st.container(height=400)
        with log_container:
            if "run_logs" not in st.session_state:
                st.session_state.run_logs = []
            for log in st.session_state.run_logs:
                timestamp = log.get("time", "")
                msg_type = log.get("type", "info")
                content = log.get("content", "")

                if msg_type == "supervisor":
                    st.info(f"🔄 {content}")
                elif msg_type == "agent":
                    st.success(f"🤖 {content}")
                elif msg_type == "tool":
                    st.warning(f"🔧 {content}")
                elif msg_type == "error":
                    st.error(f"❌ {content}")
                else:
                    st.text(f"  {content}")

        if st.button("🗑️ 清空日志", use_container_width=True):
            st.session_state.run_logs = []
            st.rerun()


def add_log(msg_type: str, content: str):
    """添加一条运行日志。"""
    if "run_logs" not in st.session_state:
        st.session_state.run_logs = []
    st.session_state.run_logs.append({
        "time": datetime.now().strftime("%H:%M:%S"),
        "type": msg_type,
        "content": content,
    })


# ============================================================
# 对话历史管理
# ============================================================
def init_chat_history():
    """初始化对话历史。"""
    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []
    if "graph_messages" not in st.session_state:
        st.session_state.graph_messages = []


def add_chat_message(role: str, content: str):
    """添加一条对话消息。"""
    st.session_state.chat_history.append({
        "role": role,
        "content": content,
        "time": datetime.now().strftime("%H:%M:%S"),
    })


# ============================================================
# 主界面
# ============================================================
def render_main():
    """渲染主界面：对话历史 + 输入框 + 链路追踪。"""
    st.markdown("## 💬 GlowLink 多 Agent 协作系统")

    # 对话历史
    chat_area = st.container()
    with chat_area:
        for msg in st.session_state.chat_history:
            if msg["role"] == "user":
                with st.chat_message("user"):
                    st.markdown(msg["content"])
            else:
                with st.chat_message("assistant"):
                    st.markdown(msg["content"])

    # 输入框
    col1, col2 = st.columns([6, 1])
    with col1:
        user_input = st.chat_input("请输入您的问题...")
    with col2:
        show_trace = st.checkbox("链路追踪", value=True)

    if user_input:
        process_user_input(user_input, show_trace)


def process_user_input(user_input: str, show_trace: bool):
    """处理用户输入，调用 Graph 并渲染结果。

    Args:
        user_input: 用户输入的文本
        show_trace: 是否显示链路追踪
    """
    # 显示用户消息
    add_chat_message("user", user_input)
    with st.chat_message("user"):
        st.markdown(user_input)

    # 调用 Graph
    add_log("info", f"用户输入: {user_input[:50]}...")
    with st.spinner("Agent 思考中..."):
        try:
            graph = init_system()
            from src.agents.state import AgentState

            # 构建状态（含历史消息，支持多轮对话）
            history_messages = st.session_state.graph_messages
            current_messages = history_messages + [HumanMessage(content=user_input)]

            state: AgentState = {
                "messages": current_messages,
                "current_agent": "supervisor",
                "intermediate_steps": [],
                "cross_agent_memory": {},
            }

            result = graph.invoke(state, config={"recursion_limit": 15})

            # 提取结果
            steps = result.get("intermediate_steps", [])
            final_msgs = result.get("messages", [])
            last_ai = [m for m in final_msgs if isinstance(m, AIMessage)]
            output = last_ai[-1].content if last_ai else "（系统未生成回复）"

            # 更新 graph_messages 用于下一轮
            st.session_state.graph_messages.append(HumanMessage(content=user_input))
            st.session_state.graph_messages.append(AIMessage(content=output))

            # 记录日志
            for step in steps:
                node = step.get("node", "?")
                action = step.get("action", "")
                tool_calls = step.get("tool_calls", [])

                if node == "Supervisor":
                    add_log("supervisor", f"{action}")
                elif node in ("ContentAgent", "SocialAgent", "SalesAgent"):
                    tool_info = f"（调用: {', '.join(tool_calls)}）" if tool_calls else ""
                    add_log("agent", f"{node}: {action} {tool_info}")
                elif node == "Clarify":
                    add_log("info", f"追问: {action}")

            for step in steps:
                for tc in step.get("tool_calls", []):
                    add_log("tool", tc)

            # 显示回复
            add_chat_message("assistant", output)
            with st.chat_message("assistant"):
                st.markdown(output)

            # 链路追踪（可折叠）
            if show_trace:
                with st.expander("🔍 链路追踪（点击展开）", expanded=False):
                    trace_data = {
                        "用户输入": user_input,
                        "执行轨迹": [
                            {
                                "节点": s.get("node"),
                                "动作": s.get("action"),
                                "工具调用": s.get("tool_calls", []),
                                "输出长度": s.get("output_len"),
                                "总工具调用数": s.get("total_tool_calls"),
                            }
                            for s in steps
                        ],
                        "跨Agent记忆": result.get("cross_agent_memory", {}),
                        "消息总数": len(result.get("messages", [])),
                    }
                    st.json(trace_data)

        except Exception as e:
            error_msg = f"系统错误: {e}\n\n{traceback.format_exc()}"
            add_log("error", str(e)[:200])
            add_chat_message("assistant", f"❌ 出错了：{e}")
            with st.chat_message("assistant"):
                st.error(f"❌ 系统错误: {e}")
            if show_trace:
                with st.expander("🔍 错误详情"):
                    st.code(error_msg)


# ============================================================
# 预设快捷问题
# ============================================================
def render_quick_actions():
    """渲染快捷操作按钮。"""
    st.divider()
    st.markdown("### ⚡ 快捷测试")

    presets = [
        ("📝 写推文", "帮我写一条推特长文，介绍GlowLink的功能"),
        ("💰 问价格", "我叫张三，你们产品多少钱？我想买"),
        ("🔍 问试用", "试用期多久？需要绑卡吗？"),
        ("📊 问趋势", "帮我搜一下2026年SaaS出海的行业趋势"),
        ("💬 回复评论", "这个评论怎么回复：'你们产品太贵了，竞品才$29'"),
    ]

    cols = st.columns(len(presets))
    for i, (label, question) in enumerate(presets):
        with cols[i]:
            if st.button(label, key=f"preset_{i}", use_container_width=True):
                show_trace = st.session_state.get("show_trace_checkbox", True)
                process_user_input(question, show_trace)
                st.rerun()


# ============================================================
# 主入口
# ============================================================
def main():
    init_chat_history()
    render_sidebar()

    # 标题区
    st.markdown("""
    <style>
    .main-title {
        font-size: 1.8rem;
        font-weight: 600;
        margin-bottom: 0.5rem;
    }
    .sub-title {
        color: #666;
        font-size: 0.9rem;
        margin-bottom: 1rem;
    }
    </style>
    """, unsafe_allow_html=True)

    render_main()

    # 快捷操作
    if st.session_state.chat_history:
        render_quick_actions()

    # 页脚
    st.divider()
    st.caption("GlowLink Agent Demo | Supervisor + ContentAgent + SocialAgent + SalesAgent | 阶段五")


if __name__ == "__main__":
    main()
