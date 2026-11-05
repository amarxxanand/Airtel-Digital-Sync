"""Mixed-script text for the quote PDF. OWNERSHIP: commerce agent.

Latin text stays in Helvetica, so the English PDF looks exactly as before. Indian-script runs use the
vendored Noto Sans fonts in ``fonts/`` (SIL OFL 1.1) and are shaped with HarfBuzz (``uharfbuzz``):
without shaping, conjuncts break and vowel signs land in the wrong place. ReportLab's canvas only
applies shaping when the optional ``rlbidi`` package is installed, so runs are shaped here and the
pre-shaped strings are drawn directly.
"""

from __future__ import annotations

import unicodedata
from functools import lru_cache
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import ShapedStr, TTFont, shapeStr
from reportlab.pdfgen.canvas import Canvas

FONT_DIR = Path(__file__).with_name("fonts")
LATIN = {False: "Helvetica", True: "Helvetica-Bold"}
# Unicode block -> Noto Sans family
BLOCKS = ((0x0900, 0x097F, "Devanagari"), (0x0980, 0x09FF, "Bengali"), (0x0A00, 0x0A7F, "Gurmukhi"),
          (0x0A80, 0x0AFF, "Gujarati"), (0x0B80, 0x0BFF, "Tamil"), (0x0C00, 0x0C7F, "Telugu"),
          (0x0C80, 0x0CFF, "Kannada"), (0x0D00, 0x0D7F, "Malayalam"), (0xA8E0, 0xA8FF, "Devanagari"))
LANG_FAMILY = {"hi": "Devanagari", "mr": "Devanagari", "bn": "Bengali", "pa": "Gurmukhi", "gu": "Gujarati",
               "ta": "Tamil", "te": "Telugu", "kn": "Kannada", "ml": "Malayalam"}
# Shared by several scripts (dandas, ZWNJ/ZWJ): drawn in the font of the surrounding Indian text.
_INHERIT = frozenset("।॥‌‍")
_LATIN_KIND = ""  # run kind for Helvetica; any other kind is a Noto family name


def _block_family(ch: str) -> str | None:
    o = ord(ch)
    for lo, hi, fam in BLOCKS:
        if lo <= o <= hi:
            return fam
    return None


@lru_cache(maxsize=None)
def font_name(family: str, bold: bool = False) -> str:
    """Register (once) and return the ReportLab name of a vendored Noto font."""
    name = f"NotoSans{family}{'-Bold' if bold else ''}"
    path = FONT_DIR / f"NotoSans{family}-{'Bold' if bold else 'Regular'}.ttf"
    pdfmetrics.registerFont(TTFont(name, str(path)))
    return name


@lru_cache(maxsize=None)
def _coverage(family: str) -> frozenset[int]:
    return frozenset(pdfmetrics.getFont(font_name(family)).face.charToGlyph)


@lru_cache(maxsize=4096)
def _latin_ok(ch: str) -> bool:
    try:  # the standard Type 1 fonts use WinAnsi (cp1252) encoding
        ch.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def _fits(kind: str, ch: str) -> bool:
    return _latin_ok(ch) if kind == _LATIN_KIND else ord(ch) in _coverage(kind)


def runs(text: str, default: str | None = None) -> list[tuple[str, str]]:
    """Split ``text`` into ``(kind, chunk)`` runs: kind ``""`` is Helvetica, else a Noto family.

    Neutral characters (spaces, digits, punctuation, symbols) join a neighbouring run whose font
    has them, so Indian sentences are not chopped into many font switches.
    """
    kinds: list[str | None] = []
    for ch in text:
        if ch in _INHERIT:
            kinds.append(None)
            continue
        fam = _block_family(ch)
        if fam:
            kinds.append(fam)
        elif ch.isspace() or unicodedata.category(ch)[0] in "NPSZ":
            kinds.append(None)
        else:
            kinds.append(_LATIN_KIND)
    families = [k for k in kinds if k]
    for i, ch in enumerate(text):
        if kinds[i] is not None:
            continue
        before = next((k for k in reversed(kinds[:i]) if k is not None), None)
        after = next((k for k in kinds[i + 1:] if k is not None), None)
        if ch in _INHERIT:  # stick to Indian text: previous, next, then the page language's script
            fam = next((k for k in (before, after) if k), None) or (families[0] if families else None)
            kinds[i] = fam or default or "Devanagari"
            continue
        for cand in (before, after, _LATIN_KIND, default):
            if cand is not None and _fits(cand, ch):
                kinds[i] = cand
                break
        else:
            kinds[i] = _LATIN_KIND
    out: list[tuple[str, str]] = []
    for ch, kind in zip(text, kinds):
        if out and out[-1][0] == kind:
            out[-1] = (kind, out[-1][1] + ch)
        else:
            out.append((kind, ch))  # type: ignore[arg-type]
    return out  # type: ignore[return-value]


class Typesetter:
    """Measure, fit, wrap and draw mixed-script strings on one canvas."""

    def __init__(self, canvas: Canvas, lang: str = "en") -> None:
        self.c = canvas
        self.default = LANG_FAMILY.get(lang)
        self._parts: dict[tuple[str, float, bool], list[tuple[str, str, float]]] = {}

    def _layout(self, text: str, size: float, bold: bool) -> list[tuple[str, str, float]]:
        key = (text, size, bold)
        if key not in self._parts:
            parts = []
            for kind, chunk in runs(text, self.default):
                if kind == _LATIN_KIND:
                    font = LATIN[bold]
                    parts.append((font, chunk, pdfmetrics.stringWidth(chunk, font, size)))
                    continue
                font = font_name(kind, bold)
                shaped = shapeStr(chunk, font, size)
                if isinstance(shaped, ShapedStr):
                    width = sum(sd.x_advance for sd in shaped.__shapeData__) * size / 1000
                else:
                    width = pdfmetrics.stringWidth(chunk, font, size)
                parts.append((font, shaped, width))
            self._parts[key] = parts
        return self._parts[key]

    def width(self, text: str, size: float, bold: bool = False) -> float:
        return sum(w for _, _, w in self._layout(text, size, bold))

    def draw(self, x: float, y: float, text: str, size: float, bold: bool = False, align: str = "left") -> float:
        parts = self._layout(text, size, bold)
        total = sum(w for _, _, w in parts)
        if align == "right":
            x -= total
        elif align == "center":
            x -= total / 2
        for font, chunk, w in parts:
            self.c.setFont(font, size)
            self.c.drawString(x, y, chunk)
            x += w
        return total

    def fit(self, text: str, size: float, max_width: float, bold: bool = False) -> str:
        """``text`` if it fits, else shortened (whole words first) with an ellipsis."""
        if self.width(text, size, bold) <= max_width:
            return text
        words = text.split(" ")
        while len(words) > 1 and self.width(" ".join(words) + "…", size, bold) > max_width:
            words.pop()
        cut = " ".join(words)
        while cut and self.width(cut + "…", size, bold) > max_width:
            cut = cut[:-1]
            while cut and unicodedata.category(cut[-1]) in ("Mn", "Mc"):  # never leave a dangling sign
                cut = cut[:-1]
        return cut.rstrip(" ,;:·") + "…"

    def wrap(self, text: str, size: float, max_width: float, bold: bool = False,
             max_lines: int | None = None, sep: str = " ") -> list[str]:
        """Greedy wrap at ``sep``; overflow beyond ``max_lines`` (or one over-long word) gets an ellipsis."""
        lines: list[str] = []
        cur = ""
        for word in text.split(sep):
            cand = f"{cur}{sep}{word}" if cur else word
            if cur and self.width(cand, size, bold) > max_width:
                lines.append(cur)
                cur = word
            else:
                cur = cand
        if cur:
            lines.append(cur)
        if max_lines and len(lines) > max_lines:
            lines = lines[:max_lines - 1] + [sep.join(lines[max_lines - 1:])]
        return [self.fit(line, size, max_width, bold) for line in lines]

    def shrink(self, text: str, size: float, max_width: float, bold: bool = False,
               min_size: float = 7.0) -> float:
        """Largest font size <= ``size`` (0.5 pt steps, not below ``min_size``) at which ``text`` fits."""
        while size > min_size and self.width(text, size, bold) > max_width:
            size -= 0.5
        return size
