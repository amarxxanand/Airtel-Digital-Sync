"""Pure pricing math."""

from __future__ import annotations

import pytest

from app.catalogue.recommender import recommend
from app.core.data import products
from app.quote.pricing import band_position, compute_totals, list_unit_price, rupees, term_unit_price
from app.quote.service import price_cart
from app.schemas.common import BusinessProfile, CartLine

PROF = BusinessProfile(business_type="CA firm", city="Pune", employee_count=12, num_sites=1, has_gstin=True)


def test_rounding_half_up():
    assert rupees(2.5) == 3 and rupees(134.75) == 135 and rupees(460.8) == 461 and rupees(0.49) == 0


def test_band_positions():
    assert band_position(1) == 0.5 and band_position(11) == 0.5
    assert band_position(12) == 0.25 and band_position(23) == 0.25
    assert band_position(24) == 0.0 and band_position(36) == 0.0


@pytest.mark.parametrize("months", [1, 3, 6, 12, 24, 36])
def test_every_term_price_stays_inside_the_catalogue_band(months):
    for p in products().values():
        price = term_unit_price(p.price_min_inr, p.price_max_inr, months)
        assert p.price_min_inr <= price <= p.price_max_inr, (p.product_id, months, price)
        if months >= 24:
            assert price == p.price_min_inr


def test_list_price_is_band_middle():
    p01, p16 = products()["P01"], products()["P16"]
    assert list_unit_price(p01.price_min_inr, p01.price_max_inr) == 1099
    assert list_unit_price(p16.price_min_inr, p16.price_max_inr) == 138  # 137.5 rounds half-up


def test_totals():
    t = compute_totals(2695, 4000, 12, 2560)
    assert (t.discount, t.monthly_after_discount, t.monthly_gst, t.monthly_total) == (135, 2560, 461, 3021)
    assert t.discount_pct == round(135 / 2695, 4)
    assert (t.one_time_gst, t.one_time_total, t.first_bill) == (720, 4720, 7741)
    assert t.total_contract_value == 3021 * 12 + 4720
    assert compute_totals(1000, 0, 1).discount == 0  # no term price given -> no discount


def test_price_cart_lines_and_setup():
    q = price_cart(PROF, [CartLine(product_id="P02"), CartLine(product_id="P16", quantity=12),
                          CartLine(product_id="P09")])
    assert q.quote_id == "PREVIEW" and q.valid
    assert q.monthly_subtotal_inr == 1649 + 138 * 12 + 549  # list prices
    assert q.monthly_after_discount_inr == 1574 + 131 * 12 + 524  # 12-month prices
    assert q.one_time_subtotal_inr == 1500  # setup separate, x qty
    assert q.contract_months == 12 and 0 < q.discount_pct < 0.1
    assert q.install_eta_days == 5
    assert str(q.valid_until) == "2026-07-30"  # business_today() + 15


def test_term_options_list_every_allowed_contract():
    q = price_cart(PROF, [CartLine(product_id="P01")])
    assert [(o.months, o.monthly_after_discount_inr) for o in q.term_options] == [(12, 1049), (24, 999)]
    assert q.term_options[-1].discount_pct == round(100 / 1099, 4)


def test_duplicate_lines_merged_and_quantity_multiplies():
    q = price_cart(PROF, [CartLine(product_id="P07", quantity=2), CartLine(product_id="p07", quantity=1)])
    assert len(q.lines) == 1 and q.lines[0].quantity == 3 and q.monthly_subtotal_inr == 349 * 3
    assert q.contract_months == 1 and q.discount_inr == 0
    assert [o.months for o in q.term_options] == [1, 3, 6, 12, 24]


def test_contract_too_short_bumped_with_warning():
    q = price_cart(PROF, [CartLine(product_id="P02"), CartLine(product_id="P21")], contract_months=12)
    assert q.contract_months == 24 and q.min_contract_months_required == 24
    assert q.monthly_after_discount_inr == 1499 + 1999  # catalogue floor
    w = [i for i in q.issues if i.code == "CONTRACT_TOO_SHORT"]
    assert w and w[0].severity == "warning" and w[0].product_id == "P21" and q.valid


def test_longer_contract_respected():
    q = price_cart(PROF, [CartLine(product_id="P01")], contract_months=24)
    assert q.contract_months == 24 and q.monthly_after_discount_inr == 999


def test_recommendation_price_matches_quote():
    rec = recommend(PROF)
    q = price_cart(PROF, [CartLine(product_id=ln.product_id, quantity=ln.quantity) for ln in rec.lines])
    assert q.contract_months == rec.contract_months
    assert rec.monthly_total_inr == q.monthly_subtotal_inr
    assert rec.monthly_contract_inr == q.monthly_after_discount_inr


def test_invalid_cart_flags():
    q = price_cart(BusinessProfile(city="Patna", has_gstin=False), [CartLine(product_id="P09"),
                                                                     CartLine(product_id="P99")])
    assert not q.valid
    assert {"REQUIRES_BASE", "UNKNOWN_PRODUCT"} <= {i.code for i in q.issues}
    assert [ln.product_id for ln in q.lines] == ["P09"]
    assert not price_cart(PROF, []).valid
