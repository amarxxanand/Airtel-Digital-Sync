"""1-page A4 quote PDF (reportlab + qrcode) in any of the 10 UI languages.

Labels are the ``pdf.*`` keys of the advisor i18n files (English fallback). Indian-script text is drawn
with vendored Noto fonts and HarfBuzz shaping (see ``pdf_text``). Amounts use 'Rs.' (Helvetica lacks
the rupee glyph). Long translations wrap or shorten instead of overlapping; a very long quote spills
the terms onto a second page.
"""

from __future__ import annotations

import io
import threading
from datetime import date, timedelta

import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.advisor.i18n_lookup import business_type_label, issue_text, norm_lang, text
from app.core.data import products
from app.quote.pdf_text import Typesetter
from app.quote.service import share_url
from app.schemas.commerce import QuoteOut
from app.schemas.common import SEGMENT_LABELS, EligibilityIssue

BRAND = colors.HexColor("#B4141E")
INK = colors.HexColor("#1F2328")
MUTED = colors.HexColor("#5B6470")
RULE = colors.HexColor("#D9DDE3")
# ReportLab's font registry and HarfBuzz glyph mapping are process-global; one render takes ~50 ms.
_LOCK = threading.Lock()


def rs(v: int) -> str:
    """Indian digit grouping like the web app: 188184 -> 'Rs. 1,88,184'."""
    s = str(abs(int(v)))
    if len(s) > 3:
        head, groups = s[:-3], [s[-3:]]
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        s = ",".join(([head] if head else []) + groups)
    return f"Rs. {'-' if v < 0 else ''}{s}"


def _qr(url: str) -> ImageReader:
    img = qrcode.make(url, box_size=6, border=1)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return ImageReader(buf)


def _date(d: date, lang: str) -> str:
    return f"{d:%d %b %Y}" if lang == "en" else f"{d:%d/%m/%Y}"


def _issue(i: EligibilityIssue, q: QuoteOut, lang: str) -> str:
    if lang == "en":
        return i.message
    line = next((ln for ln in q.lines if ln.product_id == i.product_id), None)
    if i.code == "CONTRACT_TOO_SHORT":
        return text(lang, "pdf.issue.CONTRACT_TOO_SHORT", product=line.product_name if line else i.product_id,
                    n=q.min_contract_months_required)
    if i.code == "EMPTY_CART":
        return text(lang, "pdf.issue.EMPTY_CART")
    if i.code == "QUANTITY" and line:
        return text(lang, "issue.QUANTITY", product=line.product_name, qty=line.quantity,
                    sites=q.profile.num_sites or 1)
    return issue_text(i, q.profile, lang)


def render_quote_pdf(q: QuoteOut, lang: str | None = None) -> bytes:
    with _LOCK:
        return _render(q, norm_lang(lang))


def _render(q: QuoteOut, lang: str) -> bytes:
    def T(key: str, **kw: object) -> str:
        return text(lang, key, **kw)

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    ts = Typesetter(c, lang)
    c.setTitle(T("pdf.quote_no", id=q.quote_id))
    c.setAuthor("Accel Business")
    W, H = A4
    L, R = 18 * mm, W - 18 * mm

    def footer() -> None:
        c.setStrokeColor(RULE)
        c.line(L, 16 * mm, R, 16 * mm)
        c.setFillColor(MUTED)
        left, right = T("pdf.footer"), T("pdf.footer_right", n=len(products()))
        if ts.width(left, 7.5) + ts.width(right, 7.5) + 1 * mm <= R - L:
            ts.draw(L, 11 * mm, left, 7.5)
            ts.draw(R, 11 * mm, right, 7.5, align="right")
        else:
            ts.draw(L, 11 * mm, ts.fit(left, 7.5, R - L), 7.5)
            ts.draw(R, 7.5 * mm, ts.fit(right, 7.5, R - L), 7.5, align="right")

    # header band
    c.setFillColor(BRAND)
    c.rect(0, H - 30 * mm, W, 30 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    qd = q.quote_date or q.valid_until - timedelta(days=15)
    right = [(T("pdf.quote_no", id=q.quote_id), 11, True), (T("pdf.date", date=_date(qd, lang)), 9, False),
             (T("pdf.valid_until", date=_date(q.valid_until, lang)), 9, False)]
    right_w = max(ts.width(s, size, bold) for s, size, bold in right)
    ts.draw(L, H - 15 * mm, "Accel Business · Udyam Digital", 18, bold=True)
    tagline, room = T("pdf.tagline"), R - L - right_w - 6 * mm
    if ts.width(tagline, 10) <= room:
        ts.draw(L, H - 22 * mm, tagline, 10)
    else:  # long translation: two smaller lines, still inside the band
        for k, part in enumerate(ts.wrap(tagline, 9, room, max_lines=2)):
            ts.draw(L, H - 21 * mm - k * 4.2 * mm, part, 9)
    for (s, size, bold), dy in zip(right, (15, 20, 25)):
        ts.draw(R, H - dy * mm, s, size, bold, align="right")
    y = H - 40 * mm

    # business block
    p = q.profile
    status = T("pdf.status", status=T(f"pdf.status.{q.status}"))
    partner = T("pdf.partner", code=q.partner_code) if q.partner_code else ""
    side_w = max(ts.width(status, 9), ts.width(partner, 9))
    c.setFillColor(INK)
    ts.draw(L, y, ts.fit(p.business_name or T("pdf.your_business"), 12, R - L - side_w - 6 * mm, bold=True),
            12, bold=True)
    c.setFillColor(MUTED)
    seg = p.segment if p.segment in SEGMENT_LABELS else None
    bits = [business_type_label(p.business_type, lang) or p.business_type,
            T(f"seg.label.{seg}") if seg else None,
            ", ".join(x for x in (p.city, p.state) if x) or None,
            T("pdf.staff", n=p.employee_count) if p.employee_count else None,
            T("pdf.sites", n=p.num_sites) if p.num_sites else None]
    # details wrap onto a second line (between items) rather than losing staff/location counts
    details = ts.wrap(" · ".join(b for b in bits if b), 9, R - L - max(40 * mm, side_w + 6 * mm),
                      max_lines=2, sep=" · ")
    for k, part in enumerate(details):
        ts.draw(L, y - 5 * mm - k * 4.2 * mm, part, 9)
    ts.draw(R, y, status, 9, align="right")
    if partner:
        ts.draw(R, y - 5 * mm, partner, 9, align="right")
    y -= 13 * mm + 4.2 * mm * (len(details) - 1)

    # line table (headers shrink a little before they would be shortened)
    cols = [L, L + 78 * mm, L + 98 * mm, L + 124 * mm, R]
    c.setFillColor(colors.HexColor("#F3F4F6"))
    c.rect(L, y - 2 * mm, R - L, 7 * mm, stroke=0, fill=1)
    c.setFillColor(INK)
    for x, key, room, align in ((cols[0] + 2, "pdf.col.product", cols[1] - cols[0] - 4 * mm, "left"),
                                (cols[2] - 2, "pdf.col.qty", cols[2] - cols[1] - 3 * mm, "right"),
                                (cols[3] - 2, "pdf.col.unit", cols[3] - cols[2] - 4 * mm, "right"),
                                (cols[4] - 2, "pdf.col.monthly", cols[4] - cols[3] - 4 * mm, "right")):
        label = T(key)
        size = ts.shrink(label, 9, room, True, min_size=7.5)
        ts.draw(x, y, ts.fit(label, size, room, True), size, bold=True, align=align)
    y -= 7 * mm
    for ln in q.lines[:16]:
        c.setFillColor(INK)
        ts.draw(cols[0] + 2, y, ts.fit(ln.product_name, 9, 90 * mm), 9)
        if lang == "en":
            qty = (f"{ln.quantity} {ln.unit.replace('per ', '')}"
                   f"{'s' if ln.quantity > 1 and not ln.unit.endswith('s') else ''}")
        else:
            qty = str(ln.quantity)
        ts.draw(cols[2] - 2, y, qty, 9, align="right")
        ts.draw(cols[3] - 2, y, rs(ln.unit_price_inr), 9, align="right")
        ts.draw(cols[4] - 2, y, rs(ln.monthly_inr), 9, align="right")
        c.setFillColor(MUTED)
        detail = []
        if lang != "en":
            unit = text(lang, f"pdf.unit.{ln.unit.replace('per ', '').strip().lower()}", "")
            if unit:
                detail.append(unit)
        if ln.one_time_inr:
            detail.append(T("pdf.line.setup", amount=rs(ln.one_time_inr)))
        detail.append(T("pdf.line.terms", months=ln.min_contract_months, days=ln.install_days))
        ts.draw(cols[0] + 2, y - 3.6 * mm, ts.fit(" · ".join(detail), 7.5, R - L - 4), 7.5)
        c.setStrokeColor(RULE)
        c.line(L, y - 5.5 * mm, R, y - 5.5 * mm)
        y -= 9.5 * mm
    if len(q.lines) > 16:
        c.setFillColor(MUTED)
        ts.draw(L, y, T("pdf.more_items", n=len(q.lines) - 16), 9)
        y -= 6 * mm
    y -= 2 * mm

    # totals: recurring vs one-time
    col_w = 78 * mm
    cursor = [y]

    def row(label: str, value: str, x0: float, bold: bool = False) -> None:
        cursor[0] -= 5.2 * mm
        size = 9.5 if bold else 9
        c.setFillColor(INK)
        room = col_w - ts.width(value, size, bold) - 3 * mm
        ts.draw(x0, cursor[0], ts.fit(label, size, room, bold), size, bold)
        ts.draw(x0 + col_w, cursor[0], value, size, bold, align="right")

    top = y
    c.setFillColor(BRAND)
    ts.draw(L, top, ts.fit(T("pdf.hdr.monthly"), 10.5, 90 * mm, True), 10.5, bold=True)
    ts.draw(L + 92 * mm, top, ts.fit(T("pdf.hdr.one_time"), 10.5, R - L - 92 * mm, True), 10.5, bold=True)
    gst = T("pdf.gst", pct=round(q.gst_rate * 100))
    row(T("pdf.monthly_charges"), rs(q.monthly_subtotal_inr), L)
    if q.discount_inr:
        row(T("pdf.discount", pct=round(q.discount_pct * 100)), f"- {rs(q.discount_inr)}", L)
    row(gst, rs(q.monthly_gst_inr), L)
    row(T("pdf.pay_monthly"), rs(q.monthly_total_inr), L, bold=True)
    left_end = cursor[0]
    cursor[0] = top
    row(T("pdf.setup"), rs(q.one_time_subtotal_inr), L + 92 * mm)
    row(gst, rs(q.one_time_gst_inr), L + 92 * mm)
    row(T("pdf.one_time_total"), rs(q.one_time_total_inr), L + 92 * mm, bold=True)
    y = min(left_end, cursor[0]) - 9 * mm

    # first bill highlight (second line when the translation is too long for one)
    first = T("pdf.first_bill", amount=rs(q.first_bill_inr))
    total = T("pdf.total_over", n=q.contract_months, amount=rs(q.total_contract_value_inr))
    inner = R - L - 8 * mm
    stacked = ts.width(first, 11, True) + ts.width(total, 9) + 6 * mm > inner
    extra = 5.5 * mm if stacked else 0
    c.setFillColor(colors.HexColor("#FDECEC"))
    c.roundRect(L, y - 4 * mm - extra, R - L, 11 * mm + extra, 2 * mm, stroke=0, fill=1)
    c.setFillColor(INK)
    ts.draw(L + 4 * mm, y, ts.fit(first, 11, inner, True), 11, bold=True)
    if stacked:
        ts.draw(L + 4 * mm, y - extra, ts.fit(total, 9, inner), 9)
    else:
        ts.draw(R - 4 * mm, y, total, 9, align="right")
    y -= 14 * mm + extra

    # terms + QR
    qr_size = 34 * mm
    c.drawImage(_qr(share_url(q.share_token) if q.share_token else "https://accel.example/quote"),
                R - qr_size, y - qr_size + 4 * mm, qr_size, qr_size)
    c.setFillColor(MUTED)
    for i, cap in enumerate(ts.wrap(T("pdf.scan"), 7, qr_size + 8 * mm, max_lines=3)):
        ts.draw(R - qr_size / 2, y - qr_size + 1 * mm - i * 3 * mm, cap, 7, align="center")

    c.setFillColor(BRAND)
    ts.draw(L, y, ts.fit(T("pdf.terms_title"), 10.5, R - L - qr_size - 6 * mm, True), 10.5, bold=True)
    pids = {ln.product_id for ln in q.lines}
    sla = []
    if "P05" in pids:
        sla.append(T("pdf.sla.P05"))
    if "P06" in pids:
        sla.append(T("pdf.sla.P06"))
    if pids & {"P01", "P02", "P03", "P04"}:
        sla.append(T("pdf.sla.broadband"))
    if "P09" in pids:
        sla.append(T("pdf.sla.P09"))
    driver = max(q.lines, key=lambda ln: ln.min_contract_months, default=None)
    contract = T("pdf.term.contract", months=q.contract_months, min=q.min_contract_months_required)
    if driver and driver.min_contract_months > 1:
        contract += " " + T("pdf.term.lockin", product=driver.product_name)
    terms = [contract, T("pdf.term.exit"), T("pdf.term.install", days=q.install_eta_days), T("pdf.term.prices"),
             *sla]
    width = R - L - qr_size - 6 * mm
    ty = [y - 6 * mm]

    def bullet(mark: str, body: str, color: colors.Color) -> None:
        indent = ts.width(mark + " ", 8.5)
        for k, line in enumerate(ts.wrap(body, 8.5, width - indent)):
            if ty[0] < 21 * mm:  # out of room above the footer: continue on a new page
                footer()
                c.showPage()
                ty[0] = H - 20 * mm
            c.setFillColor(color)
            if k == 0:
                ts.draw(L, ty[0], mark, 8.5)
            ts.draw(L + indent, ty[0], line, 8.5)
            ty[0] -= 4.6 * mm

    for term in terms:
        bullet("•", term, INK)
    if q.issues:
        ty[0] -= 2 * mm
        for issue in q.issues[:4]:
            bullet("!", _issue(issue, q, lang), BRAND)

    footer()
    c.showPage()
    c.save()
    return buf.getvalue()
