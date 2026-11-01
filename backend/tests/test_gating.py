"""
Plan-based feature gating. Free accounts get the verdict, confidence and a
short explanation; the supporting evidence (heatmap, timeline, EXIF, C2PA,
fingerprint), the PDF report, geolocation, fact-check and Street View are
withheld SERVER-SIDE -- the browser never receives them, so a blur in the UI
cannot be bypassed from DevTools.
"""
import os
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import gating
import main
import models
import plans
from database import SessionLocal
from main import app

from test_api import _signup_and_login, _set_plan

client = TestClient(app)


# ---------- plan -> features ----------

def test_free_has_no_extra_features_and_starter_has_the_agreed_set():
    assert plans.features_for("free") == ()
    assert set(plans.features_for("starter")) == {"details", "report", "certificate", "geolocation", "fact_check"}
    assert "street_view" not in plans.features_for("starter")


def test_pro_and_team_add_street_view():
    assert "street_view" in plans.features_for("pro")
    assert set(plans.features_for("team")) == set(plans.features_for("pro"))


def test_every_feature_has_a_label_and_a_minimum_plan():
    all_features = {f for fs in plans.PLAN_FEATURES.values() for f in fs}
    assert all_features <= set(plans.FEATURE_LABELS)
    assert all_features <= set(plans.MIN_PLAN_FOR)


# ---------- shape_upload (pure) ----------

def _full_image_upload():
    return {
        "id": 7, "media_type": "image", "detection_type": "ai_generated",
        "verdict": "FAKE", "confidence": 93.2, "class_scores": {"fake": 93.2, "real": 6.8},
        "heatmap_path": "uploads/heatmap_a.jpg", "explanation": "Looks synthetic.",
        "file_hash": "abc123", "filename": "a.jpg",
        "timeline": [{"time": 0.0, "fake_pct": 80, "heatmap_path": "uploads/heatmap_a_frame0.jpg"}],
        "file_metadata": {"camera_make": "Apple"}, "provenance": {"claim_generator": "X"},
        "analysis_meta": {
            "model_version": "v9", "duration_seconds": 1.2, "file_size_bytes": 99, "face_count": 2,
            "compression": {"heavily_compressed": True, "estimated_jpeg_quality": 40},
            "people": [{"person": 1, "verdict": "FAKE", "confidence": 90.0, "thumbnail_path": "uploads/p1.jpg"}],
        },
        "audio_analysis": None, "uploaded_at": datetime.utcnow(),
    }


def test_locked_upload_keeps_the_verdict_and_removes_the_evidence():
    out = gating.shape_upload(_full_image_upload(), unlocked=False)
    assert out["verdict"] == "FAKE" and out["confidence"] == 93.2
    assert out["explanation"] == "Looks synthetic."
    assert out["class_scores"] == {"fake": 93.2, "real": 6.8}
    for field in ("heatmap_path", "timeline", "file_metadata", "provenance", "file_hash"):
        assert out[field] is None, field
    assert set(out["locked_sections"]) == {"visual_evidence", "metadata", "provenance", "fingerprint"}


def test_locked_upload_leaks_no_detail_anywhere_in_the_payload():
    text = str(gating.shape_upload(_full_image_upload(), unlocked=False))
    for secret in ("heatmap_a", "abc123", "Apple", "claim_generator", "uploads/p1.jpg", "duration_seconds", "estimated_jpeg_quality"):
        assert secret not in text, secret


def test_locked_upload_keeps_what_the_basic_view_needs():
    out = gating.shape_upload(_full_image_upload(), unlocked=False)
    assert out["analysis_meta"]["model_version"] == "v9"
    assert out["analysis_meta"]["compression"] == {"heavily_compressed": True}  # still drives the compression warning
    person = out["analysis_meta"]["people"][0]
    assert person["verdict"] == "FAKE" and "thumbnail_path" not in person


def test_locked_sections_depend_on_the_media_type_not_on_the_file():
    audio = {**_full_image_upload(), "media_type": "audio", "heatmap_path": None, "timeline": None,
             "file_metadata": None, "provenance": None}
    out = gating.shape_upload(audio, unlocked=False)
    assert set(out["locked_sections"]) == {"metadata", "fingerprint"}
    # A file with no EXIF/C2PA must look exactly like one that has them.
    bare = {**_full_image_upload(), "file_metadata": None, "provenance": None}
    assert gating.shape_upload(bare, unlocked=False)["locked_sections"] == out_sections_for_image()


def out_sections_for_image():
    return gating.shape_upload(_full_image_upload(), unlocked=False)["locked_sections"]


def test_unlocked_upload_keeps_everything_and_signs_the_image_urls():
    out = gating.shape_upload(_full_image_upload(), unlocked=True)
    assert out["locked_sections"] == []
    assert out["file_hash"] == "abc123" and out["file_metadata"] == {"camera_make": "Apple"}
    assert out["provenance"] == {"claim_generator": "X"}
    assert out["analysis_meta"]["duration_seconds"] == 1.2
    for url in (out["heatmap_path"], out["timeline"][0]["heatmap_path"],
                out["analysis_meta"]["people"][0]["thumbnail_path"]):
        assert url.startswith("/files/") and "sig=" in url and "exp=" in url


def test_the_main_heatmap_and_its_timeline_twin_get_the_identical_url():
    data = _full_image_upload()
    data["timeline"][0]["heatmap_path"] = data["heatmap_path"]
    out = gating.shape_upload(data, unlocked=True)
    assert out["timeline"][0]["heatmap_path"] == out["heatmap_path"]


def test_shape_upload_does_not_mutate_its_input():
    original = _full_image_upload()
    gating.shape_upload(original, unlocked=False)
    assert original["heatmap_path"] == "uploads/heatmap_a.jpg"
    assert original["analysis_meta"]["people"][0]["thumbnail_path"] == "uploads/p1.jpg"


# ---------- signed file URLs ----------

def _parse(url):
    from urllib.parse import urlparse, parse_qs
    parsed = urlparse(url)
    q = parse_qs(parsed.query)
    return parsed.path.rsplit("/", 1)[1], q["exp"][0], q["sig"][0]


def test_a_freshly_signed_url_verifies():
    name, exp, sig = _parse(gating.sign_file_url("uploads/heatmap_a.jpg"))
    assert name == "heatmap_a.jpg"
    assert gating.verify_file_signature(name, exp, sig)


def test_signature_rejects_tampering_expiry_and_garbage():
    name, exp, sig = _parse(gating.sign_file_url("heatmap_a.jpg"))
    assert not gating.verify_file_signature("heatmap_b.jpg", exp, sig)
    assert not gating.verify_file_signature(name, exp, "0" * len(sig))
    assert not gating.verify_file_signature(name, str(int(exp) + 999), sig)
    assert not gating.verify_file_signature(name, "not-a-number", sig)
    expired = gating.sign_file_url("heatmap_a.jpg", ttl_seconds=-5)
    assert not gating.verify_file_signature(*_parse(expired))


# ---------- /files and the removed public /uploads mount ----------

def _put_upload_file(name, content=b"fake-image-bytes"):
    path = os.path.join(main.UPLOAD_DIR, name)
    with open(path, "wb") as f:
        f.write(content)
    return path


def test_signed_file_url_serves_the_file():
    _put_upload_file("heatmap_served.jpg", b"JPEGDATA")
    url = gating.sign_file_url("heatmap_served.jpg")
    resp = client.get(url)
    assert resp.status_code == 200 and resp.content == b"JPEGDATA"


def test_unsigned_or_forged_file_requests_are_refused():
    _put_upload_file("heatmap_secret.jpg")
    assert client.get("/files/heatmap_secret.jpg").status_code in (403, 422)
    exp = int(time.time()) + 600
    assert client.get(f"/files/heatmap_secret.jpg?exp={exp}&sig=deadbeef").status_code == 403


def test_expired_signed_url_is_refused():
    _put_upload_file("heatmap_old.jpg")
    assert client.get(gating.sign_file_url("heatmap_old.jpg", ttl_seconds=-5)).status_code == 403


def test_path_traversal_cannot_escape_the_upload_directory():
    secret = os.path.join(os.path.dirname(main.UPLOAD_DIR), "outside_secret.txt")
    with open(secret, "w") as f:
        f.write("top secret")
    try:
        name = "../outside_secret.txt"
        exp = int(time.time()) + 600
        sig = gating._sign(f"{name}:{exp}")  # even a validly signed traversal name must be refused
        resp = client.get(f"/files/{name}?exp={exp}&sig={sig}")
        assert resp.status_code in (400, 403, 404)
        assert b"top secret" not in resp.content
    finally:
        os.remove(secret)


def test_signed_url_for_a_missing_file_is_a_404():
    assert client.get(gating.sign_file_url("does_not_exist.jpg")).status_code == 404


def test_uploads_are_no_longer_publicly_browsable():
    _put_upload_file("public_probe.jpg", b"x")
    assert client.get("/uploads/public_probe.jpg").status_code == 404


# ---------- /my-uploads redaction by plan ----------

def _add_upload(email, media_type="image"):
    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.email == email).first()
        row = models.Upload(
            user_id=user.id, file_path=os.path.join(main.UPLOAD_DIR, "g.jpg"), media_type=media_type,
            detection_type="ai_generated", verdict="FAKE", confidence=91.0,
            class_scores={"fake": 91.0, "real": 9.0}, heatmap_path=os.path.join(main.UPLOAD_DIR, "heatmap_g.jpg"),
            explanation="Synthetic.", file_hash="deadbeefcafe", file_metadata={"camera_make": "Apple"},
            provenance={"claim_generator": "DALL-E"}, analysis_meta={"model_version": "v1", "duration_seconds": 2.0},
        )
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.close()


def test_free_account_history_is_redacted():
    email, headers = _signup_and_login("gatefree", plan=None)
    _add_upload(email)
    item = client.get("/my-uploads", headers=headers).json()[0]
    assert item["verdict"] == "FAKE" and item["confidence"] == 91.0 and item["explanation"] == "Synthetic."
    assert item["heatmap_path"] is None and item["file_hash"] is None
    assert item["file_metadata"] is None and item["provenance"] is None
    assert "visual_evidence" in item["locked_sections"]
    assert "deadbeefcafe" not in client.get("/my-uploads", headers=headers).text


def test_starter_account_history_is_complete_with_signed_image_urls():
    email, headers = _signup_and_login("gatestarter", plan="starter")
    _add_upload(email)
    item = client.get("/my-uploads", headers=headers).json()[0]
    assert item["file_hash"] == "deadbeefcafe" and item["file_metadata"] == {"camera_make": "Apple"}
    assert item["provenance"] == {"claim_generator": "DALL-E"}
    assert item["heatmap_path"].startswith("/files/") and "sig=" in item["heatmap_path"]
    assert item["locked_sections"] == []


def test_past_due_subscription_keeps_access_but_cancelled_does_not():
    email, headers = _signup_and_login("gatestatus", plan="starter")
    _add_upload(email)
    _set_plan(email, "starter", status="past_due")
    assert client.get("/my-uploads", headers=headers).json()[0]["file_hash"] == "deadbeefcafe"
    _set_plan(email, "starter", status="canceled")
    assert client.get("/my-uploads", headers=headers).json()[0]["file_hash"] is None


def test_buying_credits_alone_does_not_unlock_the_details():
    email, headers = _signup_and_login("gatetopup", plan=None)
    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.email == email).first()
        import billing
        billing.grant(db, user, "topup", 50, "test top-up")
    finally:
        db.close()
    _add_upload(email)
    assert client.get("/my-uploads", headers=headers).json()[0]["file_hash"] is None


def test_upgrading_unlocks_results_made_while_on_the_free_plan():
    email, headers = _signup_and_login("gateupgrade", plan=None)
    _add_upload(email)
    assert client.get("/my-uploads", headers=headers).json()[0]["file_hash"] is None
    _set_plan(email, "starter")
    assert client.get("/my-uploads", headers=headers).json()[0]["file_hash"] == "deadbeefcafe"


# ---------- feature-gated endpoints ----------

def _credits(headers):
    return client.get("/me/credits", headers=headers).json()


def test_report_requires_a_paid_plan():
    email, headers = _signup_and_login("gatereport", plan=None)
    upload_id = _add_upload(email)
    resp = client.get(f"/my-uploads/{upload_id}/report", headers=headers)
    assert resp.status_code == 403 and "starter" in resp.json()["detail"].lower()


def test_report_gate_passes_for_starter():
    email, headers = _signup_and_login("gatereportok", plan="starter")
    upload_id = _add_upload(email)
    assert client.get(f"/my-uploads/{upload_id}/report", headers=headers).status_code != 403


def test_free_account_cannot_geolocate_and_is_not_charged():
    _, headers = _signup_and_login("gategeo", plan=None, grant_credits=False)
    before = _credits(headers)["total"]
    resp = client.post("/geolocate", headers=headers, files={"file": ("x.jpg", b"not even an image", "image/jpeg")})
    assert resp.status_code == 403
    assert _credits(headers)["total"] == before


def test_free_account_cannot_fact_check_and_is_not_charged(monkeypatch):
    _, headers = _signup_and_login("gatefact", plan=None, grant_credits=False)
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "e", "sources": [],
    })
    before = _credits(headers)["total"]
    resp = client.post("/fact-check", headers=headers, data={"claim": "water is wet"})
    assert resp.status_code == 403
    assert _credits(headers)["total"] == before


def test_starter_can_fact_check(monkeypatch):
    _, headers = _signup_and_login("gatefactok", plan="starter")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "e", "sources": [],
    })
    assert client.post("/fact-check", headers=headers, data={"claim": "water is wet"}).status_code == 200


def test_street_view_needs_pro_not_just_starter():
    _, starter = _signup_and_login("gatesvstarter", plan="starter")
    _, pro = _signup_and_login("gatesvpro", plan="pro")
    assert client.post("/geolocate/999999/verify", headers=starter).status_code == 403
    assert client.post("/geolocate/999999/verify", headers=pro).status_code == 404  # gate passed; no such check


# ---------- what the frontend is told about the account ----------

def test_me_credits_reports_plan_and_features():
    _, free = _signup_and_login("gatemecredits", plan=None)
    data = client.get("/me/credits", headers=free).json()
    assert data["plan"] == "free" and data["features"] == []
    _, pro = _signup_and_login("gatemecreditspro", plan="pro")
    data = client.get("/me/credits", headers=pro).json()
    assert data["plan"] == "pro" and "street_view" in data["features"] and "details" in data["features"]


def test_billing_plans_lists_each_plans_feature_labels():
    data = client.get("/billing/plans").json()
    by_id = {p["id"]: p for p in data["plans"]}
    assert plans.FEATURE_LABELS["report"] in by_id["starter"]["features"]
    assert plans.FEATURE_LABELS["street_view"] not in by_id["starter"]["features"]
    assert plans.FEATURE_LABELS["street_view"] in by_id["pro"]["features"]
