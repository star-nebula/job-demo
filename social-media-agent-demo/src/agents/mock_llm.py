"""离线确定性 Mock LLM —— 供无 Key、无网络的演示使用。

真实运行时用 DeepSeek（ChatOpenAI）。演示模式下把 LLM 换成本文件里的
MockChatModel，它不联网、不读 Key，按对话内容给出**确定性**的回复：

  - Supervisor 调用：根据最后一条用户输入的关键词，返回路由 JSON
  - 三个专家 Agent 调用：按 Agent 角色返回预置的成品文案 / 分析 / 销售话术

目的：让整条 Supervisor→Agent 链路（含多轮、跨 Agent 记忆）在离线状态下
可点通、可复现、时长稳定，用于录制演示。

用法：设置环境变量 DEMO_MODE=1 后，graph.py 会自动切换到本 Mock。
"""
from __future__ import annotations

import json
import re
from typing import Any, List, Optional

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult


# ============================================================
# 预置回复文案（确定性，不含真实个人信息）
# ============================================================
_CONTENT_REPLY = """**给 Mike 的 LinkedIn 帖子（可直接发布）**

> 🚀 小团队做出海，最怕的不是没流量，而是流量来了接不住。
> GlowLink 把「内容生产 → 社媒排期 → 评论/私信转化」塞进一个控制台：
> 3 条产品卖点自动生成一周帖子，评论和私信统一收件箱一键回复，
> 高意向客户自动打标签、进 CRM。我们一个 3 人小团队，把每周内容运营
> 从 12 小时压到 2 小时。免费试用 14 天，不用绑卡。👇

**要点说明**
- 开头用痛点钩子，贴合小团队场景
- 卖点聚焦「省时」而非堆功能，符合出海 DTC 决策逻辑
- 结尾给明确 CTA：14 天免费试用、不绑卡
- 建议配图：GlowLink 控制台截图 + 「12h → 2h」对比图

（本演示为离线 Mock 输出，接真实 DeepSeek Key 后此处为模型实时生成）"""

_SOCIAL_REPLY = """**评论意图分析**

- 评论：「We're a DTC brand selling on Amazon, does GlowLink support automated replies in Spanish? Also curious about pricing.」
- 意图判定：**高意向**（同时问「多语言支持」与「价格」，典型购买前调研）
- 关键顾虑：①西班牙语自动回复是否支持 ②定价是否匹配 DTC 小团队
- 线索等级：**A（高）** — 建议 24 小时内跟进

**建议回复**

> Hi there! 👋 Great question — yes, GlowLink supports automated replies in
> Spanish (plus 12 other languages), and you can route Spanish comments to a
> dedicated queue. For DTC brands on Amazon, our Starter plan is $49/month
> (unlimited seats, 3 social accounts) and there's a 14-day free trial with no
> card required. Want me to DM you a 10-min walkthrough? 😊

**下一步动作**
1. 回复后把该客户登记进 CRM，标签「DTC / 西语需求 / A 级」
2. 2 天内若未回应，发一条带案例的私信跟进

（本演示为离线 Mock 输出，接真实 DeepSeek Key 后此处为模型实时生成）"""

_SALES_REPLY = """**客户：Carlos（Mexico City，护肤品牌，5 个 Instagram 账号）**

**需求确认**
- 已认可 $49/月 Starter 方案，想开免费试用
- 关键疑问：是否需要绑定信用卡

**回复话术**

> Hi Carlos! Great to hear from you 🙌 Yes — the $49/month Starter plan covers
> your 5 Instagram accounts (you can connect up to 10 on Starter), and the
> 14-day free trial requires **no credit card**. You just sign up, connect one
> account, and we'll walk you through onboarding in Spanish. When the trial
> ends you can upgrade in one click — no auto-charge until you decide. Shall I
> send your onboarding link now?

**CRM 动作**
- ✅ 已调用 save_to_crm 登记线索：Carlos / Mexico City / 护肤 DTC / 5×IG
- 线索等级：A（明确要试用、明确价格接受）
- 跟进计划：发送 onboarding 链接 → 第 3 天回访 → 试用第 10 天确认升级

（本演示为离线 Mock 输出，接真实 DeepSeek Key 后此处为模型实时生成）"""


def _last_user_text(messages: List[BaseMessage]) -> str:
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            return m.content if isinstance(m.content, str) else str(m.content)
    return ""


def _route(user_text: str) -> dict:
    """按关键词做确定性路由，模拟 Supervisor 的 JSON 决策。"""
    t = user_text.lower()
    if any(k in user_text for k in ["谢谢", "再见", "好的", "拜拜", "thanks", "thank you"]):
        return {"next_agent": "finish", "reason": "用户表示对话结束"}
    # 评论分析/回复优先：即使评论里提到价格，也应交给社媒运营先分析意图
    if any(k in user_text for k in ["评论", "分析评论", "回复评论", "意图", "comment"]):
        return {"next_agent": "social", "reason": "用户要分析/回复评论，转社媒运营"}
    # sales：价格/购买/试用/私信/线索
    if any(k in user_text for k in ["多少钱", "价格", "买", "试用", "私信", "报价", "线索", "pricing", "trial", "plan", "$"]):
        return {"next_agent": "sales", "reason": "用户问价格/购买/试用，转销售"}
    if any(k in user_text for k in ["帖子", "推文", "写", "文案", "内容", "趋势", "介绍", "post", "linkedin"]):
        return {"next_agent": "content", "reason": "用户要写内容，转内容创作"}
    return {"next_agent": "clarify", "reason": "意图不明确"}


class MockChatModel(BaseChatModel):
    """离线确定性 ChatModel。"""

    @property
    def _llm_type(self) -> str:
        return "glowlink-mock"

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> ChatResult:
        system_text = ""
        for m in messages:
            if isinstance(m, SystemMessage):
                system_text = m.content if isinstance(m.content, str) else str(m.content)
                break

        # 1) Supervisor：返回路由 JSON
        if "调度中心" in system_text or "Supervisor" in system_text:
            user_text = _last_user_text(messages)
            decision = _route(user_text)
            content = json.dumps(decision, ensure_ascii=False)
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content=content))])

        # 2) 专家 Agent：按角色返回预置成品
        if "内容创作专家" in system_text:
            content = _CONTENT_REPLY
        elif "社媒运营专家" in system_text:
            content = _SOCIAL_REPLY
        elif "销售转化专家" in system_text:
            content = _SALES_REPLY
        else:
            content = "（Mock LLM：无法识别角色，返回占位回复）"

        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=content))])


def get_mock_llm() -> MockChatModel:
    return MockChatModel()
