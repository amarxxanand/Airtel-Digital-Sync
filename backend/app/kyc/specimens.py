"""K01-K12 specimen suite: file discovery, expected answers, DB-free evaluation."""

from __future__ import annotations

import json
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import BACKEND_DIR
from app.core.data import ground_truth_path, kyc_documents_dir
from app.kyc import crosscheck, decision, pipeline
from app.schemas.kyc import DOC_TYPES

SPECIMEN_RE = re.compile(r"^(K\d{2})_(gst_certificate|udyam_certificate|signatory_id|address_proof)\.(png|jpe?g|webp|pdf)$")


def specimen_files() -> dict[str, dict[str, Path]]:
    out: dict[str, dict[str, Path]] = {}
    d = kyc_documents_dir()
    if not d.exists():
        return out
    for p in sorted(d.iterdir()):
        m = SPECIMEN_RE.match(p.name)
        if m:
            out.setdefault(m.group(1), {})[m.group(2)] = p
    return out


def _expected_from(data: Any) -> dict[str, Any]:
    """Accept {"K01": {...}} (test fixture) or {"applicants": [{"applicant_id": "K01", ...}]} (bundled data file)."""
    if isinstance(data, dict) and isinstance(data.get("applicants"), list):
        data = {a.get("applicant_id"): a for a in data["applicants"] if isinstance(a, dict)}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and re.fullmatch(r"K\d{2}", k) and isinstance(v, dict)}


@lru_cache
def expected() -> dict[str, Any]:
    """Team-adjudicated expected results, not the judges' key (tests/fixtures/kyc_expected.json, else data/ground_truth/kyc_team_adjudication.json).

    The Docker image ships without backend/tests, so production always reads the data file.
    """
    for p in (BACKEND_DIR / "tests" / "fixtures" / "kyc_expected.json", ground_truth_path("kyc_team_adjudication.json")):
        if p.exists():
            found = _expected_from(json.loads(p.read_text(encoding="utf-8")))
            if found:
                return found
    return {}


def load_specimen(applicant_id: str) -> dict[str, bytes]:
    files = specimen_files().get(applicant_id.upper())
    if not files:
        raise KeyError(applicant_id)
    return {dt: files[dt].read_bytes() for dt in DOC_TYPES if dt in files}


def evaluate(docs: dict[str, bytes]) -> dict[str, Any]:
    """Run the full pipeline (no persistence). Returns results, crosscheck, decision."""
    t0 = time.perf_counter()
    results = pipeline.process_many(docs)
    cc = crosscheck.run_crosscheck({dt: results.get(dt) for dt in DOC_TYPES})
    dec = decision.decide(cc.anomalies)
    return {"results": results, "crosscheck": cc, "decision": dec,
            "elapsed_ms": int((time.perf_counter() - t0) * 1000)}


def compare(applicant_id: str, ev: dict[str, Any]) -> dict[str, Any]:
    """Compare one evaluation with the oracle."""
    exp = expected().get(applicant_id, {})
    cc = ev["crosscheck"]
    codes = sorted({a.code for a in cc.anomalies})
    required = exp.get("required_anomaly_codes", [])
    forbidden = exp.get("forbidden_anomaly_codes", [])
    field_diffs = []
    for dt, fields in (exp.get("expected_fields") or {}).items():
        got = cc.fields.get(dt) or {}
        for f, val in fields.items():
            if got.get(f) != val:
                field_diffs.append({"doc_type": dt, "field": f, "expected": val, "actual": got.get(f)})
    missing = [c for c in required if c not in codes]
    present_forbidden = [c for c in forbidden if c in codes]
    ok = ev["decision"] == exp.get("expected_decision") and not missing and not present_forbidden and not field_diffs
    return {
        "applicant_id": applicant_id,
        "expected_decision": exp.get("expected_decision"),
        "actual_decision": ev["decision"],
        "anomaly_codes": codes,
        "required_missing": missing,
        "forbidden_present": present_forbidden,
        "field_mismatches": field_diffs,
        "fields_checked": sum(len(v) for v in (exp.get("expected_fields") or {}).values()),
        "pass": ok,
        "elapsed_ms": ev["elapsed_ms"],
        "planted_problem": exp.get("planted_problem_summary"),
    }


def run_benchmark(ids: list[str] | None = None) -> dict[str, Any]:
    rows = []
    for aid in ids or sorted(specimen_files()):
        ev = evaluate(load_specimen(aid))
        rows.append(compare(aid, ev))
    passed = sum(r["pass"] for r in rows)
    return {
        "total": len(rows),
        "passed": passed,
        "decision_accuracy": round(sum(r["expected_decision"] == r["actual_decision"] for r in rows) / len(rows), 3)
        if rows else 0.0,
        "field_accuracy": round(
            1 - sum(len(r["field_mismatches"]) for r in rows) / max(1, sum(r["fields_checked"] for r in rows)), 4),
        "avg_ms": int(sum(r["elapsed_ms"] for r in rows) / len(rows)) if rows else 0,
        "rows": rows,
    }
