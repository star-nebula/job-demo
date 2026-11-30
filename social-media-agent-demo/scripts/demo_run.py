"""离线演示脚本：三轮回放 GlowLink 多 Agent 链路（无需 Key / 网络）。

用法:
    set DEMO_MODE=1
    python scripts/demo_run.py

会依次发送「内容生产 → 社媒运营 → 销售转化」三条消息，跑真实的
Supervisor→Agent LangGraph 编排（LLM 与工具由 Mock 提供），把每轮的路由、
Agent、输出打印出来，并写一份 transcript 到 demo/media/transcript.md。

退出码 0 表示三轮全部成功产出。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("DEMO_MODE", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from langchain_core.messages import AIMessage, HumanMessage  # noqa: E402

TURNS = [
    "我叫Mike，是做3C出海品牌的，帮我写一条LinkedIn帖子介绍GlowLink，突出它能帮我们这种小团队提效",
    "我的LinkedIn帖子下面收到一条评论：\"We're a DTC brand selling on Amazon, does GlowLink support automated replies in Spanish? Also curious about pricing.\" 帮我分析这条评论并生成回复",
    "刚才那位问西班牙语和价格的客户给我发了私信：\"Hi Carlos here, skincare brand with 5 Instagram accounts, the $49/month plan looks good, can we start the free trial? Do we need a credit card?\" 帮我回复并登记线索",
]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from src.agents.graph import build_graph

    graph = build_graph()
    history: list = []
    lines: list[str] = ["# GlowLink 多 Agent 离线演示 transcript\n"]
    ok = 0

    for i, text in enumerate(TURNS, 1):
        print("=" * 60)
        print(f"[轮次 {i}] 用户: {text[:60]}...")
        state = {
            "messages": history + [HumanMessage(content=text)],
            "current_agent": "supervisor",
            "intermediate_steps": [],
            "cross_agent_memory": {},
        }
        result = graph.invoke(state, config={"recursion_limit": 15})
        steps = result.get("intermediate_steps", [])
        msgs = result.get("messages", [])
        ai = [m for m in msgs if isinstance(m, AIMessage)]
        output = ai[-1].content if ai else ""

        route = next((s.get("action") for s in steps if s.get("node") == "Supervisor"), "?")
        agent = next((s.get("node") for s in steps if s.get("node", "").endswith("Agent")), "?")
        print(f"  Supervisor: {route}")
        print(f"  Agent: {agent}")
        print(f"  输出({len(output)} 字符): {output[:80]}...")

        history.append(HumanMessage(content=text))
        history.append(AIMessage(content=output))

        lines.append(f"\n## 轮次 {i}\n")
        lines.append(f"**用户**：{text}\n")
        lines.append(f"**路由**：{route} → **{agent}**\n")
        lines.append(f"**回复**：\n\n{output}\n")

        if output and output != "（系统未生成回复）":
            ok += 1

    out_dir = ROOT / "demo" / "media"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "transcript.md").write_text("\n".join(lines), encoding="utf-8")

    print("=" * 60)
    print(f"DEMO OK {ok}/{len(TURNS)} 轮成功；transcript 已写入 demo/media/transcript.md")
    return 0 if ok == len(TURNS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
