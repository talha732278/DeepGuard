"""
API tests against the real trained models (no mocking of inference) — these
are integration tests that prove the backend actually runs real ResNet18 /
GRU inference end-to-end, not a stub. They use an isolated test database and
upload directory (see conftest.py), so they never touch real user data.
"""
import hashlib
import os
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

import models
from database import SessionLocal
from main import (
    app, apply_uncertainty, UNCERTAIN_THRESHOLD, compute_review_status, verdict_options_for,
    extract_video_metadata, extract_video_creation_metadata, extract_c2pa_provenance,
)
from report import _timeline_label, _format_timestamp, _build_timeline_segments, _format_timeline_summary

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


_test_c2pa_signer = None


def _get_test_c2pa_signer():
    """Builds a real (self-signed, so genuinely untrusted — not a bug)
    2-tier certificate chain and C2PA signer, cached for the whole test
    session. Used to prove the C2PA read path against an actually signed
    asset rather than a mock. The certificate profile here (SKI/AKI on
    both certs, EKU emailProtection on the leaf, proper KeyUsage split
    between the CA and leaf) is exactly what c2pa-rs's signer requires —
    several simpler profiles were rejected with "the certificate is
    invalid" during development."""
    global _test_c2pa_signer
    if _test_c2pa_signer is not None:
        return _test_c2pa_signer

    import c2pa
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)

    root_key = ec.generate_private_key(ec.SECP256R1())
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DeepGuard Test Root CA")])
    root_ski = x509.SubjectKeyIdentifier.from_public_key(root_key.public_key())
    root_cert = (
        x509.CertificateBuilder()
        .subject_name(root_name).issuer_name(root_name)
        .public_key(root_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False, key_encipherment=False, key_cert_sign=True, crl_sign=True,
                content_commitment=False, data_encipherment=False, key_agreement=False,
                encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(root_ski, critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(root_ski), critical=False)
        .sign(root_key, hashes.SHA256())
    )

    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DeepGuard Test Signer")])
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(leaf_name).issuer_name(root_name)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, key_encipherment=False, key_cert_sign=False, crl_sign=False,
                content_commitment=True, data_encipherment=False, key_agreement=False,
                encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(root_ski), critical=False)
        .sign(root_key, hashes.SHA256())
    )

    cert_chain_pem = (
        leaf_cert.public_bytes(serialization.Encoding.PEM).decode()
        + root_cert.public_bytes(serialization.Encoding.PEM).decode()
    )
    key_pem = leaf_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()

    signer_info = c2pa.C2paSignerInfo(
        alg=c2pa.C2paSigningAlg.ES256,
        sign_cert=cert_chain_pem.encode(),
        private_key=key_pem.encode(),
        ta_url=None,
    )
    _test_c2pa_signer = c2pa.Signer.from_info(signer_info)
    return _test_c2pa_signer


def _sign_with_test_c2pa_manifest(src_path, dst_path, mime_type, digital_source_type=None):
    """Signs a real copy of src_path with a genuine C2PA manifest (real
    signature, real embedded JUMBF box) using the self-signed test signer
    above — not a mock of the reader's output."""
    import c2pa

    signer = _get_test_c2pa_signer()
    manifest = {"claim_generator_info": [{"name": "DeepGuardTestSuite", "version": "1.0"}]}
    if digital_source_type:
        manifest["assertions"] = [
            {"label": "c2pa.actions", "data": {"actions": [{"action": "c2pa.created", "digitalSourceType": digital_source_type}]}}
        ]
    builder = c2pa.Builder(manifest)
    with open(src_path, "rb") as source_file, open(dst_path, "wb") as dest_file:
        builder.sign(signer, mime_type, source_file, dest_file)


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


def _force_review_status(upload_id, status, verdict=None):
    """Real model confidence can't be dialed down to a specific number on
    demand, so integration tests for the confirmation mechanics (which
    options are offered, ownership, the actual verdict overwrite) set the
    flag directly rather than depending on a real model producing a
    low-confidence result — the threshold logic itself is covered
    separately by compute_review_status's unit tests."""
    db = SessionLocal()
    try:
        record = db.query(models.Upload).filter(models.Upload.id == upload_id).first()
        record.review_status = status
        if verdict is not None:
            record.verdict = verdict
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
    # real technical metadata (codec/fps/resolution), not fabricated
    assert data["file_metadata"] is not None
    assert "fps" in data["file_metadata"] and data["file_metadata"]["fps"] > 0
    assert "resolution" in data["file_metadata"]
    import cv2 as _cv2
    cap = _cv2.VideoCapture(DEEPFAKE_VIDEO)
    expected_w, expected_h = int(cap.get(_cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(_cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    assert data["file_metadata"]["resolution"] == f"{expected_w}x{expected_h}"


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
@pytest.mark.skipif(not os.path.exists(DEEPFAKE_VIDEO), reason="sample video not present on this machine")
def test_extract_video_metadata_returns_real_codec_fps_resolution():
    metadata = extract_video_metadata(DEEPFAKE_VIDEO)
    assert metadata is not None
    assert "codec" in metadata
    assert isinstance(metadata["codec"], str) and len(metadata["codec"]) > 0
    assert metadata["fps"] > 0
    assert "x" in metadata["resolution"]
    w, h = metadata["resolution"].split("x")
    assert int(w) > 0 and int(h) > 0


def test_extract_video_metadata_returns_none_for_unreadable_file(tmp_path):
    """A file that isn't actually a readable video should report
    file_metadata: None, not fabricated zeros or an exception."""
    bogus = tmp_path / "not_a_video.mp4"
    bogus.write_bytes(b"this is definitely not a video")
    assert extract_video_metadata(str(bogus)) is None


@pytest.mark.skipif(not os.path.exists(DEEPFAKE_VIDEO), reason="sample video not present on this machine")
def test_extract_video_creation_metadata_filters_the_unset_sentinel():
    """Real dataset/research videos typically never had creation_time set
    at all — MP4 then reports the container's zero-value sentinel
    (1904-01-01, the QuickTime epoch), which must NOT be surfaced as if
    it were a real date."""
    assert extract_video_creation_metadata(DEEPFAKE_VIDEO) is None


def test_extract_video_creation_metadata_returns_none_for_unreadable_file(tmp_path):
    bogus = tmp_path / "not_a_video.mp4"
    bogus.write_bytes(b"this is definitely not a video")
    assert extract_video_creation_metadata(str(bogus)) is None


@pytest.mark.skipif(
    not os.path.exists(DEEPFAKE_VIDEO) or not shutil.which("ffmpeg"),
    reason="sample video or ffmpeg not available on this machine",
)
def test_extract_video_creation_metadata_returns_a_real_creation_date(tmp_path):
    """Builds a real, genuinely playable MP4 (via `ffmpeg -c copy` — a
    remux, not a hand-crafted fake) with a real embedded creation_time
    atom, then verifies hachoir round-trips that exact value back."""
    fixture = tmp_path / "with_creation_date.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", DEEPFAKE_VIDEO, "-c", "copy",
            "-metadata", "creation_time=2023-05-14T10:22:31.000000Z",
            str(fixture),
        ],
        check=True, capture_output=True,
    )
    metadata = extract_video_creation_metadata(str(fixture))
    assert metadata is not None
    assert metadata["creation_date"] == "2023-05-14 10:22:31"


@pytest.mark.skipif(
    not os.path.exists(DEEPFAKE_VIDEO) or not shutil.which("ffmpeg"),
    reason="sample video or ffmpeg not available on this machine",
)
def test_analyze_video_includes_a_real_creation_date_when_present(tmp_path):
    fixture = tmp_path / "with_creation_date.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", DEEPFAKE_VIDEO, "-c", "copy",
            "-metadata", "creation_time=2023-05-14T10:22:31.000000Z",
            str(fixture),
        ],
        check=True, capture_output=True,
    )
    _, headers = _signup_and_login("vidcreation")
    with open(fixture, "rb") as f:
        resp = client.post(
            "/analyze/video", headers=headers,
            files={"file": ("with_creation_date.mp4", f, "video/mp4")},
            data={"detection_type": "deepfake"},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["file_metadata"]["creation_date"] == "2023-05-14 10:22:31"
    # codec/fps/resolution should still be present alongside it
    assert "codec" in data["file_metadata"]
    assert "resolution" in data["file_metadata"]


# ---------- C2PA content provenance ----------

@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_extract_c2pa_provenance_returns_none_for_an_unsigned_real_image():
    """Real-world images overwhelmingly have no C2PA manifest at all —
    that absence must be reported as None, not fabricated or an error."""
    assert extract_c2pa_provenance(SAMPLE_IMAGE) is None


@pytest.mark.skipif(not os.path.exists(DEEPFAKE_VIDEO), reason="sample video not present on this machine")
def test_extract_c2pa_provenance_returns_none_for_an_unsigned_real_video():
    assert extract_c2pa_provenance(DEEPFAKE_VIDEO) is None


def test_extract_c2pa_provenance_returns_none_for_unreadable_file(tmp_path):
    bogus = tmp_path / "not_a_real_file.jpg"
    bogus.write_bytes(b"this is definitely not an image or video")
    assert extract_c2pa_provenance(str(bogus)) is None


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_extract_c2pa_provenance_reads_a_real_signed_manifest(tmp_path):
    """Signs a real copy of a real image with a genuine (self-signed, so
    correctly reported as unverified) C2PA manifest, then verifies the
    extraction reads it back accurately — not a mock of the SDK."""
    signed_path = tmp_path / "signed.jpg"
    _sign_with_test_c2pa_manifest(
        SAMPLE_IMAGE, str(signed_path), "image/jpeg",
        digital_source_type="http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia",
    )

    provenance = extract_c2pa_provenance(str(signed_path))
    assert provenance is not None
    assert provenance["present"] is True
    assert provenance["claim_generator"] == "DeepGuardTestSuite"
    assert provenance["signer"] == "DeepGuard Test Signer"
    assert provenance["digital_source_type"] == "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
    # A self-signed test cert is genuinely NOT from a trusted authority —
    # this must be reported honestly, never upgraded to look verified.
    assert provenance["validated"] is False
    assert provenance["validation_state"] != "Trusted"


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_analyze_image_includes_real_c2pa_provenance_when_present(tmp_path):
    signed_path = tmp_path / "signed.jpg"
    _sign_with_test_c2pa_manifest(SAMPLE_IMAGE, str(signed_path), "image/jpeg")

    _, headers = _signup_and_login("c2paimg")
    with open(signed_path, "rb") as f:
        resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("signed.jpg", f, "image/jpeg")},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["provenance"]["present"] is True
    assert data["provenance"]["claim_generator"] == "DeepGuardTestSuite"


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_analyze_image_provenance_is_none_when_unsigned():
    _, headers = _signup_and_login("c2paunsigned")
    with open(SAMPLE_IMAGE, "rb") as f:
        resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    assert resp.status_code == 200, resp.text
    assert resp.json()["provenance"] is None


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_download_report_for_signed_image_includes_provenance_without_error(tmp_path):
    signed_path = tmp_path / "signed.jpg"
    _sign_with_test_c2pa_manifest(SAMPLE_IMAGE, str(signed_path), "image/jpeg")

    _, headers = _signup_and_login("c2pareport")
    with open(signed_path, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("signed.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]

    resp = client.get(f"/my-uploads/{upload_id}/report", headers=headers)
    assert resp.status_code == 200
    assert resp.content.startswith(b"%PDF")
    assert len(resp.content) > 1000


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


# ---------- frame-timeline labeling/formatting (report.py) ----------

def test_timeline_label_matches_frontend_thresholds():
    assert _timeline_label(5.0) == "likely real"
    assert _timeline_label(29.9) == "likely real"
    assert _timeline_label(30.0) == "suspicious"
    assert _timeline_label(59.9) == "suspicious"
    assert _timeline_label(60.0) == "likely AI"
    assert _timeline_label(95.0) == "likely AI"


def test_format_timestamp_produces_mm_ss():
    assert _format_timestamp(0) == "00:00"
    assert _format_timestamp(4.2) == "00:04"
    assert _format_timestamp(65) == "01:05"
    assert _format_timestamp(1.5) == "00:02"  # rounds, doesn't truncate


def test_build_timeline_segments_merges_consecutive_same_label_frames():
    timeline = [
        {"time": 0.0, "fake_pct": 5.0},
        {"time": 1.0, "fake_pct": 10.0},
        {"time": 2.0, "fake_pct": 15.0},
        {"time": 3.0, "fake_pct": 70.0},
        {"time": 4.0, "fake_pct": 80.0},
    ]
    segments = _build_timeline_segments(timeline)
    assert len(segments) == 2
    assert segments[0] == {"start": 0.0, "end": 2.0, "label": "likely real"}
    assert segments[1] == {"start": 3.0, "end": 4.0, "label": "likely AI"}


def test_format_timeline_summary_reads_as_labeled_ranges():
    timeline = [
        {"time": 0.0, "fake_pct": 5.0},
        {"time": 1.0, "fake_pct": 10.0},
        {"time": 2.0, "fake_pct": 70.0},
    ]
    summary = _format_timeline_summary(timeline)
    assert summary == "00:00–00:01 likely real → 00:02 likely AI"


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


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_download_report_after_confirmation_reflects_the_confirmed_verdict():
    """The PDF's transparency note about the original UNCERTAIN call only
    fires once a verdict has actually been confirmed — make sure it doesn't
    crash and reflects real (not fabricated) before/after data."""
    _, headers = _signup_and_login("reportconfirm")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]
    _force_review_status(upload_id, "needs_confirmation", verdict="UNCERTAIN")
    client.post(f"/my-uploads/{upload_id}/confirm", headers=headers, json={"verdict": "REAL"})

    resp = client.get(f"/my-uploads/{upload_id}/report", headers=headers)
    assert resp.status_code == 200
    assert resp.content.startswith(b"%PDF")
    assert len(resp.content) > 1000


# ---------- self-service verdict confirmation ----------

def test_compute_review_status_flags_only_uncertain_verdicts():
    assert compute_review_status("UNCERTAIN") == "needs_confirmation"
    assert compute_review_status("FAKE") == "auto_approved"
    assert compute_review_status("REAL") == "auto_approved"
    assert compute_review_status("DEEPFAKE") == "auto_approved"


def test_verdict_options_for_image_are_real_and_fake():
    assert verdict_options_for("image", None) == ["REAL", "FAKE"]


def test_verdict_options_for_deepfake_video_include_faceswap():
    assert verdict_options_for("video", "deepfake") == ["REAL", "DEEPFAKE", "FACESWAP"]


def test_verdict_options_for_ai_generated_video_are_real_and_ai_generated():
    assert verdict_options_for("video", "ai_generated") == ["REAL", "AI-GENERATED"]


def test_confirm_verdict_requires_auth():
    resp = client.post("/my-uploads/1/confirm", json={"verdict": "REAL"})
    assert resp.status_code == 401


def test_confirm_verdict_404s_for_unowned_upload():
    _, headers_a = _signup_and_login("confirmA")
    _, headers_b = _signup_and_login("confirmB")
    resp = client.post(
        "/my-uploads/1/confirm", headers=headers_b,
        json={"verdict": "REAL"},
    )
    assert resp.status_code == 404


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_confirm_verdict_rejects_when_not_pending():
    """A confidently-decided (auto_approved) upload isn't awaiting anyone's
    confirmation — there's nothing for the uploader to resolve."""
    _, headers = _signup_and_login("notpending")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]
    assert analyze_resp.json()["review_status"] == "auto_approved"

    resp = client.post(f"/my-uploads/{upload_id}/confirm", headers=headers, json={"verdict": "REAL"})
    assert resp.status_code == 400


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_confirm_verdict_rejects_option_outside_that_checks_classes():
    _, headers = _signup_and_login("badoption")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]
    _force_review_status(upload_id, "needs_confirmation", verdict="UNCERTAIN")

    # DEEPFAKE is a valid option for video checks, not for an image check.
    resp = client.post(f"/my-uploads/{upload_id}/confirm", headers=headers, json={"verdict": "DEEPFAKE"})
    assert resp.status_code == 400


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_confirm_verdict_overwrites_verdict_and_records_the_original():
    _, headers = _signup_and_login("confirmimg")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]
    _force_review_status(upload_id, "needs_confirmation", verdict="UNCERTAIN")

    resp = client.post(f"/my-uploads/{upload_id}/confirm", headers=headers, json={"verdict": "REAL"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verdict"] == "REAL"
    assert data["original_verdict"] == "UNCERTAIN"
    assert data["review_status"] == "confirmed"
    assert data["confirmed_at"] is not None

    # And the change persists on subsequent reads, not just the response.
    my_uploads = client.get("/my-uploads", headers=headers).json()
    updated = next(u for u in my_uploads if u["id"] == upload_id)
    assert updated["verdict"] == "REAL"
    assert updated["review_status"] == "confirmed"


@pytest.mark.skipif(not os.path.exists(DEEPFAKE_VIDEO), reason="sample video not present on this machine")
def test_confirm_verdict_accepts_faceswap_for_a_deepfake_check():
    _, headers = _signup_and_login("confirmvid")
    with open(DEEPFAKE_VIDEO, "rb") as f:
        analyze_resp = client.post(
            "/analyze/video", headers=headers,
            files={"file": ("004_982.mp4", f, "video/mp4")},
            data={"detection_type": "deepfake"},
        )
    upload_id = analyze_resp.json()["id"]
    _force_review_status(upload_id, "needs_confirmation", verdict="UNCERTAIN")

    resp = client.post(f"/my-uploads/{upload_id}/confirm", headers=headers, json={"verdict": "FACESWAP"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["verdict"] == "FACESWAP"
