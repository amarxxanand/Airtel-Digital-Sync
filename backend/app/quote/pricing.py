"""Pure pricing math (no DB). See docs/ADVISOR_RULES.md section 7."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

GST_RATE = 0.18


def rupees(value: float | Decimal) -> int:
    """Integer rupees, rounded half-up (2.5 -> 3)."""
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def discount_pct(contract_months: int) -> float:
    if contract_months >= 24:
        return 0.10
    if contract_months >= 12:
        return 0.05
    return 0.0


@dataclass(frozen=True)
class Totals:
    monthly_subtotal: int
    discount_pct: float
    discount: int
    monthly_after_discount: int
    monthly_gst: int
    monthly_total: int
    one_time_subtotal: int
    one_time_gst: int
    one_time_total: int
    first_bill: int
    total_contract_value: int


def compute_totals(monthly_subtotal: int, one_time_subtotal: int, contract_months: int) -> Totals:
    pct = discount_pct(contract_months)
    disc = rupees(Decimal(monthly_subtotal) * Decimal(str(pct)))
    after = monthly_subtotal - disc
    m_gst = rupees(Decimal(after) * Decimal(str(GST_RATE)))
    m_total = after + m_gst
    o_gst = rupees(Decimal(one_time_subtotal) * Decimal(str(GST_RATE)))
    o_total = one_time_subtotal + o_gst
    return Totals(
        monthly_subtotal=monthly_subtotal, discount_pct=pct, discount=disc, monthly_after_discount=after,
        monthly_gst=m_gst, monthly_total=m_total, one_time_subtotal=one_time_subtotal, one_time_gst=o_gst,
        one_time_total=o_total, first_bill=m_total + o_total,
        total_contract_value=m_total * contract_months + o_total,
    )
