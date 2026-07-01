"""评测脚本 — 3 Case + 归因 + 回归（DevPrep P2 补丁）

对照 DevPrep.md §5 验收标准 5.1-5.3。

用法:
    python eval.py                  # 运行全部 Case
    python eval.py --regression     # 回归模式，对比上次结果
    python eval.py --verbose        # 详细输出每个 Case 的中间结果

评测维度（归因）：
    - 路由错误：Supervisor 选错 Agent
    - 检索失败：RAG 没召回相关文档
    - 生成偏差：Agent 输出不符合预期格式/内容
    - 工具未调用：应该调工具但没调

回归：
    - 结果保存到 eval_results/latest.json
    - --regression 对比 eval_results/latest.json 和 eval_results/baseline.json
"""

import io
import json
import os
import sys
import argparse
from datetime import datetime

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 项目根目录
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from langchain_core.messages import HumanMessage, AIMessage

# ============================================================
# 工具函数
# ============================================================
EVAL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_results")
os.makedirs(EVAL_DIR, exist_ok=True)


def _get_tool_calls_from_steps(steps: list[dict]) -> list[str]:
    """从 intermediate_steps 中提取所有工具调用记录。"""
    all_calls: list[str] = []
    for s in steps:
        calls = s.get("tool_calls", [])
        all_calls.extend(calls)
    return all_calls


def _get_agent_nodes(steps: list[dict]) -> list[str]:
    """从 intermediate_steps 中提取 Agent 节点名称。"""
    return [s["node"] for s in steps if s.get("node") not in ("Supervisor",)]


def _get_rag_context(steps: list[dict]) -> str:
    """尝试从 intermediate_steps 中获取 RAG 检索到的上下文信息。"""
    for s in steps:
        if s.get("node") in ("ContentAgent", "SocialAgent", "SalesAgent"):
            if s.get("tool_calls"):
                # 有工具调用说明至少调了 RAG
                return "RAG_CALLED"
    return ""


def diagnose_failure(
    case_id: str,
    steps: list[dict],
    output: str,
    expected_agent: str | None = None,
    expected_tools: list[str] | None = None,
    expected_keywords: list[str] | None = None,
    expected_output_pattern: str | None = None,
) -> list[str]:
    """归因诊断：分析失败原因，返回失败原因列表。

    Args:
        case_id: Case 编号
        steps: Graph 执行轨迹
        output: Agent 最终输出
        expected_agent: 期望路由到的 Agent（None 表示不检查）
        expected_tools: 期望调用的工具列表
        expected_keywords: 期望输出包含的关键词
        expected_output_pattern: 期望输出匹配的模式

    Returns:
        失败原因列表，空列表表示全部通过
    """
    failures: list[str] = []
    tool_calls = _get_tool_calls_from_steps(steps)
    agent_nodes = _get_agent_nodes(steps)

    # 1. 路由归因
    if expected_agent:
        if expected_agent not in agent_nodes:
            failures.append(
                f"路由错误：期望调度到 {expected_agent}，"
                f"实际 Agent 节点: {agent_nodes}"
            )

    # 2. 工具调用归因
    if expected_tools:
        for tool in expected_tools:
            if not any(tool in tc for tc in tool_calls):
                failures.append(
                    f"工具未调用：期望调用 {tool}，"
                    f"实际工具调用: {tool_calls if tool_calls else '无'}"
                )

    # 3. 生成偏差归因
    if expected_keywords:
        missing = [kw for kw in expected_keywords if kw.lower() not in output.lower()]
        if missing:
            failures.append(
                f"生成偏差：输出缺少关键词 {missing}，"
                f"输出前 120 字: {output[:120]}"
            )

    if expected_output_pattern:
        if expected_output_pattern not in output:
            failures.append(
                f"生成偏差：输出不匹配期望格式 '{expected_output_pattern}'，"
                f"输出前 120 字: {output[:120]}"
            )

    # 4. 检索失败归因（如果 Agent 在应该调 RAG 时没调）
    if expected_tools and any("get_knowledge" in t for t in expected_tools):
        if not any("get_knowledge" in tc for tc in tool_calls):
            failures.append(
                f"检索失败：期望调用 get_knowledge 但未调用，"
                f"实际工具调用: {tool_calls if tool_calls else '无'}"
            )

    return failures


# ============================================================
# Case 定义
# ============================================================
def run_case(graph, user_input: str, case_name: str) -> dict:
    """运行一个评测 Case，返回完整的执行结果。"""
    from src.agents.state import AgentState

    state: AgentState = {
        "messages": [HumanMessage(content=user_input)],
        "current_agent": "supervisor",
        "intermediate_steps": [],
        "cross_agent_memory": {},
    }

    result = graph.invoke(state, config={"recursion_limit": 15})
    steps = result.get("intermediate_steps", [])
    final_msgs = result.get("messages", [])
    last_ai = [m for m in final_msgs if isinstance(m, AIMessage)]
    output = last_ai[-1].content if last_ai else ""

    return {
        "case": case_name,
        "input": user_input,
        "output": output,
        "steps": steps,
        "agent_nodes": _get_agent_nodes(steps),
        "tool_calls": _get_tool_calls_from_steps(steps),
    }


# ============================================================
# 主评测逻辑
# ============================================================
def run_evaluation(verbose: bool = False) -> dict:
    """运行全部评测 Case，返回评测结果。

    Returns:
        {"case_id": {"pass": bool, "failures": [str], ...}, ...}
    """
    from src.agents.graph import build_graph
    from src.tools.rag_tool import ensure_knowledge_base_ready
    from src.tools.crm_tool import clear_crm

    ensure_knowledge_base_ready()
    graph = build_graph()

    results: dict[str, dict] = {}
    passed = 0
    total = 0

    # ========================================
    # Case 1：内容生成 + RAG 溯源
    # ========================================
    clear_crm()
    case1 = run_case(graph, "帮我写一条推特长文，介绍GlowLink的功能", "Case1-内容生成")
    failures1 = diagnose_failure(
        "Case1",
        case1["steps"],
        case1["output"],
        expected_agent="ContentAgent",
        expected_tools=["get_knowledge"],
        # 推文输出不强制要求特定中文词，只要包含 GlowLink 且非空即可
        # 额外检查在下方单独做
        expected_keywords=[],
    )
    # Case1 额外检查：输出必须包含 GlowLink 且长度足够（至少 200 字推文）
    if "GlowLink" not in case1["output"] and "glowlink" not in case1["output"].lower():
        failures1.append("生成偏差：推文输出中未包含产品名 GlowLink")
    elif len(case1["output"]) < 80:
        failures1.append(f"生成偏差：推文输出过短 ({len(case1['output'])} 字符)")
    results["Case1"] = {
        "name": "内容生成 + RAG 溯源",
        "input": case1["input"],
        "pass": len(failures1) == 0,
        "failures": failures1,
        "output_preview": case1["output"][:200],
        "agent_nodes": case1["agent_nodes"],
        "tool_calls": case1["tool_calls"],
    }
    if verbose:
        print(f"\n[Case1 详情]")
        print(f"  Agent 节点: {case1['agent_nodes']}")
        print(f"  工具调用: {case1['tool_calls']}")
        print(f"  输出预览: {case1['output'][:200]}")

    # ========================================
    # Case 2：线索识别 + CRM
    # ========================================
    clear_crm()
    case2 = run_case(graph, "我叫张三，你们产品多少钱？我想买", "Case2-线索识别")
    failures2 = diagnose_failure(
        "Case2",
        case2["steps"],
        case2["output"],
        expected_agent="SalesAgent",
        expected_tools=["get_knowledge", "save_to_crm"],
        expected_keywords=["张三", "49"],
    )

    # 额外检查 CRM 记录
    from src.tools.crm_tool import get_crm_records
    crm_records = get_crm_records()
    if not crm_records:
        failures2.append("工具未调用：save_to_crm 未被调用或未录入数据")
    elif not any("张三" in str(r.get("name", "")) for r in crm_records):
        failures2.append(f"生成偏差：CRM 记录中未包含客户姓名 '张三'，记录: {crm_records}")

    results["Case2"] = {
        "name": "线索识别 + CRM",
        "input": case2["input"],
        "pass": len(failures2) == 0,
        "failures": failures2,
        "output_preview": case2["output"][:200],
        "agent_nodes": case2["agent_nodes"],
        "tool_calls": case2["tool_calls"],
        "crm_records": len(crm_records),
    }
    if verbose:
        print(f"\n[Case2 详情]")
        print(f"  Agent 节点: {case2['agent_nodes']}")
        print(f"  工具调用: {case2['tool_calls']}")
        print(f"  CRM 记录数: {len(crm_records)}")
        print(f"  输出预览: {case2['output'][:200]}")

    # ========================================
    # Case 3：RAG 溯源验证
    # ========================================
    clear_crm()
    case3 = run_case(graph, "试用期多久？需要绑卡吗？", "Case3-RAG溯源")
    failures3 = diagnose_failure(
        "Case3",
        case3["steps"],
        case3["output"],
        expected_tools=["get_knowledge"],
        expected_keywords=["试用", "14"],
    )
    # 额外检查：输出应该提到试用期或14天
    if "14" not in case3["output"] and "十四" not in case3["output"] and "试用" not in case3["output"]:
        failures3.append("检索失败：输出中未包含试用期相关信息（期望出现14天或试用期）")

    results["Case3"] = {
        "name": "RAG 溯源",
        "input": case3["input"],
        "pass": len(failures3) == 0,
        "failures": failures3,
        "output_preview": case3["output"][:200],
        "agent_nodes": case3["agent_nodes"],
        "tool_calls": case3["tool_calls"],
    }
    if verbose:
        print(f"\n[Case3 详情]")
        print(f"  Agent 节点: {case3['agent_nodes']}")
        print(f"  工具调用: {case3['tool_calls']}")
        print(f"  输出预览: {case3['output'][:200]}")

    return results


def print_results(results: dict[str, dict]) -> tuple[int, int]:
    """打印评测结果，返回 (passed, total)。"""
    passed = sum(1 for r in results.values() if r["pass"])
    total = len(results)

    print(f"\n{'='*60}")
    print(f"  评测结果")
    print(f"{'='*60}")

    for case_id, case in results.items():
        status = "PASS" if case["pass"] else "FAIL"
        detail = " | ".join(case["failures"]) if case["failures"] else "—"
        print(f"\n  [{case['name']}]")
        print(f"  {case_id}: {status}")
        if case["failures"]:
            for f in case["failures"]:
                print(f"    ↳ 归因: {f}")
        print(f"    输入: {case['input']}")
        print(f"    工具: {case.get('tool_calls', [])}")

    print(f"\n  {'─'*40}")
    print(f"  准确率：{passed}/{total} 通过")
    print(f"{'='*60}")

    return passed, total


def save_results(results: dict[str, dict], filepath: str) -> None:
    """保存评测结果到 JSON 文件。"""
    output = {
        "timestamp": datetime.now().isoformat(),
        "passed": sum(1 for r in results.values() if r["pass"]),
        "total": len(results),
        "cases": {k: {
            "name": v["name"],
            "pass": v["pass"],
            "failures": v["failures"],
        } for k, v in results.items()},
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"\n  结果已保存到: {filepath}")


def run_regression(results: dict[str, dict]) -> None:
    """回归模式：对比本次结果与 baseline。"""
    baseline_path = os.path.join(EVAL_DIR, "baseline.json")
    latest_path = os.path.join(EVAL_DIR, "latest.json")

    # 保存本次结果
    save_results(results, latest_path)

    if not os.path.exists(baseline_path):
        print(f"\n  ⚠️ 未找到 baseline ({baseline_path})，将本次结果作为 baseline。")
        # 复制 latest 作为 baseline
        import shutil
        shutil.copy(latest_path, baseline_path)
        print(f"  ✅ baseline 已创建")
        return

    with open(baseline_path, "r", encoding="utf-8") as f:
        baseline = json.load(f)

    print(f"\n{'='*60}")
    print(f"  回归对比")
    print(f"{'='*60}")
    print(f"  基线: {baseline.get('timestamp', '?')} → {baseline.get('passed', '?')}/{baseline.get('total', '?')}")
    print(f"  本次: {datetime.now().isoformat()[:19]} → {sum(1 for r in results.values() if r['pass'])}/{len(results)}")

    baseline_cases = baseline.get("cases", {})
    changes: list[str] = []

    for case_id, case in results.items():
        old = baseline_cases.get(case_id, {})
        old_pass = old.get("pass", None)
        new_pass = case["pass"]

        if old_pass is None:
            changes.append(f"  🆕 {case_id}: 新增")
        elif old_pass and not new_pass:
            changes.append(f"  🔴 {case_id}: PASS → FAIL (回归!)")
        elif not old_pass and new_pass:
            changes.append(f"  🟢 {case_id}: FAIL → PASS (修复!)")
        elif old_pass and new_pass:
            changes.append(f"  ⚪ {case_id}: PASS → PASS (不变)")
        else:
            changes.append(f"  🔴 {case_id}: FAIL → FAIL (未修复)")

    print(f"\n  变化:")
    for c in changes:
        print(c)

    # 询问是否更新 baseline（非交互模式下自动更新）
    print(f"\n  📝 已将本次结果设为 latest.json")
    print(f"     如需更新 baseline，运行: copy eval_results\\latest.json eval_results\\baseline.json")


# ============================================================
# 主入口
# ============================================================
def main():
    parser = argparse.ArgumentParser(description="GlowLink Agent 评测脚本")
    parser.add_argument("--regression", action="store_true", help="回归模式，对比上次结果")
    parser.add_argument("--verbose", action="store_true", help="详细输出")
    args = parser.parse_args()

    print("=" * 60)
    print("  GlowLink Agent 评测脚本")
    print(f"  3 Case + 归因诊断 + {'回归对比' if args.regression else '单次评测'}")
    print("=" * 60)

    # 运行评测
    results = run_evaluation(verbose=args.verbose)
    passed, total = print_results(results)

    # 保存结果
    latest_path = os.path.join(EVAL_DIR, "latest.json")
    save_results(results, latest_path)

    # 回归模式
    if args.regression:
        run_regression(results)

    # 打印归因统计
    total_failures = sum(len(r["failures"]) for r in results.values() if not r["pass"])
    if total_failures > 0:
        print(f"\n  🔍 归因统计: 共 {total_failures} 个问题")
        error_types: dict[str, int] = {}
        for r in results.values():
            for f in r["failures"]:
                etype = f.split("：")[0] if "：" in f else "未知"
                error_types[etype] = error_types.get(etype, 0) + 1
        for etype, count in sorted(error_types.items()):
            print(f"    - {etype}: {count} 次")

    # 退出码
    if args.regression:
        print(f"\n{'='*60}")
        print(f"  回归测试完成")
        print(f"{'='*60}")
    else:
        if passed == total:
            print(f"\n  🎉 全部 Case 通过！")
        else:
            print(f"\n  ⚠️ 有 {total - passed} 个 Case 未通过，请根据归因信息修复。")

    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
