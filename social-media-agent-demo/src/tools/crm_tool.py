"""CRM 客户管理工具 — 用 @tool 装饰器实现，模拟客户信息录入

技术说明：
  - 使用 Python 全局字典模拟 CRM 数据库（生产环境替换为 PostgreSQL）
  - 仅 SalesAgent 可调用，实现工具权限隔离
  - 面试展示点：save_to_crm 走 @tool（进程内函数装饰），
    search_web 走 MCP（跨进程标准协议），对比两种工具调用方式

使用方式：
    from src.tools.crm_tool import save_to_crm
    result = save_to_crm.invoke({"name": "张三", "requirement": "想购买基础版"})
"""

from typing import Optional

from langchain_core.tools import tool


# ============================================================
# 模拟 CRM 数据库（全局字典）
# ============================================================
_crm_db: dict[int, dict] = {}
_next_id: int = 1


def get_crm_records() -> list[dict]:
    """获取所有 CRM 记录（用于验证）。"""
    return list(_crm_db.values())


def clear_crm() -> None:
    """清空 CRM 数据库（用于测试）。"""
    global _next_id
    _crm_db.clear()
    _next_id = 1


@tool
def save_to_crm(
    name: str,
    requirement: str,
    lead_level: str = "WARM",
    contact: str = "",
) -> str:
    """将销售线索保存到 CRM 系统，录入客户信息和需求。

    当 SalesAgent 识别到有转化潜力的客户线索时（特别是 HOT 线索），
    必须调用此工具将客户信息录入 CRM。WARM 线索也建议录入以便后续跟进。

    Args:
        name: 客户姓名或公司名称
        requirement: 客户需求描述，例如 "想购买企业版"、"咨询定价"
        lead_level: 线索等级，可选 HOT/WARM/COLD，默认 WARM
        contact: 联系方式（微信/WhatsApp/邮箱），可选

    Returns:
        保存结果确认信息
    """
    global _next_id

    print(f"[Tool] Tool called: save_to_crm — name={name}, level={lead_level}, requirement={requirement[:50]}")

    record = {
        "id": _next_id,
        "name": name,
        "requirement": requirement,
        "lead_level": lead_level.upper(),
        "contact": contact,
    }
    _crm_db[_next_id] = record
    _next_id += 1

    result = (
        f"✅ CRM 录入成功！\n"
        f"   客户编号: #{record['id']}\n"
        f"   客户姓名: {name}\n"
        f"   线索等级: {lead_level.upper()}\n"
        f"   需求: {requirement[:100]}\n"
        f"   （生产环境中将自动分配销售顾问跟进）"
    )

    print(f"[Tool] save_to_crm 完成 — 当前 CRM 共 {len(_crm_db)} 条记录")
    return result
