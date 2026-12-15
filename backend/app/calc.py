"""计算引擎与校验：全部金额四位小数，ct↔g 换算统一 g 基准"""
import json
from decimal import ROUND_HALF_UP, Decimal
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from . import models

CT_IN_G = 0.2
LOSS_MIN, LOSS_MAX = 1.13, 1.18
WEIGHT_TOLERANCE_G = 0.05  # 容差，可配置


def r4(x) -> float:
    return float(Decimal(str(x or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def ct2g(ct) -> float:
    return r4((ct or 0) * CT_IN_G)


def loss_factor_ok(f) -> bool:
    return f is None or LOSS_MIN <= float(f) <= LOSS_MAX


def side_eff_ct(ss: "models.SideStone") -> float:
    """副石有效重量(ct)：B 实际值优先"""
    return float(ss.actual_weight_ct if ss.actual_weight_ct is not None else ss.weight_ct)


def side_weight_g(ss) -> float:
    return ct2g(side_eff_ct(ss))


def unit_price_cost(price, unit, weight_ct, weight_g) -> float:
    """按计价单位算金额；unit: ct/g/件"""
    if price is None:
        return 0.0
    unit = unit or "ct"
    if unit == "ct":
        return r4(float(price) * float(weight_ct))
    if unit == "g":
        return r4(float(price) * float(weight_g))
    return r4(float(price))  # 件：一口价


def main_stone_cost(ms) -> float:
    if ms.source != "purchased" or ms.purchase_price is None:
        return 0.0
    return unit_price_cost(ms.purchase_price, ms.purchase_unit,
                           float(ms.weight_g) / CT_IN_G, float(ms.weight_g))


def main_stone_sale(ms) -> float:
    if ms.sale_price is None or ms.source == "customer":
        return 0.0
    return unit_price_cost(ms.sale_price, ms.sale_unit,
                           float(ms.weight_g) / CT_IN_G, float(ms.weight_g))


def side_stone_cost(ss) -> float:
    if ss.source != "purchased" or ss.purchase_price is None:
        return 0.0
    ct, g = side_eff_ct(ss), side_weight_g(ss)
    return unit_price_cost(ss.purchase_price, ss.purchase_unit, ct, g)


def side_stone_sale(ss) -> float:
    if ss.sale_price is None:
        return 0.0
    return unit_price_cost(ss.sale_price, ss.sale_unit, side_eff_ct(ss), side_weight_g(ss))


def gold_value(item) -> float:
    """金值：仅我方供金计价，成本=收费同一金额"""
    if item.gold_source != "ours" or not item.gold_price or not item.gold_used_g:
        return 0.0
    return r4(float(item.gold_price) * float(item.gold_used_g))


def fee_lines(item) -> list[dict]:
    if item.fee_lines and item.fee_lines.lines:
        return json.loads(item.fee_lines.lines)
    return []


def fees_total(item) -> float:
    return r4(sum(float(l.get("amount", 0)) for l in fee_lines(item)))


def item_cost(item) -> float:
    """件成本 = 自购主石 + 自购副石(按B确认重量) + 工厂总费用"""
    c = float(item.factory_fee or 0)
    c += sum(main_stone_cost(ms) for ms in item.main_stones)
    c += sum(side_stone_cost(ss) for ss in item.side_stones)
    if item.gold_source == "ours":
        c += gold_value(item)  # 我方金料成本=金值
    return r4(c)


def item_receivable(item) -> float:
    """客户应收 = 金值 + 每颗石出货价 + 展示工费分项（成本不可见）"""
    v = gold_value(item)
    v += sum(main_stone_sale(ms) for ms in item.main_stones)
    v += sum(side_stone_sale(ss) for ss in item.side_stones)
    v += fees_total(item)
    return r4(v)


def item_profit(item) -> float:
    return r4(item_receivable(item) - item_cost(item))


def weight_check(item) -> dict | None:
    """副石重量核对：总重-金重-主石重 vs 副石有效重量合计(g)。差值正=退石,负=补石"""
    if not item.total_weight:
        return None
    expected = float(item.total_weight) - float(item.gold_used_g or 0) - float(item.main_stone_weight_g or 0)
    actual = sum(side_weight_g(ss) for ss in item.side_stones)
    diff = r4(expected - actual)
    if abs(diff) <= WEIGHT_TOLERANCE_G:
        return None
    return {"expected_g": r4(expected), "recorded_g": r4(actual), "diff_g": diff,
            "direction": "退石" if diff > 0 else "补石",
            "tolerance_g": WEIGHT_TOLERANCE_G,
            "message": f"副石重量差 {diff:+.4f}g（应为 {expected:.4f}g，记录 {actual:.4f}g），"
                       "请与用户A人工确认后手工录入最新重量。"}


def price_check(stone, sale_price, sale_unit) -> str | None:
    """出货价<采购价 → 提醒(不阻断)。仅有采购价的石参与"""
    if sale_price is None or stone.purchase_price is None or stone.source != "purchased":
        return None
    if float(sale_price) < float(stone.purchase_price):
        return (f"出货单价 {sale_price} 低于采购单价 {stone.purchase_price}"
                f"（单位 {sale_unit}），请确认。")
    return None


def item_view(item) -> dict:
    """件的全量视图（含计算结果）"""
    return {
        "id": item.id, "name": item.name, "serial_no": item.serial_no,
        "is_repair": item.serial_no is None,
        "status": item.status,
        "customer": item.customer.name, "customer_id": item.customer_id,
        "collaborator": item.collaborator.name, "collaborator_id": item.collaborator_id,
        "collaborator_type": item.collaborator.type,
        "net_weight": r4(item.net_weight), "loss_factor": r4(item.loss_factor),
        "loss_factor_ok": loss_factor_ok(item.loss_factor),
        "gold_source": item.gold_source,
        "factory_fee": r4(item.factory_fee),
        "total_weight": r4(item.total_weight),
        "gold_used_g": r4(item.gold_used_g), "gold_price": r4(item.gold_price),
        "gold_value": gold_value(item),
        "main_stone_weight_g": r4(item.main_stone_weight_g),
        "main_stones": [{
            "id": ms.id, "type_name": ms.type_name, "weight_g": r4(ms.weight_g),
            "count": ms.count, "source": ms.source,
            "purchase_price": r4(ms.purchase_price), "purchase_unit": ms.purchase_unit,
            "sale_price": r4(ms.sale_price), "sale_unit": ms.sale_unit,
            "show_on_bill": ms.show_on_bill, "note": ms.note,
            "cost": main_stone_cost(ms), "sale": main_stone_sale(ms),
        } for ms in item.main_stones],
        "side_stones": [{
            "id": ss.id, "main_stone_id": ss.main_stone_id, "type_name": ss.type_name,
            "weight_ct": r4(ss.weight_ct), "actual_weight_ct": r4(ss.actual_weight_ct),
            "eff_weight_ct": r4(side_eff_ct(ss)), "weight_g": side_weight_g(ss),
            "count": ss.count, "source": ss.source,
            "purchase_price": r4(ss.purchase_price), "purchase_unit": ss.purchase_unit,
            "sale_price": r4(ss.sale_price), "sale_unit": ss.sale_unit,
            "show_on_bill": ss.show_on_bill, "note": ss.note,
            "cost": side_stone_cost(ss), "sale": side_stone_sale(ss),
        } for ss in item.side_stones],
        "fee_lines": fee_lines(item), "fees_total": fees_total(item),
        "cost": item_cost(item), "receivable": item_receivable(item),
        "profit": item_profit(item),
        "weight_check": weight_check(item),
        "settled": item.settled_at is not None,
        "settled_at": str(item.settled_at) if item.settled_at else None,
        "snapshot": json.loads(item.snapshot) if item.snapshot else None,
        "images": [img.path for img in item.images],
        "created_at": str(item.created_at),
    }


def customer_prepay_balance(db: Session, customer_id: int) -> float:
    q = db.scalar(select(func.coalesce(func.sum(models.PrepayLedger.delta_amount), 0))
                  .where(models.PrepayLedger.customer_id == customer_id))
    return r4(q)


def customer_gold_balance(db: Session, customer_id: int) -> float:
    q = db.scalar(select(func.coalesce(func.sum(models.GoldLedger.delta_g), 0))
                  .where(models.GoldLedger.customer_id == customer_id))
    return r4(q)
