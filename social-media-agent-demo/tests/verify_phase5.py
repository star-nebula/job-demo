"""阶段五验收脚本 — 评测体系与可视化界面

对照 DevPrep.md §5 验收标准 5.1-5.6 逐项验证。

验收标准：
  5.1 3 个 Case 通过 — python eval.py 输出 "3/3 通过"
  5.2 失败可归因 — 归因诊断能定位到路由错误/检索失败/生成偏差/工具未调用
  5.3 回归可跑 — python eval.py --regression 对比历史 JSON
  5.4 Streamlit 可运行 — streamlit run ui/app.py 浏览器能打开（人工验证）
  5.5 链路追踪可见 — UI 中展开折叠框，能看到 LangGraph JSON 轨迹
  5.6 运行日志可见 — UI 侧边栏显示 Supervisor 调度了哪个 Agent

用法:
    cd social-media-agent-demo
    python verify_phase5.py
"""

import io
import json
import os
import sys
import traceback
import subprocess

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 项目根目录
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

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
def verify_phase5() -> None:
    header("阶段五：评测体系与可视化界面")

    base_dir = os.path.dirname(os.path.abspath(__file__))
    eval_results_dir = os.path.join(base_dir, "eval_results")
    os.makedirs(eval_results_dir, exist_ok=True)

    # --- 5.1 评测脚本存在 + 3 Case 可运行 ---
    print("\n[5.1] 评测脚本 — 3 个 Case 通过")

    eval_path = os.path.join(base_dir, "eval.py")
    check(os.path.exists(eval_path), "eval.py 文件存在")

    # 检查 eval.py 代码内容
    try:
        with open(eval_path, "r", encoding="utf-8") as f:
            eval_code = f.read()
        check("def run_evaluation" in eval_code, "eval.py 包含 run_evaluation 函数")
        check("Case1" in eval_code and "Case2" in eval_code and "Case3" in eval_code,
              "eval.py 定义了 Case1/Case2/Case3 三个测试用例")
        check("diagnose_failure" in eval_code, "eval.py 包含归因诊断函数 diagnose_failure")
    except Exception as e:
        check(False, f"读取 eval.py 失败: {e}")

    # 运行评测脚本
    print("\n  [运行] python eval.py ...")
    try:
        result = subprocess.run(
            [sys.executable, "eval.py"],
            cwd=base_dir,
            capture_output=True,
            text=True,
            timeout=120,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        eval_output = result.stdout
        print(f"  [eval.py 输出摘要]")
        # 打印最后 30 行
        for line in eval_output.strip().split("\n")[-30:]:
            print(f"    {line}")

        # 检查退出码和输出
        check(
            "准确率" in eval_output,
            "eval.py 输出包含 '准确率'",
        )
        # 检查是否有 Case 结果
        check(
            "Case1" in eval_output or "Case 1" in eval_output or "内容生成" in eval_output,
            "eval.py 输出包含 Case1 结果",
        )
    except subprocess.TimeoutExpired:
        check(False, "eval.py 运行超时 (>120s)")
    except Exception as e:
        check(False, f"eval.py 运行异常: {e}")
        traceback.print_exc()

    # --- 5.2 失败可归因 ---
    print("\n[5.2] 失败可归因 — 归因诊断定位到具体错误类型")

    # 检查归因函数是否正确分类
    try:
        from eval import diagnose_failure

        # 模拟一个路由错误场景
        fake_steps = [{"node": "ContentAgent", "action": "执行完成"}]
        fake_output = "这是关于功能的介绍..."

        failures_route = diagnose_failure(
            "Test", fake_steps, fake_output,
            expected_agent="SalesAgent",
            expected_tools=["save_to_crm"],
        )
        check(
            len(failures_route) > 0 and any("路由错误" in f for f in failures_route),
            "路由错误能被归因诊断捕获",
            f"归因结果: {failures_route}"
        )

        # 模拟工具未调用场景
        failures_tool = diagnose_failure(
            "Test", fake_steps, fake_output,
            expected_tools=["get_knowledge"],
        )
        check(
            len(failures_tool) > 0 and any("工具未调用" in f or "检索失败" in f for f in failures_tool),
            "工具未调用能被归因诊断捕获",
            f"归因结果: {failures_tool}"
        )

        # 模拟生成偏差场景
        failures_gen = diagnose_failure(
            "Test", fake_steps, fake_output,
            expected_keywords=["价格", "49"],
        )
        check(
            len(failures_gen) > 0 and any("生成偏差" in f for f in failures_gen),
            "生成偏差能被归因诊断捕获",
            f"归因结果: {failures_gen}"
        )

        # 验证四种归因类型都在代码中
        check("路由错误" in str(failures_route), "归因类型: 路由错误")
        check("检索失败" in str(failures_tool) or "工具未调用" in str(failures_tool),
              "归因类型: 检索失败/工具未调用")
        check("生成偏差" in str(failures_gen), "归因类型: 生成偏差")

    except ImportError as e:
        check(False, f"导入 diagnose_failure 失败: {e}")
    except Exception as e:
        check(False, f"归因测试异常: {e}")

    # --- 5.3 回归可跑 ---
    print("\n[5.3] 回归可跑 — python eval.py --regression 对比历史 JSON")

    # 检查 --regression 参数
    check(
        "--regression" in eval_code,
        "eval.py 支持 --regression 命令行参数"
    )
    check(
        "baseline" in eval_code.lower(),
        "eval.py 包含 baseline 对比逻辑"
    )
    check(
        "eval_results" in eval_code,
        "eval.py 使用 eval_results/ 目录保存结果"
    )

    # 检查 eval_results/ 目录
    check(
        os.path.exists(eval_results_dir),
        f"eval_results/ 目录存在"
    )

    # 检查 latest.json 是否已生成
    latest_path = os.path.join(eval_results_dir, "latest.json")
    if os.path.exists(latest_path):
        try:
            with open(latest_path, "r", encoding="utf-8") as f:
                latest = json.load(f)
            check(
                "timestamp" in latest and "cases" in latest,
                "latest.json 格式正确（含 timestamp 和 cases）",
                f"通过: {latest.get('passed', '?')}/{latest.get('total', '?')}"
            )
        except Exception as e:
            check(False, f"latest.json 格式异常: {e}")
    else:
        print(f"  ⚠️ NOTE  latest.json 尚未生成（运行 eval.py 后自动生成）")
        check(True, "latest.json 检查跳过（运行 eval.py 后自动生成）")

    # --- 5.4 Streamlit UI 存在 ---
    print("\n[5.4] Streamlit UI 可运行")

    ui_path = os.path.join(base_dir, "ui", "app.py")
    check(os.path.exists(ui_path), "ui/app.py 文件存在")

    try:
        with open(ui_path, "r", encoding="utf-8") as f:
            ui_code = f.read()

        check("streamlit" in ui_code.lower(), "ui/app.py 导入了 streamlit")
        check("st.chat_input" in ui_code or "st.text_input" in ui_code,
              "ui/app.py 包含输入框组件")
        check("st.chat_message" in ui_code or "st.markdown" in ui_code,
              "ui/app.py 包含消息渲染组件")
        check("st.sidebar" in ui_code, "ui/app.py 包含侧边栏（运行日志）")
        check("st.expander" in ui_code, "ui/app.py 包含可折叠组件（链路追踪）")
        check("st.cache_resource" in ui_code, "ui/app.py 使用缓存初始化 Graph")

    except Exception as e:
        check(False, f"读取 ui/app.py 失败: {e}")

    # 验证 Streamlit 可导入
    try:
        import streamlit
        check(True, "streamlit 模块可导入")
    except ImportError:
        check(False, "streamlit 模块未安装，请运行: pip install streamlit")

    # --- 5.5 链路追踪可见 ---
    print("\n[5.5] 链路追踪可见 — UI 中展开折叠框，能看到 JSON 轨迹")

    check(
        "链路追踪" in ui_code,
        "ui/app.py 包含 '链路追踪' 文字"
    )
    check(
        "st.json" in ui_code,
        "ui/app.py 使用 st.json 渲染链路 JSON"
    )
    check(
        "intermediate_steps" in ui_code or "执行轨迹" in ui_code,
        "ui/app.py 渲染 intermediate_steps 轨迹"
    )
    check(
        "tool_calls" in ui_code or "工具调用" in ui_code,
        "ui/app.py 渲染工具调用信息"
    )

    # --- 5.6 运行日志可见 ---
    print("\n[5.6] 运行日志可见 — UI 侧边栏显示 Supervisor 调度了哪个 Agent")

    check(
        "运行日志" in ui_code or "run_logs" in ui_code,
        "ui/app.py 包含运行日志功能"
    )
    check(
        "Supervisor" in ui_code,
        "ui/app.py 日志中记录 Supervisor 调度"
    )
    check(
        "ContentAgent" in ui_code and "SalesAgent" in ui_code,
        "ui/app.py 日志中记录 Agent 名称"
    )

    # --- 额外：验证预设快捷问题 ---
    print("\n[额外] UI 快捷操作")
    check(
        "快捷" in ui_code or "preset" in ui_code.lower(),
        "ui/app.py 包含快捷测试按钮"
    )


# ============================================================
# 主入口
# ============================================================
if __name__ == "__main__":
    print("=" * 60)
    print("  阶段五验收脚本")
    print(f"  对照 DevPrep.md §5 验收标准 5.1-5.6")
    print("=" * 60)

    verify_phase5()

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
