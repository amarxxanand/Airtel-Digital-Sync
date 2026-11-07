"""Deterministic bundle recommender. See docs/ADVISOR_RULES.md section 6.

The LLM never chooses products: it fills BusinessProfile slots, and this module
returns only eligible products (re-checked with check_eligibility).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from app.catalogue.eligibility import check_eligibility, has_errors, product_issues, tier_of
from app.catalogue.peer import peer_insight
from app.catalogue.segments import classify_detail, lookup_city
from app.core.data import products
from app.catalogue import feasibility
from app.quote.pricing import GST_RATE, list_unit_price, rupees, term_unit_price
from app.schemas.commerce import Recommendation, RecommendedLine, SpendComparison
from app.schemas.common import SEGMENT_LABELS, BusinessProfile, CartLine, EligibilityIssue

NEED_TAGS = ("upi_pos", "whatsapp", "sms", "cctv", "email", "backup", "security", "firewall", "failover",
             "calling", "tollfree", "website", "fleet", "iot", "wifi_guest", "static_ip", "multi_site_network",
             "high_speed", "dedicated_line", "mobile")

NEED_ALIASES = {
    "pos": "upi_pos", "upi": "upi_pos", "billing": "upi_pos", "pos_billing": "upi_pos", "payments": "upi_pos",
    "whatsapp_business": "whatsapp", "whatsapp_api": "whatsapp", "bulk_sms": "sms",
    "camera": "cctv", "cameras": "cctv", "surveillance": "cctv", "cloud_email": "email", "office_suite": "email",
    "data_backup": "backup", "cloud_backup": "backup", "antivirus": "security", "endpoint_security": "security",
    "cyber_security": "security", "internet_backup": "failover", "backup_internet": "failover",
    "uptime": "failover", "phone_lines": "calling", "ivr": "calling", "telephony": "calling",
    "toll_free": "tollfree", "1800": "tollfree", "domain": "website", "gps": "fleet", "vehicle_tracking": "fleet",
    "machine_monitoring": "iot", "wifi": "wifi_guest", "guest_wifi": "wifi_guest", "fixed_ip": "static_ip",
    "sd_wan": "multi_site_network", "sdwan": "multi_site_network", "central_management": "multi_site_network",
    "fast_internet": "high_speed", "1gbps": "high_speed", "gigabit": "high_speed",
    "leased_line": "dedicated_line", "dedicated": "dedicated_line", "mobile_lines": "mobile", "sim": "mobile",
    "postpaid": "mobile",
}

# need -> product; quantity slot
NEED_PRODUCT = {
    "upi_pos": "P19", "whatsapp": "P15", "sms": "P14", "cctv": "P23", "email": "P16", "backup": "P17",
    "security": "P20", "firewall": "P21", "failover": "P09", "calling": "P12", "tollfree": "P13",
    "website": "P18", "fleet": "P25", "iot": "P24", "wifi_guest": "P22", "static_ip": "P11",
    "multi_site_network": "P10",
}
QTY_NEED = {"pos_counters": "upi_pos", "cameras": "cctv", "vehicles": "fleet", "machines": "iot",
            "email_users": "email", "devices": "security"}
FALLBACK = {"firewall": "P20"}
# Least essential first.
DROP_ORDER = ("website", "sms", "tollfree", "wifi_guest", "backup", "email", "security", "static_ip", "calling",
              "whatsapp", "fleet", "iot", "firewall", "cctv", "failover", "multi_site_network", "upi_pos")
BASES = ("P06", "P05", "P03", "P02", "P01", "P04")  # downgrade chain
FIBRE_HINT = re.compile(r"air\s?fib|5g|fwa|wireless|no fib|fib\w* not avail|without fib", re.I)

DEFAULT_EMPLOYEES = {"micro": 2, "prof": 5, "multi": 15, "mfg": 12}
# segment -> (core defaults, optional defaults)
SEGMENT_DEFAULTS = {
    "micro": ((), ("P19", "P22", "P15")),
    "prof": (("P16",), ("P20", "P17", "P09")),
    "multi": (("P09", "P10"), ("P23", "P19")),
    "mfg": ((), ("P16", "P20", "P23", "P24")),
}

REASONS: dict[str, tuple[str, str]] = {
    "P01": ("base_fibre_100", "Fast, unlimited fibre internet so UPI payments, billing and WhatsApp orders never stall."),
    "P02": ("base_fibre_300", "Faster fibre with room for many people and devices online at once, plus an optional fixed IP."),
    "P03": ("base_fibre_1g", "Very fast 1 Gbps fibre with priority support for heavy uploads, video calls and cloud software."),
    "P04": ("base_airfiber", "Plug-and-play 5G wireless internet, ready in about 2 days, where fibre isn't available."),
    "P05": ("base_leased_20", "A dedicated internet line only for your business, with a 99.5% uptime promise."),
    "P06": ("base_leased_100", "A large dedicated internet line with a 99.9% uptime promise for a busy plant or office."),
    "P07": ("mobile_299", "Business mobile lines with unlimited calls and 50 GB data, on one bill."),
    "P08": ("mobile_599", "Business mobile lines with 150 GB data, roaming and priority care for your team."),
    "P09": ("failover", "A backup router that switches to 4G/5G automatically if the main line goes down, so you stay open."),
    "P10": ("sdwan", "Run all your locations' internet from one dashboard, with important apps given priority."),
    "P11": ("static_ip", "A fixed internet address so you can view cameras or reach office systems from anywhere."),
    "P12": ("telephony", "Business phone numbers over the internet with call menus and call recording."),
    "P13": ("tollfree", "A free-to-call 1800 number customers can reach you on, routed to any phone."),
    "P14": ("sms", "10,000 SMS a month for order alerts and offers; we help with the registration."),
    "P15": ("whatsapp", "A verified WhatsApp Business channel with your product catalogue for orders and replies."),
    "P16": ("email", "Professional email on your own domain, shared documents and video meetings."),
    "P17": ("backup", "Automatic backup of your computers and phones, so files are safe if a device is lost."),
    "P18": ("website", "Your own website and domain so customers can find you online."),
    "P19": ("pos", "GST-ready billing and stock on a tablet, taking UPI and card payments."),
    "P20": ("security", "Protection against viruses and ransomware on your computers and phones."),
    "P21": ("firewall", "A managed security gateway that blocks attacks, watched by our security team."),
    "P22": ("wifi_guest", "Separate Wi-Fi for customers, keeping your billing and business devices safe."),
    "P23": ("cctv", "HD cameras with 30 days of cloud recording you can watch live on your phone."),
    "P24": ("iot", "Sensors that track machine running time and power use, alerting you to breakdowns early."),
    "P25": ("fleet", "Live GPS tracking of your vehicles on a dashboard."),
}


@dataclass
class Item:
    pid: str
    qty: int
    kind: str  # base | mobile | need | default
    need: str | None = None
    note: str | None = None


@dataclass
class Ctx:
    profile: BusinessProfile  # effective profile
    segment: str
    tier: int
    employees: int
    sites: int
    gstin: bool
    needs: list[str]
    canonical: str | None
    assumptions: list[str] = field(default_factory=list)


def normalize_needs(needs: list[str], quantities: dict[str, int] | None = None) -> list[str]:
    out: list[str] = []
    for n in needs or []:
        tag = re.sub(r"[\s\-]+", "_", str(n).strip().lower())
        tag = NEED_ALIASES.get(tag, tag)
        if tag in NEED_TAGS and tag not in out:
            out.append(tag)
    for slot, tag in QTY_NEED.items():
        if (quantities or {}).get(slot, 0) > 0 and tag not in out:
            out.append(tag)
    if (quantities or {}).get("mobile_lines", 0) > 0 and "mobile" not in out:
        out.append("mobile")
    return out


def effective_context(profile: BusinessProfile) -> Ctx:
    assumptions: list[str] = []
    detail = classify_detail(profile.business_type)
    segment = profile.segment or (detail["segment"] if profile.business_type else None)
    if segment is None:
        segment = "micro"
        assumptions.append("Business type not given yet, so we assumed a small shop or service business.")
    sites = profile.num_sites
    if sites is None:
        sites = 3 if segment == "multi" else 1
        if segment == "multi":
            assumptions.append("Assumed 3 locations; tell us the exact number for an accurate price.")
    if sites >= 3 and segment in ("micro", "prof"):
        segment = "multi"
    tier = tier_of(profile)
    state = profile.state
    info = lookup_city(profile.city)
    if info:
        state = state or info["state"]
    if tier is None:
        tier = 2
        if profile.city:
            assumptions.append(f"We don't have {profile.city} on our city list yet, so we used Tier-2 city availability.")
        else:
            assumptions.append("City not given yet, so we used Tier-2 city availability.")
    employees = profile.employee_count
    if employees is None:
        employees = DEFAULT_EMPLOYEES[segment]
        assumptions.append(f"Assumed a team of about {employees}; tell us your team size for an exact fit.")
    gstin = profile.has_gstin
    if gstin is None:
        gstin = segment != "micro"
        assumptions.append("Assumed you have a GSTIN; we verify it during KYC." if gstin
                           else "Assumed no GSTIN yet, so we left out services that need one.")
    eff = profile.model_copy(update={
        "segment": segment, "city_tier": tier, "state": state, "employee_count": employees,
        "num_sites": sites, "has_gstin": gstin,
    })
    return Ctx(profile=eff, segment=segment, tier=tier, employees=employees, sites=sites, gstin=gstin,
               needs=normalize_needs(profile.needs, profile.quantities), canonical=detail["business_type"],
               assumptions=assumptions)


# ---------------------------------------------------------------------------
def _qty(ctx: Ctx, pid: str) -> int:
    q = ctx.profile.quantities or {}
    e, s = ctx.employees, ctx.sites

    def slot(name: str, default: int) -> int:
        v = q.get(name)
        return max(1, int(v)) if v else max(1, default)

    if pid in ("P01", "P02", "P03", "P04", "P05", "P06", "P09", "P10", "P21", "P22"):
        return s
    if pid == "P19":
        return slot("pos_counters", s)
    if pid == "P23":
        return slot("cameras", (2 if ctx.segment == "micro" else 4) * s)
    if pid == "P16":
        return slot("email_users", 2 if ctx.segment == "micro" else min(e, 50))
    if pid == "P20":
        return slot("devices", min(e, 50))
    if pid == "P25":
        return slot("vehicles", 5)
    if pid == "P24":
        return slot("machines", 10)
    if pid == "P12":
        return max(2, min(10, e // 5))
    if pid in ("P07", "P08"):
        defaults = {"micro": min(2, e), "prof": min(5, max(1, e // 4)), "multi": min(10, max(2, s // 2)),
                    "mfg": min(6, max(2, e // 20))}
        return slot("mobile_lines", defaults[ctx.segment])
    return 1


def _errors(ctx: Ctx, pid: str) -> list[EligibilityIssue]:
    return [i for i in product_issues(ctx.profile, products()[pid]) if i.severity == "error"]


def _cart(items: list[Item]) -> list[CartLine]:
    return [CartLine(product_id=i.pid, quantity=i.qty) for i in items]


def _choose_base(ctx: Ctx, blocked: list[EligibilityIssue]) -> str:
    needs = set(ctx.needs)
    explicit: list[str] = []
    pref: list[str] = []
    if "dedicated_line" in needs:
        if ctx.employees >= 100 or (ctx.employees >= 25 and "high_speed" in needs):
            explicit.append("P06")
        explicit.append("P05")
        pref += explicit + ["P03", "P02"]
    elif ctx.segment == "mfg" and ctx.gstin and ctx.employees >= 10:
        pref.append("P05")
    if "high_speed" in needs:
        explicit.append("P03")
        pref += ["P03", "P02"]
    # only needs we can actually serve influence the base choice
    servable = {n for n in needs if n not in NEED_PRODUCT or not _errors(ctx, NEED_PRODUCT[n])}
    fibre_ok = _fibre_ok(ctx)
    # fibre-only add-ons can't steer the base when the pincode has no fibre: AirFiber is then the only connection
    fibre_only = bool(servable & {"failover", "static_ip", "firewall", "multi_site_network"}) and fibre_ok is not False
    hint = " ".join([ctx.profile.current_internet or "", *ctx.profile.pain_points])
    if ctx.segment == "micro":
        pref += ["P04", "P01"] if FIBRE_HINT.search(hint) and not fibre_only else ["P01"]
    elif ctx.segment == "prof" and ctx.employees < 10 and not servable & {"static_ip", "calling", "firewall"}:
        pref.append("P01")
    else:
        pref.append("P02")
    pref += ["P02", "P01", "P04"]
    if fibre_only:
        pref = [p for p in pref if p != "P04"]
    for pid in dict.fromkeys(pref):
        errs = _errors(ctx, pid)
        if not errs:
            return pid
        if pid in explicit:
            blocked.extend(errs)
    return feasibility.AIRFIBER if fibre_ok is False else "P01"  # unreachable in practice


def _fibre_ok(ctx: Ctx) -> bool | None:
    """True/False from the pincode coverage check; None while no pincode is known."""
    f = feasibility.check(ctx.profile.pincode, ctx.tier)
    return None if f is None else f.fibre_available


def _no_fibre_issue(ctx: Ctx, issue: EligibilityIssue) -> EligibilityIssue:
    """A fibre-only add-on blocked for lack of a base, when the real cause is no fibre at the pincode."""
    p = products().get(issue.product_id)
    if (issue.code != "REQUIRES_BASE" or p is None or _fibre_ok(ctx) is not False
            or not set(p.requires_one_of) <= feasibility.FIBRE_PRODUCTS):
        return issue
    return EligibilityIssue(product_id=p.product_id, code="FIBRE_NOT_FEASIBLE",
                            message=f"{p.product_name} needs a fibre or leased line, which isn't available at pincode "
                                    f"{ctx.profile.pincode} yet.")


def spend_comparison(profile: BusinessProfile, monthly_before_gst: int, services: int) -> SpendComparison | None:
    """Owner's current monthly telecom spend vs this bundle on its plan, both with GST (the bill they compare)."""
    current = profile.current_monthly_spend_inr
    if not current:
        return None
    bundle = monthly_before_gst + rupees(Decimal(monthly_before_gst) * Decimal(str(GST_RATE)))
    delta = bundle - current
    return SpendComparison(current_monthly_inr=current, bundle_monthly_inr=bundle, delta_inr=delta,
                           per_day_inr=rupees(abs(delta) / 30), yearly_inr=abs(delta) * 12, services=services)


def _line(ctx: Ctx, it: Item, optional: bool, locked: str | None = None) -> RecommendedLine:
    p = products()[it.pid]
    key, text = REASONS[it.pid]
    reason = text if not it.note else f"{text} {it.note}"
    unit = list_unit_price(p.price_min_inr, p.price_max_inr)
    return RecommendedLine(
        product_id=p.product_id, product_name=p.product_name, category=p.category, unit=p.unit,
        quantity=it.qty, unit_price_inr=unit, monthly_inr=unit * it.qty,
        one_time_inr=p.setup_fee_inr * it.qty, min_contract_months=p.min_contract_months,
        install_days=p.install_days, reason=reason, reason_key=f"reason.{key}", optional=optional,
        locked_reason=locked,
    )


FLOOR_MONTHS = 24  # plan length that reaches the catalogue floor price


def _contract(items: list[Item]) -> int:
    return max((products()[i.pid].min_contract_months for i in items), default=12)


def _monthly(items: list[Item], months: int | None = None) -> int:
    """What the owner pays per month (before GST) on a plan of `months` (default: the plan these items need)."""
    months = months or _contract(items)
    return sum(term_unit_price(products()[i.pid].price_min_inr, products()[i.pid].price_max_inr, months) * i.qty
               for i in items)


def plan_for(lines: list[tuple[str, int]], budget: int | None) -> tuple[int, int]:
    """(contract months, monthly before GST) for product/quantity pairs: the plan the products need, or a
    24-month plan (catalogue floor) when only that fits the owner's budget."""
    items = [Item(pid, qty, "need") for pid, qty in lines]
    months = _contract(items)
    if budget and _monthly(items) > budget and months < FLOOR_MONTHS and _monthly(items, FLOOR_MONTHS) <= budget:
        months = FLOOR_MONTHS
    return months, _monthly(items, months)


def _valid(ctx: Ctx, items: list[Item]) -> bool:
    return not has_errors(check_eligibility(ctx.profile, _cart(items)))


def _fit_budget(ctx: Ctx, core: list[Item], moved: list[Item], budget: int) -> None:
    """Mutates core/moved following the drop order in ADVISOR_RULES.md section 6.5.

    Fits against the best price the owner can get (24-month plan = catalogue floor); plan_for() then picks the
    shortest plan that still fits, so a longer contract is offered before products are cut."""
    needs = set(ctx.needs)

    def over() -> bool:
        return _monthly(core, FLOOR_MONTHS) > budget

    # (0) segment defaults the owner didn't ask for
    for it in [i for i in core if i.kind == "default"][::-1]:
        if not over():
            return
        core.remove(it)
        moved.append(it)
    mob = next((i for i in core if i.kind == "mobile"), None)
    # (a) swap P08 -> P07
    if over() and mob and mob.pid == "P08":
        mob.pid = "P07"
    # (b) one mobile line
    if over() and mob and mob.qty > 1:
        mob.qty = 1
    # (c) downgrade base step by step
    base = next(i for i in core if i.kind == "base")
    while over():
        idx = BASES.index(base.pid)
        nxt = None
        for cand in BASES[idx + 1:]:
            if "dedicated_line" in needs and base.pid in ("P05", "P06") and cand not in ("P05", "P06"):
                break
            if "high_speed" in needs and cand in ("P01", "P04"):
                break
            if _errors(ctx, cand):
                continue
            trial = [Item(cand, base.qty, "base") if i is base else i for i in core]
            if _valid(ctx, trial):
                nxt = cand
                break
        if nxt is None:
            break
        base.pid = nxt
    # (d) drop mobile lines unless asked for
    if over() and mob and "mobile" not in needs and mob.note is None:
        core.remove(mob)
        moved.append(mob)
    # (e) asked-for add-ons, least essential first
    for tag in DROP_ORDER:
        if not over():
            break
        for it in [i for i in core if i.need == tag]:
            core.remove(it)
            moved.append(it)
    # refill: put back anything that now fits (most important = dropped last, first)
    for it in list(reversed(moved)):
        if _monthly(core + [it], FLOOR_MONTHS) <= budget and _valid(ctx, core + [it]):
            core.append(it)
            moved.remove(it)


def recommend(profile: BusinessProfile) -> Recommendation:
    ctx = effective_context(profile)
    blocked: list[EligibilityIssue] = []
    nudges: list[str] = []
    core: list[Item] = [Item(_choose_base(ctx, blocked), ctx.sites, "base")]

    mobile_pid = "P07" if ctx.segment == "micro" else "P08"
    core.append(Item(mobile_pid, _qty(ctx, mobile_pid), "mobile"))

    in_core = lambda pid: any(i.pid == pid for i in core)  # noqa: E731
    for tag in ctx.needs:
        pid = NEED_PRODUCT.get(tag)
        if pid is None or in_core(pid):
            continue
        errs = _errors(ctx, pid)
        if errs:
            blocked.extend(errs)
            fb = FALLBACK.get(tag)
            if fb and not in_core(fb) and not _errors(ctx, fb):
                core.append(Item(fb, _qty(ctx, fb), "need", tag,
                                 note="Recommended instead of a managed firewall, which needs a bigger team or a GSTIN."))
            if tag == "calling":
                mob = next(i for i in core if i.kind == "mobile")
                mob.note = "Used for your business calls instead of cloud telephony."
            continue
        core.append(Item(pid, _qty(ctx, pid), "need", tag))

    core_defaults, optional_defaults = SEGMENT_DEFAULTS[ctx.segment]
    for pid in core_defaults:
        if not in_core(pid) and not _errors(ctx, pid) and _valid(ctx, core + [Item(pid, _qty(ctx, pid), "default")]):
            core.append(Item(pid, _qty(ctx, pid), "default"))

    # dependency safety: drop anything still invalid in the combined cart
    while True:
        issues = check_eligibility(ctx.profile, _cart(core))
        bad = {i.product_id for i in issues if i.severity == "error"}
        if not bad:
            break
        for i in issues:
            if i.product_id in bad and i.severity == "error":
                blocked.append(_no_fibre_issue(ctx, i))
        core = [i for i in core if i.pid not in bad or i.kind == "base"]
        if all(i.kind == "base" for i in core if i.pid in bad):
            break

    moved: list[Item] = []
    budget = profile.monthly_budget_inr
    if budget:
        _fit_budget(ctx, core, moved, budget)

    # optional add-ons: budget-moved first, then segment suggestions that are eligible
    addons: list[Item] = []
    for it in moved:
        it.note = "Moved to optional to fit your budget; add it back any time."
        addons.append(it)
    for pid in optional_defaults:
        if in_core(pid) or any(a.pid == pid for a in addons) or _errors(ctx, pid):
            continue
        if _valid(ctx, core + [Item(pid, _qty(ctx, pid), "default")]):
            addons.append(Item(pid, _qty(ctx, pid), "default"))

    # blocked: dedupe, skip anything that ended up in the bundle
    seen: set[tuple[str, str]] = set()
    blocked_out: list[EligibilityIssue] = []
    for i in blocked:
        key = (i.product_id, i.code)
        if key in seen or in_core(i.product_id):
            continue
        seen.add(key)
        blocked_out.append(i)

    # locked reasons for bases others depend on
    base = next(i for i in core if i.kind == "base")
    dependents = [products()[i.pid].product_name for i in core
                  if base.pid in products()[i.pid].requires_one_of]
    lines = [_line(ctx, i, False, (f"Needed by {', '.join(dependents)}." if i is base and dependents else
                                   "Your main internet connection; it can be changed but not removed."
                                   if i is base else None)) for i in core]
    addon_lines = [_line(ctx, i, True) for i in addons]

    monthly = sum(ln.monthly_inr for ln in lines)
    one_time = sum(ln.one_time_inr for ln in lines)
    contract, on_plan = plan_for([(i.pid, i.qty) for i in core], budget)

    within: bool | None = None
    budget_note: str | None = None
    if budget:
        within = on_plan <= budget
        if within and contract > _contract(core):
            budget_note = (f"Fits your ₹{budget:,}/month budget on a {contract}-month plan at the lowest catalogue "
                           f"price (₹{on_plan:,}/month before GST); a {_contract(core)}-month plan would be "
                           f"₹{_monthly(core):,}.")
            if moved:
                budget_note += (" We also moved " + ", ".join(products()[i.pid].product_name for i in moved)
                                + " to optional add-ons.")
        elif within and moved:
            names = ", ".join(products()[i.pid].product_name for i in moved)
            budget_note = (f"To stay within your ₹{budget:,}/month budget we kept the essentials (₹{on_plan:,}/month "
                           f"on a {contract}-month plan, before GST) and moved {names} to optional add-ons.")
        elif within:
            budget_note = (f"Fits your budget of ₹{budget:,}/month (₹{on_plan:,}/month on a {contract}-month plan, "
                           "before GST).")
        else:
            budget_note = (f"The smallest bundle that still keeps you connected is ₹{_monthly(core, FLOOR_MONTHS):,}/month "
                           f"on a {FLOOR_MONTHS}-month plan before GST, above your ₹{budget:,}/month budget.")

    if not ctx.gstin and (any(i.code == "REQUIRES_GSTIN" for i in blocked_out) or profile.has_gstin is False):
        nudges.append("No GSTIN yet? Our partner can help you with assisted GST and Udyam registration at no cost. "
                      "It also unlocks WhatsApp Business, leased lines and more.")
    elif profile.has_udyam is False:
        nudges.append("Registering on Udyam (free, online) can help you get MSME benefits; our partner can assist.")

    names = {pid: p.product_name for pid, p in products().items()}
    insight = peer_insight([ln.product_id for ln in lines], names, segment=ctx.segment,
                           business_type=ctx.canonical or profile.business_type)

    biz = profile.business_type or SEGMENT_LABELS[ctx.segment].lower()
    where = f" in {profile.city}" if profile.city else ""
    extras = len(lines) - 1
    summary = (f"For your {biz.lower()}{where}, we suggest {products()[base.pid].product_name}"
               + (f" plus {extras} more service{'s' if extras != 1 else ''}" if extras else "")
               + f", at ₹{on_plan:,}/month before GST on a {contract}-month plan.")
    if blocked_out:
        summary += f" {len({b.product_id for b in blocked_out})} requested item(s) aren't available for you yet; see why below."

    return Recommendation(
        segment=ctx.segment, segment_label=SEGMENT_LABELS[ctx.segment], lines=lines, addons=addon_lines,
        blocked=blocked_out, monthly_total_inr=monthly, one_time_total_inr=one_time, contract_months=contract,
        monthly_contract_inr=on_plan,
        feasibility=feasibility.check(profile.pincode, ctx.tier),
        spend=spend_comparison(profile, on_plan, len(lines)),
        within_budget=within, budget_note=budget_note, peer_insight=insight, summary=summary,
        assumptions=ctx.assumptions, business_type_canonical=ctx.canonical, nudges=nudges,
    )
