"""K01-K12 specimen benchmark vs the adjudicated oracle (tests/fixtures/kyc_expected.json)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ORACLE = json.loads((Path(__file__).parent / "fixtures" / "kyc_expected.json").read_text(encoding="utf-8"))
IDS = sorted(k for k in ORACLE if k.startswith("K"))


@pytest.fixture(scope="module")
def evaluations(app):
    from app.kyc import specimens

    return {aid: specimens.evaluate(specimens.load_specimen(aid)) for aid in IDS}


@pytest.mark.parametrize("aid", IDS)
def test_decision_matches(evaluations, aid):
    assert evaluations[aid]["decision"] == ORACLE[aid]["expected_decision"]


@pytest.mark.parametrize("aid", IDS)
def test_required_and_forbidden_codes(evaluations, aid):
    codes = {a.code for a in evaluations[aid]["crosscheck"].anomalies}
    missing = set(ORACLE[aid]["required_anomaly_codes"]) - codes
    forbidden = set(ORACLE[aid]["forbidden_anomaly_codes"]) & codes
    assert not missing, f"{aid} missing {missing}"
    assert not forbidden, f"{aid} has forbidden {forbidden}"


@pytest.mark.parametrize("aid", IDS)
def test_expected_fields(evaluations, aid):
    got = evaluations[aid]["crosscheck"].fields
    diffs = []
    for dt, fields in ORACLE[aid]["expected_fields"].items():
        for f, v in fields.items():
            if (got.get(dt) or {}).get(f) != v:
                diffs.append((dt, f, v, (got.get(dt) or {}).get(f)))
    assert not diffs, diffs


def test_k12_has_only_info_anomalies(evaluations):
    assert all(a.severity == "INFO" for a in evaluations["K12"]["crosscheck"].anomalies)


def test_k06_suggests_registry_correction(evaluations):
    a = next(a for a in evaluations["K06"]["crosscheck"].anomalies if a.code == "GSTIN_TYPO_SUSPECTED")
    assert a.suggestion["gstin"] == "08YKZXS5189L1ZO"
    assert a.suggestion["same_business"] is True


def test_k05_autofills_udyam(evaluations):
    a = next(a for a in evaluations["K05"]["crosscheck"].anomalies if a.code == "UDYAM_DOC_MISSING")
    assert a.suggestion and a.suggestion["udyam_number"] == "UDYAM-KL-00-5521886"


def test_k01_no_udyam_autofill_for_other_city_namesake(evaluations):
    a = next(a for a in evaluations["K01"]["crosscheck"].anomalies if a.code == "UDYAM_NUMBER_MISSING")
    assert a.suggestion is None


def test_k11_remediation_names_cutoff_date(evaluations):
    a = next(a for a in evaluations["K11"]["crosscheck"].anomalies if a.code == "ADDRESS_PROOF_EXPIRED")
    assert "16 Apr 2026" in a.remediation and "257 days" in a.message


def test_every_anomaly_has_message_and_remediation(evaluations):
    for ev in evaluations.values():
        for a in ev["crosscheck"].anomalies:
            assert a.message and a.remediation and a.severity


def test_four_document_latency(evaluations):
    # Target: full 4-document verification < 5 s on a laptop.
    assert max(ev["elapsed_ms"] for ev in evaluations.values()) < 5000


def test_bundled_adjudication_file_loads_like_the_fixture():
    """The Docker image has no tests/ dir, so production reads data/ground_truth/kyc_team_adjudication.json."""
    from app.core.data import ground_truth_path
    from app.kyc.specimens import _expected_from

    bundled = _expected_from(json.loads(ground_truth_path("kyc_team_adjudication.json").read_text(encoding="utf-8")))
    assert sorted(bundled) == IDS
    for aid in IDS:
        assert bundled[aid]["expected_decision"] == ORACLE[aid]["expected_decision"]
        assert set(bundled[aid]["required_anomaly_codes"]) <= set(ORACLE[aid]["required_anomaly_codes"])
    assert _expected_from(ORACLE) == {k: v for k, v in ORACLE.items() if k in IDS}
