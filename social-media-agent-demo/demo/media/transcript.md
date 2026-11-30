# GlowLink 多 Agent 离线演示 transcript


## 轮次 1

**用户**：我叫Mike，是做3C出海品牌的，帮我写一条LinkedIn帖子介绍GlowLink，突出它能帮我们这种小团队提效

**路由**：路由到 content → **ContentAgent**

**回复**：

**给 Mike 的 LinkedIn 帖子（可直接发布）**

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

（本演示为离线 Mock 输出，接真实 DeepSeek Key 后此处为模型实时生成）


## 轮次 2

**用户**：我的LinkedIn帖子下面收到一条评论："We're a DTC brand selling on Amazon, does GlowLink support automated replies in Spanish? Also curious about pricing." 帮我分析这条评论并生成回复

**路由**：路由到 social → **SocialAgent**

**回复**：

**评论意图分析**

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

（本演示为离线 Mock 输出，接真实 DeepSeek Key 后此处为模型实时生成）


## 轮次 3

**用户**：刚才那位问西班牙语和价格的客户给我发了私信："Hi Carlos here, skincare brand with 5 Instagram accounts, the $49/month plan looks good, can we start the free trial? Do we need a credit card?" 帮我回复并登记线索

**路由**：路由到 sales → **SalesAgent**

**回复**：

**客户：Carlos（Mexico City，护肤品牌，5 个 Instagram 账号）**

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

（本演示为离线 Mock 输出，接真实 DeepSeek Key 后此处为模型实时生成）
