"""Image decoding + quality assessment + deskew + binarisation.

Raw bytes stay in memory: nothing here touches the filesystem.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import cv2
import numpy as np

BLUR_THRESHOLD = 100.0  # variance of Laplacian; clean specimens are ~900-1900
MIN_SHORT_SIDE = 500  # px; below this OCR becomes unreliable
ROTATION_INFO_DEG = 1.0
MAX_SKEW_DEG = 15.0
DESKEW_UPSCALE = 1.5

SUPPORTED_MIME = {
    "image/png": "png",
    "image/jpeg": "jpeg",
    "image/jpg": "jpeg",
    "image/webp": "webp",
    "application/pdf": "pdf",
}


class DecodeError(ValueError):
    """The upload is not a decodable image / PDF."""


@dataclass
class QualityReport:
    width: int
    height: int
    blur_variance: float
    is_blurry: bool
    low_resolution: bool
    skew_angle_deg: float
    deskewed: bool
    source_format: str
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def sniff_format(data: bytes) -> str | None:
    """Return png | jpeg | webp | pdf from magic bytes (never trust the client MIME)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.lstrip()[:5] == b"%PDF-":
        return "pdf"
    return None


def decode(data: bytes) -> tuple[np.ndarray, str]:
    """Decode PNG/JPEG/WEBP or the first page of a PDF (200 dpi) to a BGR array."""
    fmt = sniff_format(data)
    if fmt is None:
        raise DecodeError("Unsupported file type (use PNG, JPEG, WEBP or PDF)")
    if fmt == "pdf":
        try:
            try:
                import pymupdf as fitz
            except ImportError:  # pragma: no cover - older PyMuPDF
                import fitz

            with fitz.open(stream=data, filetype="pdf") as doc:
                if doc.page_count < 1:
                    raise DecodeError("PDF has no pages")
                pix = doc[0].get_pixmap(dpi=200, alpha=False)
                arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                img = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR) if pix.n == 3 else cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
                return img, fmt
        except DecodeError:
            raise
        except Exception as exc:  # pragma: no cover - corrupt pdf
            raise DecodeError(f"Could not read PDF: {exc}") from exc
    arr = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise DecodeError("Could not decode image")
    return img, fmt


def blur_variance(gray: np.ndarray) -> float:
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _text_mask(gray: np.ndarray) -> np.ndarray:
    """Binary mask (255 = ink) with page border / frame lines removed."""
    _, inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    h, w = inv.shape
    # Remove long straight structures (frames, rules) so they don't dominate.
    n, labels, stats, _ = cv2.connectedComponentsWithStats(inv, connectivity=8)
    mask = np.zeros_like(inv)
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if bw > 0.25 * w or bh > 0.25 * h:
            continue  # frame / border / long rule
        if area < 4:
            continue
        mask[labels == i] = 255
    return mask


def estimate_skew(gray: np.ndarray) -> float:
    """Estimate text skew in degrees (positive = counter-clockwise content rotation).

    Projection-profile search on the text mask (borders removed): the angle that
    maximises the variance of horizontal row sums aligns text lines with rows.
    """
    mask = _text_mask(gray)
    scale = 1000.0 / max(mask.shape)
    if scale < 1.0:
        mask = cv2.resize(mask, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    # Smear horizontally so words become line blobs.
    h, w = mask.shape
    center = (w / 2, h / 2)

    def score(angle: float) -> float:
        m = cv2.getRotationMatrix2D(center, angle, 1.0)
        rot = cv2.warpAffine(mask, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
        prof = rot.sum(axis=1, dtype=np.float64)
        return float(np.var(prof))

    best, best_s = 0.0, score(0.0)
    for a in np.arange(-MAX_SKEW_DEG, MAX_SKEW_DEG + 0.01, 1.0):
        s = score(float(a))
        if s > best_s:
            best, best_s = float(a), s
    lo = best - 1.0
    for a in np.arange(lo, best + 1.01, 0.1):
        s = score(float(a))
        if s > best_s:
            best, best_s = float(a), s
    # `best` is the rotation that *corrects* the page; report content skew = -best
    return round(-best, 2)


def rotate(img: np.ndarray, skew_deg: float) -> np.ndarray:
    """Rotate by -skew (correcting it), expanding the canvas, white fill."""
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), -skew_deg, 1.0)
    cos, sin = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    m[0, 2] += nw / 2 - w / 2
    m[1, 2] += nh / 2 - h / 2
    border = (255, 255, 255) if img.ndim == 3 else 255
    return cv2.warpAffine(img, m, (nw, nh), flags=cv2.INTER_LINEAR, borderValue=border)


def binarize(img: np.ndarray) -> np.ndarray:
    """Red channel (pink watermark ~ white there) + Otsu -> black text on white."""
    red = img[:, :, 2] if img.ndim == 3 else img
    _, bw = cv2.threshold(red, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return bw


@dataclass
class Prepared:
    report: QualityReport
    primary: np.ndarray | None  # OCR-ready binary image (None when unreadable)
    work: np.ndarray | None  # deskewed colour image (pre-binarisation)

    def variants(self) -> list[tuple[str, np.ndarray]]:
        """Alternative renderings for multi-pass OCR consensus.

        A rotated scan has been resampled twice (scan + deskew), so glyph shapes
        vary with scale/threshold; voting across renderings is more robust than
        trusting any single one.
        """
        if self.work is None:
            return []
        w = self.work
        up = cv2.resize(w, None, fx=DESKEW_UPSCALE, fy=DESKEW_UPSCALE, interpolation=cv2.INTER_CUBIC)
        red_up = up[:, :, 2] if up.ndim == 3 else up
        if self.report.deskewed:
            return [("red_x1.5", red_up), ("otsu_x1.0", binarize(w))]
        return [("red_x1.5", red_up), ("otsu_x1.5", binarize(up))]


def prepare(img: np.ndarray, source_format: str = "png") -> Prepared:
    """Quality report + deskew + OCR-ready binary image."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    h, w = gray.shape
    bv = blur_variance(gray)
    # Normalise the blur metric for very large scans (phone photos at 4000px).
    if max(h, w) > 2600:
        s = 1754.0 / max(h, w)
        bv = blur_variance(cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA))
    flags: list[str] = []
    is_blurry = bv < BLUR_THRESHOLD
    low_res = min(h, w) < MIN_SHORT_SIDE
    if is_blurry:
        flags.append("blurry")
    if low_res:
        flags.append("low_resolution")
    report = QualityReport(
        width=w,
        height=h,
        blur_variance=round(bv, 1),
        is_blurry=is_blurry,
        low_resolution=low_res,
        skew_angle_deg=0.0,
        deskewed=False,
        source_format=source_format,
        flags=flags,
    )
    if is_blurry:
        return Prepared(report, None, None)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    skew = estimate_skew(gray)
    report.skew_angle_deg = skew
    work = img
    primary_src = img
    if abs(skew) > ROTATION_INFO_DEG:
        work = rotate(img, skew)
        # A rotated scan has already been resampled once; upscaling before
        # binarisation recovers thin strokes (e.g. 'l' vs '!').
        primary_src = cv2.resize(work, None, fx=DESKEW_UPSCALE, fy=DESKEW_UPSCALE, interpolation=cv2.INTER_CUBIC)
        report.deskewed = True
        report.flags.append("rotated")
    return Prepared(report, binarize(primary_src), work)


def assess_and_prepare(img: np.ndarray, source_format: str = "png") -> tuple[QualityReport, np.ndarray | None]:
    p = prepare(img, source_format)
    return p.report, p.primary


def angle_hint(skew: float) -> str:
    direction = "anticlockwise" if skew > 0 else "clockwise"
    return f"{abs(skew):.1f} degrees {direction}"


