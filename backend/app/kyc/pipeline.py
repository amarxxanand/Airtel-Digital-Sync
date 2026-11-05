"""Per-document pipeline: bytes -> quality -> OCR -> type detection -> fields.

Everything happens in memory; the caller decides what (if anything) to persist.
"""

from __future__ import annotations

import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from app.kyc import classify, ocr, parsers, preprocess, validators


@dataclass
class DocResult:
    doc_type: str  # slot the user uploaded into
    detected_type: str | None = None
    type_confidence: float = 0.0
    quality: dict = field(default_factory=dict)
    readable: bool = True
    error: str | None = None
    fields: dict[str, str | None] = field(default_factory=dict)
    raw_fields: dict[str, str] = field(default_factory=dict)
    confidence: dict[str, float] = field(default_factory=dict)
    ocr_conf: float = 0.0
    elapsed_ms: int = 0

    @property
    def wrong_type(self) -> bool:
        return self.readable and self.detected_type is not None and self.detected_type != self.doc_type


def _identifier_ok(doc_type: str, fields: dict[str, str | None]) -> bool:
    if doc_type == "gst_certificate":
        g = fields.get("gstin") or ""
        return validators.gstin_format_valid(g) and validators.gstin_checksum_valid(g)
    if doc_type == "udyam_certificate":
        u = fields.get("udyam_number")
        return u is None or validators.udyam_format_valid(u)
    if doc_type == "signatory_id":
        return validators.syn_id_valid(fields.get("id_number") or "")
    return True


def _valid_value(fld: str, value: str) -> bool:
    if fld == "gstin":
        return validators.gstin_format_valid(value) and validators.gstin_checksum_valid(value)
    if fld == "udyam_number":
        return validators.udyam_format_valid(value)
    if fld == "id_number":
        return validators.syn_id_valid(value)
    return True


def fuse(extractions: list[parsers.Extraction]) -> parsers.Extraction:
    """Field-wise consensus across OCR passes (first pass wins ties).

    Identifiers prefer readings that pass their structural/checksum test.
    """
    base = extractions[0]
    out = parsers.Extraction(base.doc_type, dict(base.fields), dict(base.raw), dict(base.confidence))
    for fld in base.fields:
        vals = [(k, ex.fields.get(fld)) for k, ex in enumerate(extractions) if ex.fields.get(fld)]
        if not vals:
            continue
        valid = [(k, v) for k, v in vals if _valid_value(fld, v)]
        pool = valid or vals
        counts = Counter(v for _k, v in pool)
        best = max(pool, key=lambda kv: (counts[kv[1]], -kv[0]))
        k = best[0]
        out.fields[fld] = best[1]
        out.raw[fld] = extractions[k].raw.get(fld, "")
        out.confidence[fld] = extractions[k].confidence.get(fld, 0.0)
    return out


def process_document(doc_type: str, data: bytes) -> DocResult:
    t0 = time.perf_counter()
    res = DocResult(doc_type=doc_type)

    def done() -> DocResult:
        res.elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return res

    try:
        img, fmt = preprocess.decode(data)
    except preprocess.DecodeError as exc:
        res.readable, res.error = False, str(exc)
        return done()
    prep = preprocess.prepare(img, fmt)
    res.quality = prep.report.to_dict()
    if prep.primary is None:
        res.readable, res.error = False, "blurry"
        return done()
    lines = ocr.ocr_lines(prep.primary, psm=6)
    detected, conf = classify.detect_doc_type(lines)
    if detected is None:
        # Fallback: sparse-text segmentation copes better with photos / odd layouts.
        alt = ocr.ocr_lines(prep.primary, psm=11)
        d2, c2 = classify.detect_doc_type(alt)
        if d2 is not None:
            lines, detected, conf = alt, d2, c2
    res.detected_type, res.type_confidence = detected, conf
    confs = [w.conf for ln in lines for w in ln.words if w.conf >= 0]
    res.ocr_conf = round(sum(confs) / len(confs) / 100.0, 3) if confs else 0.0
    parse_as = detected or doc_type
    ex = parsers.extract_fields(parse_as, lines)
    passes = 1
    if detected == doc_type and (
        prep.report.deskewed or not _identifier_ok(parse_as, ex.fields) or parsers.missing_required(ex)
    ):
        # Multi-pass consensus over alternative renderings.
        exs = [ex]
        for _name, variant in prep.variants():
            exs.append(parsers.extract_fields(parse_as, ocr.ocr_lines(variant, psm=6)))
        passes = len(exs)
        ex = fuse(exs)
    res.quality["ocr_passes"] = passes
    res.fields, res.raw_fields, res.confidence = ex.fields, ex.raw, ex.confidence
    return done()


def process_many(docs: dict[str, bytes]) -> dict[str, DocResult]:
    """Process several documents in parallel (tesseract runs out-of-process)."""
    if not docs:
        return {}
    with ThreadPoolExecutor(max_workers=min(4, len(docs))) as pool:
        futs = {dt: pool.submit(process_document, dt, data) for dt, data in docs.items()}
        return {dt: f.result() for dt, f in futs.items()}
