"""Pure pricing math (no DB). See docs/ADVISOR_RULES.md section 7.

Every price stays inside the catalogue band [price_min, price_max]:
  list price          = middle of the band (historical deals sat at 48% of the band on average)
  12-23 month plan    = a quarter of the way into the band
  24+ month plan      = the band floor (price_min), never lower
The contract "discount" is the gap between the list price and the term price, so its
percentage depends on the cart instead of being a flat 5% / 10%.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

GST_RATE = 0.18

# contract months threshold -> position in the catalogue band (0 = price_min, 1 = price_max)
LIST_POSITION = 0.5
TERM_POSITIONS = ((24, 0.0), (12, 0.25))


def rupees(value: float | Decimal) -> int:
    """Integer rupees, rounded half-up (2.5 -> 3)."""
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def band_position(contract_months: int) -> float:
    for months, pos in TERM_POSITIONS:
        if contract_months >= months:
            return pos
    return LIST_POSITION


def band_price(price_min: int, price_max: int, position: float) -> int:
    return rupees(Decimal(price_min) + (Decimal(price_max) - Decimal(price_min)) * Decimal(str(position)))


def list_unit_price(price_min: int, price_max: int) -> int:
    return band_price(price_min, price_max, LIST_POSITION)


def term_unit_price(price_min: int, price_max: int, contract_months: int) -> int:
    return band_price(price_min, price_max, band_position(contract_months))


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


def compute_totals(monthly_subtotal: int, one_time_subtotal: int, contract_months: int,
                   monthly_after_discount: int | None = None) -> Totals:
    """monthly_subtotal = list prices x qty; monthly_after_discount = term prices x qty (defaults to no discount)."""
    after = monthly_subtotal if monthly_after_discount is None else monthly_after_discount
    disc = monthly_subtotal - after
    pct = round(disc / monthly_subtotal, 4) if monthly_subtotal else 0.0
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
