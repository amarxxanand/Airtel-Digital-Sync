"""Drop-reason taxonomy: category, digital recoverability and the recovery play.

recoverability is the share of such drops a digital-first journey is expected
to be able to win back (an assumption used to weight triage, not a dataset fact).
"""

from __future__ import annotations

# reason -> (category, recoverability 0..1, recommended play)
DROP_REASONS: dict[str, tuple[str, float, str]] = {
    "Unreachable after 3 attempts": ("Reachability & visit logistics", 0.70, "WhatsApp nudge with resume link; let the owner self-serve with the advisor"),
    "Owner had no time for a visit": ("Reachability & visit logistics", 0.80, "Skip the visit: send the advisor link for a 5-minute digital quote and KYC"),
    "Visit not scheduled by sales": ("Reachability & visit logistics", 0.75, "Replace the visit with a digital quote and a self-serve KYC link"),
    "Wrong or invalid number": ("Reachability & visit logistics", 0.30, "Verify the number via an alternate contact or a partner visit before retrying"),
    "Quote too complex to understand": ("Quote experience", 0.85, "Send an instant, itemised digital quote in the owner's language via WhatsApp"),
    "Quote took too long to arrive": ("Quote experience", 0.85, "Send an instant digital quote now; apologise for the delay"),
    "Price too high": ("Price & competition", 0.45, "Offer the 24-month plan (lowest catalogue price) or the AirFiber alternative"),
    "Competitor offered cheaper plan": ("Price & competition", 0.20, "Price-match review: offer the 24-month plan (lowest catalogue price) and highlight the SLA"),
    "Locked in with current provider": ("Price & competition", 0.15, "Park until the contract end date; add a nurture reminder"),
    "Missing GST or Udyam document": ("Paperwork & KYC", 0.80, "Resume Smart KYC; a partner can assist with GST / Udyam registration"),
    "Found paperwork too long": ("Paperwork & KYC", 0.85, "Resume Smart KYC: upload photos, instant checks, no forms"),
    "Document details did not match": ("Paperwork & KYC", 0.70, "Guided re-upload with side-by-side mismatch explanation"),
    "Authorised signatory not available": ("Paperwork & KYC", 0.70, "Send the consent link to the signatory for a remote sign-off"),
    "Not interested on first call": ("Intent & fit", 0.20, "Low-touch nurture; re-engage with a relevant offer in 30 days"),
    "Only wanted a mobile plan": ("Intent & fit", 0.25, "Cross-sell a bundle with the mobile plan; self-serve nurture"),
    "Decided to wait": ("Intent & fit", 0.35, "Scheduled reminder with a limited-time quote validity"),
    "Installation delayed beyond 21 days": ("Delivery & fulfilment", 0.40, "Share live tracker + committed install date; escalate to ops"),
    "Customer cancelled before install": ("Delivery & fulfilment", 0.30, "Win-back call with a firm install slot and tracker link"),
    "Site not feasible for fibre": ("Delivery & fulfilment", 0.20, "Offer a 4G/5G wireless alternative"),
    "First payment failed": ("Delivery & fulfilment", 0.60, "Send a payment retry link on WhatsApp"),
}

DIGITALLY_FIXABLE_MIN = 0.6


def info(reason: str | None) -> tuple[str, float, str]:
    if reason and reason in DROP_REASONS:
        return DROP_REASONS[reason]
    return ("Other", 0.3, "Follow up via the advisor link")


def recoverability(reason: str | None) -> float:
    return info(reason)[1]


def play(reason: str | None) -> str:
    return info(reason)[2]


def category(reason: str | None) -> str:
    return info(reason)[0]


def is_digitally_fixable(reason: str | None) -> bool:
    return recoverability(reason) >= DIGITALLY_FIXABLE_MIN
