"""Pure pricing math."""

from __future__ import annotations

from app.quote.pricing import compute_totals, discount_pct, rupees
from app.quote.service import price_cart
from app.schemas.common import BusinessProfile, CartLine

PROF = BusinessProfile(business_type="CA firm", city="Pune", employee_count=12, num_sites=1, has_gstin=True)


def test_rounding_half_up():
    assert rupees(2.5) == 3 and rupees(134.75) == 135 and rupees(460.8) == 461 and rupees(0.49) == 0


def test_discount_tiers():
    assert discount_pct(1) == 0 and discount_pct(11) == 0
    assert discount_pct(12) == 0.05 and discount_pct(23) == 0.05
    assert discount_pct(24) == 0.10 and discount_pct(36) == 0.10


def test_totals():
    t = compute_totals(2695, 4000, 12)
    assert (t.discount, t.monthly_after_discount, t.monthly_gst, t.monthly_total) == (135, 2560, 461, 3021)
    assert (t.one_time_gst, t.one_time_total, t.first_bill) == (720, 4720, 7741)
    assert t.total_contract_value == 3021 * 12 + 4720


def test_price_cart_lines_and_setup():
    q = price_cart(PROF, [CartLine(product_id="P02"), CartLine(product_id="P16", quantity=12),
                          CartLine(product_id="P09")])
    assert q.quote_id == "PREVIEW" and q.valid
    assert q.monthly_subtotal_inr == 1499 + 125 * 12 + 499
    assert q.one_time_subtotal_inr == 1500  # setup separate, x qty
    assert q.contract_months == 12 and q.discount_pct == 0.05
    assert q.install_eta_days == 5
    assert str(q.valid_until) == "2026-07-30"  # business_today() + 15


def test_duplicate_lines_merged_and_quantity_multiplies():
    q = price_cart(PROF, [CartLine(product_id="P07", quantity=2), CartLine(product_id="p07", quantity=1)])
    assert len(q.lines) == 1 and q.lines[0].quantity == 3 and q.monthly_subtotal_inr == 897
    assert q.contract_months == 1 and q.discount_inr == 0


def test_contract_too_short_bumped_with_warning():
    q = price_cart(PROF, [CartLine(product_id="P02"), CartLine(product_id="P21")], contract_months=12)
    assert q.contract_months == 24 and q.min_contract_months_required == 24 and q.discount_pct == 0.10
    w = [i for i in q.issues if i.code == "CONTRACT_TOO_SHORT"]
    assert w and w[0].severity == "warning" and w[0].product_id == "P21" and q.valid


def test_longer_contract_respected():
    q = price_cart(PROF, [CartLine(product_id="P01")], contract_months=24)
    assert q.contract_months == 24 and q.discount_pct == 0.10


def test_invalid_cart_flags():
    q = price_cart(BusinessProfile(city="Patna", has_gstin=False), [CartLine(product_id="P09"),
                                                                     CartLine(product_id="P99")])
    assert not q.valid
    assert {"REQUIRES_BASE", "UNKNOWN_PRODUCT"} <= {i.code for i in q.issues}
    assert [ln.product_id for ln in q.lines] == ["P09"]
    assert not price_cart(PROF, []).valid
