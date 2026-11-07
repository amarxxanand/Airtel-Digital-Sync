"""Cart eligibility rules (deterministic). See docs/ADVISOR_RULES.md section 1."""

from __future__ import annotations

from app.core.data import get_product, products
from app.catalogue.feasibility import FIBRE_PRODUCTS, fibre_available, valid_pincode
from app.catalogue.segments import lookup_city
from app.schemas.common import BusinessProfile, CartLine, EligibilityIssue, Product

PRECEDENCE = ("UNKNOWN_PRODUCT", "CITY_TIER", "FIBRE_NOT_FEASIBLE", "REQUIRES_GSTIN", "MIN_EMPLOYEES", "MIN_SITES",
              "REQUIRES_BASE", "QUANTITY")

# Verbatim / friendlier dependency messages.
BASE_MESSAGES: dict[str, str] = {
    "P09": "Backup Failover requires an active primary broadband or leased line connection.",
    "P10": "Managed SD-WAN needs an Accel fibre or leased line connection at each site in the same order.",
    "P11": "Static IP needs an Accel business fibre connection (Biz Fibre 100, 300 or 1G) in the same order.",
    "P12": "Cloud Telephony needs an Accel internet connection (fibre, AirFiber or leased line) in the same order.",
    "P21": "Managed Firewall needs an Accel fibre or leased line connection in the same order.",
    "P22": "Secure Wi-Fi needs an Accel broadband connection (fibre or AirFiber) in the same order.",
    "P23": "Cloud CCTV needs an Accel internet connection (fibre, AirFiber or leased line) in the same order.",
}

PER_SITE_UNIT = "per site"


def tier_of(profile: BusinessProfile) -> int | None:
    if profile.city_tier:
        return int(profile.city_tier)
    info = lookup_city(profile.city)
    return info["tier"] if info else None


def merge_lines(cart: list[CartLine]) -> list[CartLine]:
    """Merge duplicate product lines (summing quantity), keep first-seen order."""
    merged: dict[str, int] = {}
    for line in cart:
        pid = line.product_id.strip().upper()
        merged[pid] = merged.get(pid, 0) + int(line.quantity)
    return [CartLine(product_id=p, quantity=min(q, 500)) for p, q in merged.items()]


def _issue(pid: str, code: str, message: str, severity: str = "error") -> EligibilityIssue:
    return EligibilityIssue(product_id=pid, code=code, message=message, severity=severity)  # type: ignore[arg-type]


def product_issues(profile: BusinessProfile, p: Product, quantity: int = 1) -> list[EligibilityIssue]:
    """Profile-only checks for one product (no cart dependencies), in precedence order."""
    out: list[EligibilityIssue] = []
    tier = tier_of(profile)
    if tier is None:
        if 1 not in p.city_tiers or 2 not in p.city_tiers:
            out.append(_issue(p.product_id, "CITY_TIER",
                              f"{p.product_name} is available only in Tier-{'/'.join(map(str, p.city_tiers))} "
                              "cities; we'll confirm availability for your city.", "warning"))
    elif tier not in p.city_tiers:
        where = f", and {profile.city} is a Tier-{tier} city" if profile.city else ""
        out.append(_issue(p.product_id, "CITY_TIER",
                          f"{p.product_name} is currently available only in Tier-"
                          f"{'/'.join(map(str, p.city_tiers))} cities{where}."))
    if p.product_id in FIBRE_PRODUCTS and valid_pincode(profile.pincode) and not fibre_available(profile.pincode, tier):
        out.append(_issue(p.product_id, "FIBRE_NOT_FEASIBLE",
                          f"{p.product_name} needs a fibre line, which isn't available at pincode {profile.pincode} yet. "
                          "Biz 5G AirFiber works there without cables."))
    if p.requires_gstin:
        if profile.has_gstin is False:
            out.append(_issue(p.product_id, "REQUIRES_GSTIN", f"{p.product_name} requires an active, verified GSTIN."))
        elif profile.has_gstin is None:
            out.append(_issue(p.product_id, "REQUIRES_GSTIN",
                              f"{p.product_name} requires an active, verified GSTIN. We'll verify yours during KYC.",
                              "warning"))
    if p.min_employees > 1:
        if profile.employee_count is None:
            out.append(_issue(p.product_id, "MIN_EMPLOYEES",
                              f"{p.product_name} is offered to businesses with {p.min_employees} or more "
                              "employees. Please confirm your team size.", "warning"))
        elif profile.employee_count < p.min_employees:
            out.append(_issue(p.product_id, "MIN_EMPLOYEES",
                              f"{p.product_name} is offered to businesses with {p.min_employees} or more employees."))
    sites = profile.num_sites or 1
    if p.min_sites > 1 and sites < p.min_sites:
        out.append(_issue(p.product_id, "MIN_SITES",
                          f"{p.product_name} is designed for businesses with {p.min_sites} or more locations."))
    return out


def base_message(p: Product) -> str:
    if p.product_id in BASE_MESSAGES:
        return BASE_MESSAGES[p.product_id]
    names = [products()[b].product_name for b in p.requires_one_of if b in products()]
    return f"{p.product_name} needs one of these in the same order: {', '.join(names)}."


def check_eligibility(profile: BusinessProfile, cart: list[CartLine]) -> list[EligibilityIssue]:
    lines = merge_lines(cart)
    per_product: dict[str, list[EligibilityIssue]] = {}
    for line in lines:
        p = get_product(line.product_id)
        if p is None:
            per_product[line.product_id] = [_issue(line.product_id, "UNKNOWN_PRODUCT",
                                                   f"We couldn't find product {line.product_id} in the catalogue.")]
            continue
        per_product[p.product_id] = product_issues(profile, p, line.quantity)

    def ok_base(pid: str) -> bool:
        return pid in per_product and not any(i.severity == "error" for i in per_product[pid])

    sites = profile.num_sites or 1
    for line in lines:
        p = get_product(line.product_id)
        if p is None:
            continue
        issues = per_product[p.product_id]
        if p.requires_one_of and not any(ok_base(b) for b in p.requires_one_of):
            issues.append(_issue(p.product_id, "REQUIRES_BASE", base_message(p)))
        if p.unit == PER_SITE_UNIT and line.quantity > sites:
            issues.append(_issue(p.product_id, "QUANTITY",
                                 f"{p.product_name} is priced per site; you asked for {line.quantity} but told us "
                                 f"about {sites} location{'s' if sites != 1 else ''}.", "warning"))

    out: list[EligibilityIssue] = []
    seen: set[tuple[str, str]] = set()
    for line in lines:
        pid = line.product_id if get_product(line.product_id) is None else get_product(line.product_id).product_id
        for i in sorted(per_product.get(pid, []), key=lambda x: PRECEDENCE.index(x.code)):
            key = (i.product_id, i.code)
            if key not in seen:
                seen.add(key)
                out.append(i)
    return out


def has_errors(issues: list[EligibilityIssue]) -> bool:
    return any(i.severity == "error" for i in issues)


def rule_summary(p: Product) -> list[str]:
    """Plain-language eligibility rules for the product listing."""
    rules: list[str] = []
    if p.city_tiers == [1]:
        rules.append("Tier-1 cities only")
    if p.min_employees > 1:
        rules.append(f"{p.min_employees}+ employees")
    if p.min_sites > 1:
        rules.append(f"{p.min_sites}+ locations")
    if p.requires_gstin:
        rules.append("Needs a verified GSTIN")
    if p.requires_one_of:
        rules.append(base_message(p))
    rules.append(f"Minimum contract {p.min_contract_months} month{'s' if p.min_contract_months != 1 else ''}")
    return rules
