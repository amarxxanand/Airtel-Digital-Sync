"""K01-K12 Smart KYC benchmark against the team's own adjudicated expected results (not the judges' key).

Usage (from backend/):  .venv/bin/python -m scripts.run_kyc_benchmark [K01 K02 ...] [--json]
Exits non-zero when any specimen's decision, required/forbidden anomaly codes or
expected fields differ from tests/fixtures/kyc_expected.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv: list[str]) -> int:
    from app.kyc.service import benchmark

    as_json = "--json" in argv
    ids = [a.upper() for a in argv if not a.startswith("--")] or None
    b = benchmark(ids)
    if as_json:
        print(json.dumps(b, indent=2, default=str))
        return 0 if b["passed"] == b["total"] else 1
    print(f"{'ID':<4} {'EXPECTED':<15} {'ACTUAL':<15} {'OK':<4} {'MS':>6}  ANOMALY CODES")
    print("-" * 110)
    for r in b["rows"]:
        ok = "yes" if r["pass"] else "NO"
        print(f"{r['applicant_id']:<4} {str(r['expected_decision']):<15} {r['actual_decision']:<15} {ok:<4} "
              f"{r['elapsed_ms']:>6}  {', '.join(r['anomaly_codes']) or '-'}")
        for c in r["required_missing"]:
            print(f"       missing required code: {c}")
        for c in r["forbidden_present"]:
            print(f"       forbidden code present: {c}")
        for m in r["field_mismatches"]:
            print(f"       field {m['doc_type']}.{m['field']}: expected {m['expected']!r} got {m['actual']!r}")
    print("-" * 110)
    print(f"passed {b['passed']}/{b['total']}  decision accuracy {b['decision_accuracy']:.1%}  "
          f"field accuracy {b['field_accuracy']:.2%}  avg {b['avg_ms']} ms per 4-document application")
    return 0 if b["passed"] == b["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
