"""Deterministic SLA math for provisioning milestones (pure functions).

ETA = placed_on + max(install_days of lines) calendar days (the catalogue's
typical_install_days are calendar days from KYC clearance to activation).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

MILESTONES: tuple[tuple[str, str, str], ...] = (
    ("placed", "Order placed & bundle confirmed", "Your bundle and quote are locked in; we have your order."),
    ("kyc_verified", "Digital KYC & registry verified", "Your documents were checked against GST/Udyam records - no paperwork visit needed."),
    ("feasibility", "Engineering feasibility & line survey", "Our team confirms coverage at your premises and plans the line route."),
    ("dispatch", "Hardware dispatch: router/ONT/SIM delivery", "Router, ONT and SIM cards are packed and on their way to you."),
    ("installation", "Installation, wiring & configuration", "Your engineer installs, wires and configures everything on site."),
    ("activated", "Service activated & handover", "Everything is live. Your engineer walks you through and hands over."),
)
KEYS: tuple[str, ...] = tuple(m[0] for m in MILESTONES)
WINDOWS: tuple[str, ...] = ("09:00-12:00", "12:00-15:00", "15:00-18:00")


@dataclass(frozen=True)
class Plan:
    span_days: int
    eta: date
    targets: dict[str, date]


def span_days(install_days: list[int] | tuple[int, ...]) -> int:
    return max([int(d) for d in install_days] + [1])


def offsets(span: int) -> dict[str, int]:
    """Day offsets from placed_on for each milestone target."""
    span = max(int(span), 1)
    feasibility = 1 if span > 1 else 0
    dispatch = max(int(0.4 * span + 0.5), feasibility)
    installation = max(span - 1, dispatch)
    return {
        "placed": 0,
        "kyc_verified": 0,
        "feasibility": feasibility,
        "dispatch": dispatch,
        "installation": installation,
        "activated": span,
    }


def build_plan(placed_on: date, install_days: list[int] | tuple[int, ...]) -> Plan:
    span = span_days(install_days)
    targets = {k: placed_on + timedelta(days=o) for k, o in offsets(span).items()}
    return Plan(span_days=span, eta=targets["activated"], targets=targets)


def is_working_day(d: date) -> bool:
    return d.weekday() != 6  # no Sunday installs


def next_working_day(d: date) -> date:
    while not is_working_day(d):
        d += timedelta(days=1)
    return d


def slot_options(earliest: date, days: int = 6) -> list[tuple[date, str]]:
    """Next ``days`` working days from ``earliest`` x 3 windows."""
    out: list[tuple[date, str]] = []
    d, n = earliest, 0
    while n < days:
        if is_working_day(d):
            out.extend((d, w) for w in WINDOWS)
            n += 1
        d += timedelta(days=1)
    return out


def slot_id(d: date, window: str) -> str:
    return f"{d.isoformat()}_{window[:2]}{window[3:5]}"


def parse_slot_id(value: str) -> tuple[date, str] | None:
    try:
        ds, hhmm = value.split("_", 1)
        d = date.fromisoformat(ds)
    except (ValueError, AttributeError):
        return None
    for w in WINDOWS:
        if hhmm == f"{w[:2]}{w[3:5]}":
            return d, w
    return None
