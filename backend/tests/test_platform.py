"""Platform smoke tests (core skeleton)."""

from app.core.privacy import mask_gstin, mask_id_number, mask_udyam, redact_text


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["reference_date"] == "2026-07-15"


def test_meta_lists_ten_languages(client):
    langs = client.get("/api/v1/meta").json()["languages"]
    assert len(langs) == 10


def test_masking_matches_spec_examples():
    assert mask_gstin("37NBLXS1145E1ZU") == "37NBL******E1ZU"
    assert mask_udyam("UDYAM-AP-00-5186772") == "UDYAM-AP-**-***6772"
    assert mask_id_number("SYN-ID-365512") == "SYN-ID-***512"
    text = redact_text("gstin 37NBLXS1145E1ZU udyam UDYAM-AP-00-5186772 phone 9876543210")
    assert "37NBLXS1145E1ZU" not in text and "5186772" not in text and "9876543210" not in text


def test_journey_tracking(db):
    from app.core.events import create_journey, get_journey, track_event

    j = create_journey(db, channel="web", language="hi")
    track_event(db, j.id, "needs_assessed", "profile_complete")
    db.commit()
    assert get_journey(db, j.id).current_stage == "needs_assessed"


def test_catalogue_loads():
    from app.core.data import gstin_registry, products, udyam_registry

    p = products()
    assert len(p) == 25
    assert p["P03"].city_tiers == [1]
    assert p["P11"].requires_one_of == ["P01", "P02", "P03"]
    assert gstin_registry()["37NBLXS1145E1ZU"]["status"] == "Active"
    assert "UDYAM-AP-00-5186772" in udyam_registry()


def test_prod_never_accepts_the_public_default_admin_token(monkeypatch):
    from app.core.config import DEFAULT_ADMIN_TOKEN, get_settings

    try:
        monkeypatch.setenv("UDYAM_ENV", "prod")
        monkeypatch.delenv("UDYAM_ADMIN_TOKEN", raising=False)
        get_settings.cache_clear()
        assert get_settings().admin_token != DEFAULT_ADMIN_TOKEN
        monkeypatch.setenv("UDYAM_ADMIN_TOKEN", "")  # docker compose passes an empty value when unset
        get_settings.cache_clear()
        assert len(get_settings().admin_token) == 32
        monkeypatch.setenv("UDYAM_ADMIN_TOKEN", "configured-secret")
        get_settings.cache_clear()
        assert get_settings().admin_token == "configured-secret"
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    assert get_settings().admin_token == DEFAULT_ADMIN_TOKEN  # test/dev keep the documented default
