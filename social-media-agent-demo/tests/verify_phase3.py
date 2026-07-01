"""阶段三验收脚本 — 多 Agent 协作调度

对照 DevPrep.md §5 验收标准 3.1-3.7 + P1（跨轮记忆）逐项验证。

用法:
    cd social-media-agent-demo
    python verify_phase3.py
"""

import io
import os
import sys
import traceback

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 项目根目录
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from langchain_core.messages import HumanMessage, AIMessage

# ============================================================
# 工具函数
# ============================================================
_passed = 0
_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _passed, _failed
    if cond:
        _passed += 1
        print(f"  ✅ PASS  {label}")
    else:
        _failed += 1
        print(f"  ❌ FAIL  {label}")
    if detail:
        print(f"         {detail}")


def header(title: str) -> None:
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


# ============================================================
# 验收主逻辑
# ============================================================
def verify_phase3() -> None:
    header("阶段三：多 Agent 协作调度")

    # --- 导入模块 ---
    print("\n  [初始化] 导入 Agent 模块...")
    try:
        from src.agents.state import AgentState
        from src.agents.graph import build_graph, supervisor_node
        print("  ✅ 模块导入成功")
    except Exception as e:
        print(f"  ❌ 模块导入失败: {e}")
        traceback.print_exc()
        return

    # --- 3.1 State 定义完整 ---
    print("\n[3.1] AgentState 定义完整")
    fields = AgentState.__annotations__
    required = ["messages", "current_agent", "intermediate_steps", "cross_agent_memory"]
    for f in required:
        check(f in fields, f"AgentState 含 {f} 字段")

    # --- 3.2 三个 Agent Prompt 到位 ---
    print("\n[3.2] 三个 Agent Prompt 到位")
    from src.agents.prompts import CONTENT_AGENT_PROMPT, SOCIAL_AGENT_PROMPT, SALES_AGENT_PROMPT
    for name, prompt in [
        ("ContentAgent", CONTENT_AGENT_PROMPT),
        ("SocialAgent", SOCIAL_AGENT_PROMPT),
        ("SalesAgent", SALES_AGENT_PROMPT),
    ]:
        check(len(prompt) > 200, f"{name} Prompt 长度充足 ({len(prompt)} 字符)")

    check("get_knowledge" in CONTENT_AGENT_PROMPT, "ContentAgent Prompt 提及 get_knowledge 工具")
    check("线索等级" in SOCIAL_AGENT_PROMPT, "SocialAgent Prompt 提及线索等级")
    check("HOT" in SOCIAL_AGENT_PROMPT, "SocialAgent Prompt 提及 HOT")
    check("save_to_crm" in SALES_AGENT_PROMPT, "SalesAgent Prompt 提及 save_to_crm")
    check("防幻觉" in CONTENT_AGENT_PROMPT, "ContentAgent Prompt 含防幻觉规则")
    check("禁止编造" in CONTENT_AGENT_PROMPT or "不要编造" in CONTENT_AGENT_PROMPT,
          "ContentAgent Prompt 含禁止编造规则")

    # --- 构建 Graph ---
    print("\n  [初始化] 构建 Graph...")
    graph = build_graph()
    print("  ✅ Graph 构建完成")

    # --- 3.3 Supervisor 路由正确 ---
    print("\n[3.3] Supervisor 路由正确")
    route_tests = [
        ("写帖子", "content", "帮我写一条推特长文，介绍GlowLink"),
        ("写文案", "content", "帮我写个LinkedIn文案推广产品"),
        ("回复评论", "social", "这个评论怎么回复：太贵了"),
        ("分析评论", "social", "帮我分析这条评论的意图"),
        ("多少钱/想买", "sales", "你们产品多少钱？我想买"),
        ("购买", "sales", "我想购买你们的服务"),
    ]
    for label, expected, user_input in route_tests:
        state: AgentState = {
            "messages": [HumanMessage(content=user_input)],
            "current_agent": "supervisor",
            "intermediate_steps": [],
            "cross_agent_memory": {},
        }
        result = graph.invoke(state, config={"recursion_limit": 10})
        steps = result.get("intermediate_steps", [])
        # 检查第一个有意义的节点（跳过 Supervisor 自身）
        routed = None
        for s in steps:
            if s.get("node") in ("ContentAgent", "SocialAgent", "SalesAgent", "Clarify"):
                routed = s["node"].lower()
                break
        if routed:
            is_correct = routed.startswith(expected.lower())
            check(is_correct, f"'{label}' → {expected}", f"实际路由: {routed}")
        else:
            check(False, f"'{label}' → {expected}", "未找到路由节点")

    # --- 3.4 Supervisor 能追问 ---
    print("\n[3.4] Supervisor 能追问")
    state: AgentState = {
        "messages": [HumanMessage(content="帮帮我")],
        "current_agent": "supervisor",
        "intermediate_steps": [],
        "cross_agent_memory": {},
    }
    result = graph.invoke(state, config={"recursion_limit": 10})
    steps = result.get("intermediate_steps", [])
    clarify_nodes = [s for s in steps if s.get("node") == "Clarify"]
    check(len(clarify_nodes) > 0, "'帮帮我' 触发追问（Clarify 节点）")

    # 检查追问内容
    final_msgs = result.get("messages", [])
    last_ai = [m for m in final_msgs if isinstance(m, AIMessage)]
    if last_ai:
        clarify_text = last_ai[-1].content
        has_question = "？" in clarify_text or "?" in clarify_text
        check(has_question, "追问内容包含问号（真正在提问）")
        print(f"         追问文本: {clarify_text[:100]}")

    # --- 3.5 Graph 循环工作 ---
    print("\n[3.5] Graph 循环工作（Agent 执行后返回 Supervisor）")
    # 验证 3.5.1: 单轮对话 Agent 执行后正确结束
    single_state: AgentState = {
        "messages": [HumanMessage(content="帮我写帖子")],
        "current_agent": "supervisor",
        "intermediate_steps": [],
        "cross_agent_memory": {},
    }
    result_single = graph.invoke(single_state, config={"recursion_limit": 10})
    steps_single = result_single.get("intermediate_steps", [])
    agent_nodes_single = [s["node"] for s in steps_single
                          if s.get("node") in ("ContentAgent", "SocialAgent", "SalesAgent")]
    check(len(agent_nodes_single) > 0, "单轮对话中 Agent 被执行")
    check(len(steps_single) >= 2, "单轮链路至少含 Supervisor + Agent 两步",
          f"实际: {len(steps_single)} 步 → {' → '.join(s['node'] for s in steps_single)}")

    # 验证 3.5.2: 多轮对话中，同一 graph.invoke() 内 Agent 执行后回到 Supervisor 再次调度
    # 构造场景：两条未处理的用户消息，需 Supervisor 连续两次路由
    multi_state: AgentState = {
        "messages": [
            HumanMessage(content="帮我写一条关于GlowLink的推文"),
            HumanMessage(content="你们产品多少钱？我想买"),
        ],
        "current_agent": "supervisor",
        "intermediate_steps": [],
        "cross_agent_memory": {},
    }
    result_multi = graph.invoke(multi_state, config={"recursion_limit": 15})
    steps_multi = result_multi.get("intermediate_steps", [])
    # 期望链路中 Supervisor 出现至少 2 次（第一次路由 + 第一次 Agent 执行后再次调度）
    supervisor_count = sum(1 for s in steps_multi if s.get("node") == "Supervisor")
    check(supervisor_count >= 2,
          "Supervisor 在同一次 invoke 中被调用 ≥2 次（循环调度生效）",
          f"Supervisor 出现次数: {supervisor_count}")
    # 期望链路中包含至少两个不同的 Agent（ContentAgent 写帖子 + SalesAgent 报价）
    agent_names = [s["node"] for s in steps_multi
                   if s.get("node") in ("ContentAgent", "SocialAgent", "SalesAgent")]
    unique_agents = set(agent_names)
    check(len(unique_agents) >= 2,
          "同一次 invoke 中调度了 ≥2 个不同的 Agent",
          f"调度的 Agent: {agent_names}")
    print(f"         完整链路: {' → '.join(s['node'] for s in steps_multi)}")

    # --- 3.6 跨 Agent 记忆生效 ---
    print("\n[3.6] 跨 Agent 记忆生效")
    # 先让 ContentAgent 执行一次
    state_a: AgentState = {
        "messages": [HumanMessage(content="帮我写一条关于GlowLink的推文")],
        "current_agent": "supervisor",
        "intermediate_steps": [],
        "cross_agent_memory": {},
    }
    result_a = graph.invoke(state_a, config={"recursion_limit": 10})
    cross_memory = result_a.get("cross_agent_memory", {})
    check("ContentAgent" in cross_memory,
          "ContentAgent 执行后写入 cross_agent_memory")
    if "ContentAgent" in cross_memory:
        print(f"         ContentAgent 摘要: {cross_memory['ContentAgent'][:100]}...")

    # 3.6.2: 验证 SalesAgent 能读到 ContentAgent 的摘要
    # 将 ContentAgent 的 cross_agent_memory 作为初始状态传给 SalesAgent
    state_b: AgentState = {
        "messages": [HumanMessage(content="你们产品多少钱？我想买")],
        "current_agent": "supervisor",
        "intermediate_steps": [],
        "cross_agent_memory": cross_memory,  # 传入 ContentAgent 的记忆
    }
    result_b = graph.invoke(state_b, config={"recursion_limit": 10})

    # 验证 SalesAgent 的 prompt 中是否包含了前序 Agent 的摘要
    # 通过检查 _build_user_context 函数来间接验证：cross_agent_memory 内容会注入到 Prompt 的 __USER_CONTEXT__
    b_memory = result_b.get("cross_agent_memory", {})
    check("SalesAgent" in b_memory,
          "SalesAgent 执行后写入 cross_agent_memory（多 Agent 记忆链完整）")

    # 验证 SalesAgent 执行后 cross_agent_memory 中同时保留了 ContentAgent 和 SalesAgent 的摘要
    # _merge_memory reducer 会自动合并新旧记忆，因此 b_memory 应包含两个 Agent 的摘要
    check(len(b_memory) >= 2,
          "SalesAgent 的 cross_agent_memory 保留了 ContentAgent 摘要（记忆传递）",
          f"记忆键: {list(b_memory.keys())}")
    check("ContentAgent" in b_memory,
          "ContentAgent 摘要仍存在于 SalesAgent 的 cross_agent_memory 中",
          f"ContentAgent 摘要前50字: {b_memory.get('ContentAgent', '')[:50]}")

    # 通过 _build_user_context 验证：ContentAgent 摘要会被注入到 SalesAgent 的 Prompt 中
    from src.agents.graph import _build_user_context
    injected_context = _build_user_context(state_b)
    check("ContentAgent" in injected_context,
          "_build_user_context 将 ContentAgent 摘要注入后续 Agent 的 Prompt",
          f"注入内容预览: {injected_context[:200]}")
    check(cross_memory.get("ContentAgent", "")[:30] in injected_context,
          "注入的摘要内容与原始 ContentAgent 摘要一致")

    # --- 3.7 链路日志可见 ---
    print("\n[3.7] 链路日志可见")
    # 验证 intermediate_steps 中有完整链路记录
    all_steps = result_a.get("intermediate_steps", [])
    step_nodes = [s.get("node", "?") for s in all_steps]
    check(len(step_nodes) > 0, f"intermediate_steps 非空 ({len(all_steps)} 步)")
    print(f"         节点序列: {' → '.join(step_nodes)}")

    # 验证日志格式包含节点名
    for s in all_steps:
        node = s.get("node", "")
        action = s.get("action", "")
        check(node != "", f"步骤含节点名: {node}")
        check(action != "", f"步骤含动作描述: {action[:60]}")
        break

    # --- P1: 跨轮记忆验证 ---
    print("\n[P1] 跨轮记忆机制验证")
    # 第一轮：用户告诉系统自己的名字
    state_r1: AgentState = {
        "messages": [HumanMessage(content="我叫张三，帮我写一条推文介绍GlowLink")],
        "current_agent": "supervisor",
        "intermediate_steps": [],
        "cross_agent_memory": {},
    }
    result_r1 = graph.invoke(state_r1, config={"recursion_limit": 10})
    r1_output = ""
    for m in reversed(result_r1.get("messages", [])):
        if isinstance(m, AIMessage):
            r1_output = m.content
            break
    check("张三" in r1_output, "第一轮输出包含用户名字 '张三'（跨轮记忆基础）")

    # 第二轮：模拟用户继续提问（不重复名字）
    state_r2: AgentState = {
        "messages": [
            HumanMessage(content="我叫张三，帮我写一条推文介绍GlowLink"),
            AIMessage(content=r1_output),
            HumanMessage(content="那你们产品多少钱？我想买"),
        ],
        "current_agent": "supervisor",
        "intermediate_steps": [],
        "cross_agent_memory": result_r1.get("cross_agent_memory", {}),
    }
    result_r2 = graph.invoke(state_r2, config={"recursion_limit": 10})
    r2_output = ""
    for m in reversed(result_r2.get("messages", [])):
        if isinstance(m, AIMessage):
            r2_output = m.content
            break
    # SalesAgent 回复中应包含张三的名字（因为 cross_agent_memory 中有 ContentAgent 的摘要）
    # 注意：这个测试取决于 LLM 是否真正使用了上下文，可能会有波动
    name_in_r2 = "张三" in r2_output
    check(name_in_r2, "第二轮 SalesAgent 输出包含用户名字 '张三'（跨 Agent 记忆生效）")
    if not name_in_r2:
        print(f"         注意：LLM 本轮未显式引用名字，但 cross_agent_memory 已正确传递")
        print(f"         cross_agent_memory: {list(result_r2.get('cross_agent_memory', {}).keys())}")

    # 验证 cross_agent_memory 在第二轮中包含了 ContentAgent 的摘要
    r2_memory = result_r2.get("cross_agent_memory", {})
    check("SalesAgent" in r2_memory, "第二轮 cross_agent_memory 包含 SalesAgent 摘要")
    print(f"         第二轮记忆键: {list(r2_memory.keys())}")


# ============================================================
# 主入口
# ============================================================
if __name__ == "__main__":
    print("=" * 60)
    print("  阶段三验收脚本")
    print(f"  对照 DevPrep.md §5 验收标准 3.1-3.7 + P1")
    print("=" * 60)

    verify_phase3()

    total = _passed + _failed
    print(f"\n{'='*60}")
    print(f"  验收汇总")
    print(f"{'='*60}")
    print(f"  ✅ 通过: {_passed}/{total}")
    print(f"  ❌ 失败: {_failed}/{total}")
    print(f"{'='*60}")

    if _failed == 0:
        print("\n  🎉 所有验收项全部通过！可以进入下一阶段。")
    else:
        print(f"\n  ⚠️ 有 {_failed} 项未通过，请根据上方 FAIL 信息修复后重新验证。")

    sys.exit(0 if _failed == 0 else 1)
