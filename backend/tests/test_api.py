"""
API tests against the real trained models (no mocking of inference) — these
are integration tests that prove the backend actually runs real ResNet18 /
GRU inference end-to-end, not a stub. They use an isolated test database and
upload directory (see conftest.py), so they never touch real user data.
"""
import hashlib
import os

import pytest
from fastapi.testclient import TestClient

import models
from database import SessionLocal
from main import app, apply_uncertainty, UNCERTAIN_THRESHOLD, compute_review_status

client = TestClient(app)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SAMPLE_IMAGE = os.path.join(PROJECT_ROOT, "sample_data", "fake", "fake_10.jpg")
DEEPFAKE_VIDEO = os.path.join(
    PROJECT_ROOT, "video_datasets", "FaceForensics", "manipulated_sequences",
    "FaceSwap", "c23", "videos", "004_982.mp4",
)
REAL_VIDEO = os.path.join(
    PROJECT_ROOT, "video_datasets", "FaceForensics", "original_sequences",
    "youtube", "c23", "videos", "010.mp4",
)
AI_GENERATED_VIDEO = os.path.join(
    PROJECT_ROOT, "video_datasets", "DeepAction", "fake", "BDAnimateDiffLightning_12_e.mp4",
)
IMAGE_CHECKPOINT = os.path.join(PROJECT_ROOT, "checkpoints", "best_model.pth")


def _make_image_with_exif(path):
    """Builds a real JPEG with real, readable EXIF (camera, capture time,
    GPS) so the metadata-extraction path can be tested against genuine
    tag data rather than a mock."""
    from PIL import Image
    from PIL.TiffImagePlugin import IFDRational

    img = Image.new("RGB", (200, 150), color=(120, 40, 200))
    exif = Image.Exif()
    exif[271] = "Apple"  # Make
    exif[272] = "iPhone 13 Pro"  # Model
    exif[305] = "TestSoftware"  # Software
    exif_ifd = exif.get_ifd(0x8769)
    exif_ifd[36867] = "2023:05:14 10:22:31"  # DateTimeOriginal
    exif_ifd[42036] = "iPhone back camera"  # LensModel
    gps_ifd = exif.get_ifd(0x8825)
    gps_ifd[1] = "N"
    gps_ifd[2] = (IFDRational(31, 1), IFDRational(31, 1), IFDRational(1234, 100))
    gps_ifd[3] = "E"
    gps_ifd[4] = (IFDRational(74, 1), IFDRational(21, 1), IFDRational(5678, 100))
    img.save(path, exif=exif.tobytes())
    return str(path)


def _unique_email(tag):
    return f"pytest_{tag}_{os.urandom(4).hex()}@example.com"


def _signup_and_login(tag="user", password="TestPass123"):
    email = _unique_email(tag)
    resp = client.post("/signup", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    resp = client.post("/login", data={"username": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return email, {"Authorization": f"Bearer {token}"}


def _signup_admin_and_login(monkeypatch, tag="admin", password="AdminPass123"):
    email = _unique_email(tag)
    monkeypatch.setenv("ADMIN_EMAILS", email)
    return _signup_and_login_with_email(email, password)


def _signup_and_login_with_email(email, password):
    resp = client.post("/signup", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    resp = client.post("/login", data={"username": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return email, {"Authorization": f"Bearer {token}"}


def _force_review_status(upload_id, status):
    """Real model confidence can't be dialed down to a specific number on
    demand, so integration tests for the review-queue mechanics (listing,
    approve/reject, isolation) set the flag directly rather than depending
    on a real model producing a low-confidence result — the threshold logic
    itself is covered separately by compute_review_status's unit tests."""
    db = SessionLocal()
    try:
        record = db.query(models.Upload).filter(models.Upload.id == upload_id).first()
        record.review_status = status
        db.commit()
    finally:
        db.close()


# ---------- auth ----------

def test_signup_then_login_succeeds():
    email, headers = _signup_and_login("login")
    assert "Authorization" in headers


def test_signup_duplicate_email_rejected():
    email = _unique_email("dup")
    resp1 = client.post("/signup", json={"email": email, "password": "abc12345"})
    assert resp1.status_code == 200
    resp2 = client.post("/signup", json={"email": email, "password": "abc12345"})
    assert resp2.status_code == 400


def test_login_wrong_password_rejected():
    email = _unique_email("wrongpw")
    client.post("/signup", json={"email": email, "password": "correct-password"})
    resp = client.post("/login", data={"username": email, "password": "wrong-password"})
    assert resp.status_code == 401


def test_analyze_image_requires_auth():
    # Auth is checked before any file content, so this doesn't need a real
    # image or a loaded model — just proves the endpoint is auth-gated.
    resp = client.post("/analyze/image", files={"file": ("whatever.jpg", b"irrelevant bytes", "image/jpeg")})
    assert resp.status_code == 401


# ---------- real image analysis ----------

@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_analyze_image_real_model_inference():
    _, headers = _signup_and_login("img")
    with open(SAMPLE_IMAGE, "rb") as f:
        resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verdict"] in ("FAKE", "REAL")
    assert 0 <= data["confidence"] <= 100
    assert data["media_type"] == "image"
    assert data["detection_type"] == "ai_generated"
    assert set(data["class_scores"].keys()) == {"fake", "real"}
    assert abs(sum(data["class_scores"].values()) - 100) < 0.5
    assert data["heatmap_path"]
    assert data["explanation"]
    with open(SAMPLE_IMAGE, "rb") as f:
        expected_hash = hashlib.sha256(f.read()).hexdigest()
    assert data["file_hash"] == expected_hash
    assert data["timeline"] is None  # timeline only applies to video


@pytest.mark.skipif(not os.path.exists(IMAGE_CHECKPOINT), reason="image checkpoint not present on this machine")
def test_analyze_image_extracts_real_exif_metadata(tmp_path):
    image_path = _make_image_with_exif(tmp_path / "exif_test.jpg")
    _, headers = _signup_and_login("exif")
    with open(image_path, "rb") as f:
        resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("exif_test.jpg", f, "image/jpeg")},
        )
    assert resp.status_code == 200, resp.text
    meta = resp.json()["file_metadata"]
    assert meta is not None
    assert meta["camera_make"] == "Apple"
    assert meta["camera_model"] == "iPhone 13 Pro"
    assert meta["lens_model"] == "iPhone back camera"
    assert meta["software"] == "TestSoftware"
    assert meta["datetime_original"] == "2023:05:14 10:22:31"
    assert abs(meta["gps_latitude"] - 31.520094) < 0.001
    assert abs(meta["gps_longitude"] - 74.365772) < 0.001


@pytest.mark.skipif(not os.path.exists(IMAGE_CHECKPOINT), reason="image checkpoint not present on this machine")
def test_analyze_image_with_no_exif_reports_none_not_fabricated(tmp_path):
    """An image with no EXIF at all should report file_metadata: null, not
    a fabricated/default value — the absence itself is the honest signal."""
    from PIL import Image
    plain_path = tmp_path / "no_exif.jpg"
    Image.new("RGB", (100, 100), color=(10, 200, 10)).save(plain_path)

    _, headers = _signup_and_login("noexif")
    with open(plain_path, "rb") as f:
        resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("no_exif.jpg", f, "image/jpeg")},
        )
    assert resp.status_code == 200, resp.text
    assert resp.json()["file_metadata"] is None


def test_analyze_image_rejects_non_image_file():
    _, headers = _signup_and_login("badimg")
    resp = client.post(
        "/analyze/image", headers=headers,
        files={"file": ("not_an_image.txt", b"this is definitely not an image", "text/plain")},
    )
    assert resp.status_code == 400
    assert "valid image" in resp.json()["detail"].lower()


# ---------- real video analysis ----------

@pytest.mark.skipif(not os.path.exists(DEEPFAKE_VIDEO), reason="sample video not present on this machine")
def test_analyze_video_deepfake_real_model_inference():
    _, headers = _signup_and_login("vid_deepfake")
    with open(DEEPFAKE_VIDEO, "rb") as f:
        resp = client.post(
            "/analyze/video", headers=headers,
            files={"file": ("004_982.mp4", f, "video/mp4")},
            data={"detection_type": "deepfake"},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verdict"] in ("DEEPFAKE", "FACESWAP", "REAL")
    assert data["detection_type"] == "deepfake"
    assert set(data["class_scores"].keys()) == {"deepfake", "faceswap", "real"}
    assert abs(sum(data["class_scores"].values()) - 100) < 0.5
    with open(DEEPFAKE_VIDEO, "rb") as f:
        expected_hash = hashlib.sha256(f.read()).hexdigest()
    assert data["file_hash"] == expected_hash
    assert isinstance(data["timeline"], list) and len(data["timeline"]) > 0
    for entry in data["timeline"]:
        assert set(entry.keys()) == {"time", "fake_pct"}
        assert entry["time"] >= 0
        assert 0 <= entry["fake_pct"] <= 100
    # timestamps should be non-decreasing across the sampled frames
    times = [e["time"] for e in data["timeline"]]
    assert times == sorted(times)


@pytest.mark.skipif(not os.path.exists(REAL_VIDEO), reason="sample video not present on this machine")
def test_analyze_video_real_footage_via_deepfake_check():
    """Sanity check: real (unmanipulated) footage should not always be
    flagged — verdict must at least be a legal class, not an error."""
    _, headers = _signup_and_login("vid_real")
    with open(REAL_VIDEO, "rb") as f:
        resp = client.post(
            "/analyze/video", headers=headers,
            files={"file": ("010.mp4", f, "video/mp4")},
            data={"detection_type": "deepfake"},
        )
    assert resp.status_code == 200, resp.text
    assert resp.json()["verdict"] in ("DEEPFAKE", "FACESWAP", "REAL")


@pytest.mark.skipif(not os.path.exists(AI_GENERATED_VIDEO), reason="sample video not present on this machine")
def test_analyze_video_ai_generated_real_model_inference():
    _, headers = _signup_and_login("vid_aigen")
    with open(AI_GENERATED_VIDEO, "rb") as f:
        resp = client.post(
            "/analyze/video", headers=headers,
            files={"file": ("BDAnimateDiffLightning_12_e.mp4", f, "video/mp4")},
            data={"detection_type": "ai_generated"},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verdict"] in ("AI-GENERATED", "REAL")
    assert data["detection_type"] == "ai_generated"
    assert set(data["class_scores"].keys()) == {"ai_generated", "real"}
    assert isinstance(data["timeline"], list) and len(data["timeline"]) > 0


def test_analyze_video_rejects_invalid_detection_type():
    # detection_type is validated before the file is even touched, so this
    # doesn't need a real video or a loaded model.
    _, headers = _signup_and_login("badtype")
    resp = client.post(
        "/analyze/video", headers=headers,
        files={"file": ("whatever.mp4", b"irrelevant bytes", "video/mp4")},
        data={"detection_type": "not_a_real_category"},
    )
    assert resp.status_code == 400
    assert "detection_type" in resp.json()["detail"]


def test_analyze_video_rejects_non_video_file():
    _, headers = _signup_and_login("badvid")
    resp = client.post(
        "/analyze/video", headers=headers,
        files={"file": ("not_a_video.txt", b"this is definitely not a video", "text/plain")},
        data={"detection_type": "deepfake"},
    )
    assert resp.status_code == 400
    assert "valid video" in resp.json()["detail"].lower()


# ---------- history ----------

@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_my_uploads_lists_analysis_history():
    _, headers = _signup_and_login("history")
    with open(SAMPLE_IMAGE, "rb") as f:
        client.post(
            "/analyze/image", headers=headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    resp = client.get("/my-uploads", headers=headers)
    assert resp.status_code == 200
    uploads = resp.json()
    assert isinstance(uploads, list)
    assert len(uploads) == 1
    assert uploads[0]["media_type"] == "image"


def test_my_uploads_requires_auth():
    resp = client.get("/my-uploads")
    assert resp.status_code == 401


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_my_uploads_isolated_per_user():
    _, headers_a = _signup_and_login("isoA")
    _, headers_b = _signup_and_login("isoB")
    with open(SAMPLE_IMAGE, "rb") as f:
        client.post("/analyze/image", headers=headers_a, files={"file": ("fake_10.jpg", f, "image/jpeg")})

    resp_a = client.get("/my-uploads", headers=headers_a)
    resp_b = client.get("/my-uploads", headers=headers_b)
    assert len(resp_a.json()) == 1
    assert len(resp_b.json()) == 0


# ---------- model transparency ----------

def test_model_transparency_is_public():
    resp = client.get("/model-transparency")
    assert resp.status_code == 200
    data = resp.json()
    assert "in_distribution" in data
    assert "df26_cross_generator" in data
    assert data["df26_cross_generator"]["models"]["deepfake_faceswap"]["macro_avg_roc_auc_pct"] < 55


# ---------- confidence-aware verdicts ----------

def test_apply_uncertainty_below_threshold_becomes_uncertain():
    assert apply_uncertainty("FAKE", UNCERTAIN_THRESHOLD - 0.01) == "UNCERTAIN"
    assert apply_uncertainty("REAL", 50.0) == "UNCERTAIN"
    assert apply_uncertainty("DEEPFAKE", 33.3) == "UNCERTAIN"


def test_apply_uncertainty_at_or_above_threshold_keeps_raw_verdict():
    assert apply_uncertainty("FAKE", UNCERTAIN_THRESHOLD) == "FAKE"
    assert apply_uncertainty("REAL", 99.9) == "REAL"
    assert apply_uncertainty("AI-GENERATED", 100.0) == "AI-GENERATED"


# ---------- downloadable PDF report ----------

@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_download_report_returns_a_real_pdf():
    _, headers = _signup_and_login("report")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]

    resp = client.get(f"/my-uploads/{upload_id}/report", headers=headers)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF")
    assert len(resp.content) > 1000  # not an empty/broken PDF


@pytest.mark.skipif(not os.path.exists(IMAGE_CHECKPOINT), reason="image checkpoint not present on this machine")
def test_download_report_for_image_with_exif_includes_metadata_without_error(tmp_path):
    """The PDF's FILE METADATA section only runs when EXIF is present —
    make sure it doesn't crash when there's real metadata to render."""
    image_path = _make_image_with_exif(tmp_path / "exif_test.jpg")
    _, headers = _signup_and_login("reportexif")
    with open(image_path, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("exif_test.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]

    resp = client.get(f"/my-uploads/{upload_id}/report", headers=headers)
    assert resp.status_code == 200
    assert resp.content.startswith(b"%PDF")
    assert len(resp.content) > 1000


@pytest.mark.skipif(not os.path.exists(DEEPFAKE_VIDEO), reason="sample video not present on this machine")
def test_download_report_for_video_includes_timeline_without_error():
    """The PDF generator has a frame-timeline section that only videos hit —
    make sure it doesn't crash when timeline data is actually present."""
    _, headers = _signup_and_login("reportvid")
    with open(DEEPFAKE_VIDEO, "rb") as f:
        analyze_resp = client.post(
            "/analyze/video", headers=headers,
            files={"file": ("004_982.mp4", f, "video/mp4")},
            data={"detection_type": "deepfake"},
        )
    upload_id = analyze_resp.json()["id"]

    resp = client.get(f"/my-uploads/{upload_id}/report", headers=headers)
    assert resp.status_code == 200
    assert resp.content.startswith(b"%PDF")
    assert len(resp.content) > 1000


def test_download_report_requires_auth():
    resp = client.get("/my-uploads/1/report")
    assert resp.status_code == 401


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_download_report_rejects_other_users_uploads():
    _, headers_a = _signup_and_login("reportA")
    _, headers_b = _signup_and_login("reportB")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers_a,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]

    resp = client.get(f"/my-uploads/{upload_id}/report", headers=headers_b)
    assert resp.status_code == 404


# ---------- human-review queue ----------

def test_compute_review_status_flags_only_uncertain_verdicts():
    assert compute_review_status("UNCERTAIN") == "needs_review"
    assert compute_review_status("FAKE") == "auto_approved"
    assert compute_review_status("REAL") == "auto_approved"
    assert compute_review_status("DEEPFAKE") == "auto_approved"


def test_signup_with_admin_email_grants_admin_access(monkeypatch):
    _, headers = _signup_admin_and_login(monkeypatch, "adminflag")
    resp = client.get("/me", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["is_admin"] is True


def test_signup_with_non_admin_email_is_not_admin(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "someone-else@example.com")
    _, headers = _signup_and_login("regularflag")
    resp = client.get("/me", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["is_admin"] is False


def test_me_requires_auth():
    resp = client.get("/me")
    assert resp.status_code == 401


def test_review_queue_requires_auth():
    resp = client.get("/admin/review-queue")
    assert resp.status_code == 401


def test_review_queue_requires_admin():
    _, headers = _signup_and_login("notadmin")
    resp = client.get("/admin/review-queue", headers=headers)
    assert resp.status_code == 403


def test_review_decision_requires_admin():
    _, headers = _signup_and_login("notadmin2")
    resp = client.post(
        "/admin/review-queue/1/decision", headers=headers,
        json={"decision": "approved"},
    )
    assert resp.status_code == 403


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_review_queue_lists_needs_review_uploads_for_admin(monkeypatch):
    user_email, user_headers = _signup_and_login("reviewee")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=user_headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]
    _force_review_status(upload_id, "needs_review")

    _, admin_headers = _signup_admin_and_login(monkeypatch, "reviewer")
    resp = client.get("/admin/review-queue", headers=admin_headers)
    assert resp.status_code == 200
    queue = resp.json()
    matching = [item for item in queue if item["id"] == upload_id]
    assert len(matching) == 1
    assert matching[0]["review_status"] == "needs_review"
    assert matching[0]["uploader_email"] == user_email


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_review_queue_does_not_list_auto_approved_uploads(monkeypatch):
    _, user_headers = _signup_and_login("confident")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=user_headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]
    _force_review_status(upload_id, "auto_approved")

    _, admin_headers = _signup_admin_and_login(monkeypatch, "reviewer4")
    resp = client.get("/admin/review-queue", headers=admin_headers)
    ids_in_queue = [item["id"] for item in resp.json()]
    assert upload_id not in ids_in_queue


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_admin_can_approve_a_pending_upload_and_it_leaves_the_queue(monkeypatch):
    _, user_headers = _signup_and_login("reviewee2")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=user_headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]
    _force_review_status(upload_id, "needs_review")

    _, admin_headers = _signup_admin_and_login(monkeypatch, "reviewer2")
    resp = client.post(
        f"/admin/review-queue/{upload_id}/decision", headers=admin_headers,
        json={"decision": "approved", "note": "Looks correct on manual check."},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["review_status"] == "approved"
    assert data["reviewed_by"] is not None
    assert data["review_note"] == "Looks correct on manual check."

    queue_resp = client.get("/admin/review-queue", headers=admin_headers)
    ids_in_queue = [item["id"] for item in queue_resp.json()]
    assert upload_id not in ids_in_queue

    my_uploads = client.get("/my-uploads", headers=user_headers).json()
    reviewed = next(u for u in my_uploads if u["id"] == upload_id)
    assert reviewed["review_status"] == "approved"


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_admin_can_reject_a_pending_upload(monkeypatch):
    _, user_headers = _signup_and_login("reviewee3")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=user_headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]
    _force_review_status(upload_id, "needs_review")

    _, admin_headers = _signup_admin_and_login(monkeypatch, "reviewer5")
    resp = client.post(
        f"/admin/review-queue/{upload_id}/decision", headers=admin_headers,
        json={"decision": "rejected"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["review_status"] == "rejected"


def test_review_decision_rejects_invalid_decision_value(monkeypatch):
    _, admin_headers = _signup_admin_and_login(monkeypatch, "reviewer3")
    resp = client.post(
        "/admin/review-queue/999999/decision", headers=admin_headers,
        json={"decision": "not_a_real_decision"},
    )
    assert resp.status_code == 400


def test_review_decision_404s_for_unknown_upload(monkeypatch):
    _, admin_headers = _signup_admin_and_login(monkeypatch, "reviewer6")
    resp = client.post(
        "/admin/review-queue/999999/decision", headers=admin_headers,
        json={"decision": "approved"},
    )
    assert resp.status_code == 404
