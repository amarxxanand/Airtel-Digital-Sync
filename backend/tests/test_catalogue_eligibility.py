"""Eligibility rules: verbatim messages, every rule type, precedence, dedupe."""

from __future__ import annotations

import pytest

from app.catalogue.service import check_eligibility
from app.schemas.common import BusinessProfile, CartLine

FULL = dict(city="Mumbai", employee_count=50, num_sites=5, has_gstin=True)


def P(**kw) -> BusinessProfile:
    return BusinessProfile(**{**FULL, **kw})


def cart(*ids, **qty) -> list[CartLine]:
    return [CartLine(product_id=i, quantity=qty.get(i, 1)) for i in ids]


def codes(issues, sev="error"):
    return [(i.product_id, i.code) for i in issues if i.severity == sev]


def test_valid_cart_has_no_issues():
    assert check_eligibility(P(), cart("P02", "P09", "P10", "P21", "P11", "P12", "P23", "P22", "P08")) == []


def test_verbatim_failover_without_base():
    issues = check_eligibility(P(), cart("P09"))
    assert issues[0].message == "Backup Failover requires an active primary broadband or leased line connection."


def test_verbatim_sdwan_without_gstin():
    issues = check_eligibility(P(has_gstin=False), cart("P02", "P10"))
    assert "Managed SD-WAN requires an active, verified GSTIN." in [i.message for i in issues]


def test_verbatim_sdwan_few_sites():
    issues = check_eligibility(P(num_sites=2), cart("P02", "P10", P10=2))
    assert [i.message for i in issues] == ["Managed SD-WAN is designed for businesses with 3 or more locations."]


def test_city_tier():
    assert codes(check_eligibility(P(city="Indore"), cart("P03"))) == [("P03", "CITY_TIER")]
    assert check_eligibility(P(city="Indore"), cart("P02")) == []
    # explicit tier wins
    assert codes(check_eligibility(P(city=None, city_tier=2), cart("P03"))) == [("P03", "CITY_TIER")]


@pytest.mark.parametrize("pid,minimum", [("P03", 5), ("P05", 10), ("P06", 25), ("P12", 3), ("P24", 10)])
def test_min_employees(pid, minimum):
    base = [] if pid in ("P03", "P05", "P06", "P24") else ["P02"]
    assert codes(check_eligibility(P(employee_count=minimum - 1), cart(*base, pid))) == [(pid, "MIN_EMPLOYEES")]
    assert codes(check_eligibility(P(employee_count=minimum), cart(*base, pid))) == []


@pytest.mark.parametrize("pid", ["P10", "P21"])
def test_min_employees_with_base(pid):
    assert (pid, "MIN_EMPLOYEES") in codes(check_eligibility(P(employee_count=9), cart("P02", pid)))


@pytest.mark.parametrize("pid", ["P03", "P05", "P06", "P13", "P14", "P15", "P24"])
def test_requires_gstin(pid):
    assert (pid, "REQUIRES_GSTIN") in codes(check_eligibility(P(has_gstin=False), cart(pid)))


def test_unknown_gstin_is_warning_only():
    issues = check_eligibility(P(has_gstin=None), cart("P15"))
    assert codes(issues) == [] and codes(issues, "warning") == [("P15", "REQUIRES_GSTIN")]


def test_airfiber_is_not_a_base_for_failover_sdwan_firewall_static_ip():
    for dep in ("P09", "P10", "P21", "P11"):
        assert (dep, "REQUIRES_BASE") in codes(check_eligibility(P(), cart("P04", dep)))


def test_airfiber_is_a_base_for_cctv_wifi_telephony():
    assert check_eligibility(P(), cart("P04", "P23", "P22", "P12")) == []


def test_static_ip_needs_fibre_not_leased_line():
    assert ("P11", "REQUIRES_BASE") in codes(check_eligibility(P(), cart("P05", "P11")))
    assert check_eligibility(P(), cart("P01", "P11")) == []


def test_ineligible_base_does_not_unlock_dependent():
    issues = check_eligibility(P(city="Patna"), cart("P03", "P09"))
    assert codes(issues) == [("P03", "CITY_TIER"), ("P09", "REQUIRES_BASE")]


def test_precedence_and_dedupe():
    prof = P(city="Patna", has_gstin=False, employee_count=2, num_sites=1)
    issues = check_eligibility(prof, cart("P10", "P10", "P03"))
    assert codes(issues, "warning") == [("P10", "QUANTITY")]  # 2 x per-site with 1 site
    assert [i.code for i in issues if i.product_id == "P10" and i.severity == "error"] == [
        "REQUIRES_GSTIN", "MIN_EMPLOYEES", "MIN_SITES", "REQUIRES_BASE"]
    assert [i.code for i in issues if i.product_id == "P03"] == ["CITY_TIER", "REQUIRES_GSTIN", "MIN_EMPLOYEES"]
    assert len({(i.product_id, i.code) for i in issues}) == len(issues)


def test_unknown_product_and_quantity_warning():
    issues = check_eligibility(P(num_sites=1), cart("P99", "P01", P01=3))
    assert issues[0].code == "UNKNOWN_PRODUCT"
    assert ("P01", "QUANTITY") in codes(issues, "warning")
