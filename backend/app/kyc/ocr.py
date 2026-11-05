"""Tesseract wrapper: words with boxes/confidence grouped into visual lines."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from app.core.config import get_settings


@dataclass
class Word:
    text: str
    x: int
    y: int
    w: int
    h: int
    conf: float

    @property
    def x2(self) -> int:
        return self.x + self.w

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


@dataclass
class Line:
    words: list[Word] = field(default_factory=list)

    @property
    def x(self) -> int:
        return min(w.x for w in self.words)

    @property
    def y(self) -> int:
        return min(w.y for w in self.words)

    @property
    def y2(self) -> int:
        return max(w.y + w.h for w in self.words)

    @property
    def cy(self) -> float:
        return (self.y + self.y2) / 2

    @property
    def height(self) -> float:
        return float(np.median([w.h for w in self.words]))

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def conf(self) -> float:
        cs = [w.conf for w in self.words if w.conf >= 0]
        return float(np.mean(cs)) if cs else 0.0

    def text_between(self, x_min: float = -1, x_max: float = 1e9) -> str:
        return " ".join(w.text for w in self.words if x_min <= w.x < x_max)


@lru_cache
def _pytesseract():
    import pytesseract

    cmd = get_settings().tesseract_cmd
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    return pytesseract


def engine_version() -> str | None:
    try:
        return str(_pytesseract().get_tesseract_version())
    except Exception:  # pragma: no cover - tesseract missing
        return None


def ocr_words(img: np.ndarray, psm: int = 6, lang: str = "eng") -> list[Word]:
    pt = _pytesseract()
    data = pt.image_to_data(img, lang=lang, config=f"--oem 1 --psm {psm}", output_type=pt.Output.DICT)
    words: list[Word] = []
    for i, txt in enumerate(data["text"]):
        t = (txt or "").strip()
        if not t:
            continue
        words.append(
            Word(
                text=t,
                x=int(data["left"][i]),
                y=int(data["top"][i]),
                w=int(data["width"][i]),
                h=int(data["height"][i]),
                conf=float(data["conf"][i]),
            )
        )
    return words


def group_lines(words: list[Word]) -> list[Line]:
    """Cluster words into lines by vertical centre (robust to tesseract's block order)."""
    if not words:
        return []
    words = sorted(words, key=lambda w: (w.cy, w.x))
    lines: list[Line] = []
    for w in words:
        placed = False
        for ln in reversed(lines[-4:]):
            tol = max(6.0, 0.55 * ln.height)
            if abs(ln.cy - w.cy) <= tol:
                ln.words.append(w)
                placed = True
                break
        if not placed:
            lines.append(Line([w]))
    for ln in lines:
        ln.words.sort(key=lambda w: w.x)
    lines.sort(key=lambda ln: ln.cy)
    return lines


def ocr_lines(img: np.ndarray, psm: int = 6) -> list[Line]:
    return group_lines(ocr_words(img, psm=psm))
