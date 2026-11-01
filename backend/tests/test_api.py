"""
API tests against the real trained models (no mocking of inference) — these
are integration tests that prove the backend actually runs real ResNet18 /
GRU inference end-to-end, not a stub. They use an isolated test database and
upload directory (see conftest.py), so they never touch real user data.
"""
import glob
import hashlib
import io
import math
import os
import shutil
import subprocess
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf
import torch
from fastapi.testclient import TestClient
from PIL import Image, ImageFilter

import billing
import models
from database import SessionLocal
from main import (
    app, assess_image_quality, assess_video_quality, compute_review_status, verdict_options_for,
    extract_video_metadata, extract_video_creation_metadata, extract_c2pa_provenance,
    extract_frames_from_video, face_detector, _has_face, _face_count, compute_user_stats,
    _model_version, estimate_jpeg_quality, assess_image_compression, assess_video_compression,
    audio_model, AUDIO_NORM_MEAN, AUDIO_SAMPLE_RATE,
    assess_audio_quality, predict_audio, build_audio_explanation,
    AUDIO_CONFIDENT_SPOOF_THRESHOLD,
    analyze_ai_generated_video, SYNTHETIC_VIDEO_THRESHOLD,
)
from report import (
    _timeline_label, _format_timestamp, _build_timeline_segments, _format_timeline_summary,
    _case_id_for, _upload_id_from_case_id, _verdict_label,
)

client = TestClient(app)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SAMPLE_IMAGE = os.path.join(PROJECT_ROOT, "sample_data", "fake", "fake_10.jpg")
BIRD_PHOTO = os.path.join(PROJECT_ROOT, "sample_data", "real", "real_5000.jpg")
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
needs_face_detector = pytest.mark.skipif(face_detector is None, reason="face detector model not present on this machine")
needs_audio_model = pytest.mark.skipif(
    audio_model is None or AUDIO_NORM_MEAN is None,
    reason="audio checkpoint/normalization stats not present on this machine",
)


def _make_sine_wav(path, seconds=4.0, freq=220.0, sr=AUDIO_SAMPLE_RATE):
    """A real, readable audio file with no dataset dependency — just
    enough for the endpoint's plumbing (shape of the response, DB
    round-trip) to be exercised; not a claim about what a real human
    voice vs. a spoofed one would score."""
    t = np.linspace(0, seconds, int(sr * seconds), endpoint=False)
    tone = (0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    sf.write(str(path), tone, sr)
    return str(path)


def _make_sine_m4a(path, seconds=4.0, freq=220.0, sr=AUDIO_SAMPLE_RATE):
    """A real M4A/AAC file (not just a renamed WAV) — transcoded from a sine
    tone via moviepy's bundled ffmpeg, the same mechanism already proven in
    ensure_soundfile_readable. soundfile/libsndfile cannot decode M4A at
    all (confirmed: 'M4A' is absent from sf.available_formats()), so this is
    the only way to get a file genuinely exercising that failure mode."""
    from moviepy import AudioFileClip
    wav_path = str(path) + ".source.wav"
    _make_sine_wav(wav_path, seconds=seconds, freq=freq, sr=sr)
    clip = AudioFileClip(wav_path)
    try:
        clip.write_audiofile(str(path), codec="aac", logger=None)
    finally:
        clip.close()
    os.remove(wav_path)
    return str(path)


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


def _unique_username(tag):
    return f"{tag}_{os.urandom(4).hex()}"


def _mark_verified(email):
    """Real email delivery isn't available in tests (no BREVO_API_KEY),
    so integration tests that need a logged-in user verify the account
    directly in the DB, same pattern as _force_review_status — the
    verification-link mechanics themselves are covered separately by the
    /verify-email and /resend-verification tests below."""
    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.email == email).first()
        user.is_verified = True
        db.commit()
    finally:
        db.close()


def _grant_test_credits(email, amount=1000):
    """Metered endpoints charge credits (billing.py), and a fresh account
    only has the 3 free signup credits. Most tests are about something
    else entirely and run several checks as one user, so by default they
    get a large top-up bucket; test_billing.py opts out to test the real
    3-credit starting state."""
    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.email == email).first()
        billing.grant(db, user, "topup", amount, "test fixture credits")
    finally:
        db.close()


def _disk_path(signed_url):
    """Heatmap fields in API responses are signed /files/ URLs (gating.py);
    map one back to the file it points at in the upload folder."""
    from urllib.parse import urlparse
    return os.path.join(main.UPLOAD_DIR, os.path.basename(urlparse(signed_url).path))


def _set_plan(email, plan, status="active"):
    """Give an account a subscription row directly. Plans gate the
    supporting evidence (heatmap, EXIF, C2PA, fingerprint), the PDF report
    and the extra tools (see gating.py); most tests are about something
    else and need the complete result, so by default they run as Pro.
    test_gating.py / test_billing.py opt into the free state with plan=None."""
    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.email == email).first()
        sub = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
        if plan is None:
            if sub:
                db.delete(sub)
        else:
            if not sub:
                sub = models.Subscription(user_id=user.id)
                db.add(sub)
            sub.plan, sub.interval, sub.status = plan, "month", status
        db.commit()
    finally:
        db.close()


def _signup_and_login(tag="user", password="TestPass123!", grant_credits=True, plan="pro"):
    email = _unique_email(tag)
    username = _unique_username(tag)
    resp = client.post("/signup", json={"email": email, "username": username, "password": password})
    assert resp.status_code == 200, resp.text
    _mark_verified(email)
    if grant_credits:
        _grant_test_credits(email)
    if plan:
        _set_plan(email, plan)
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
    resp1 = client.post("/signup", json={"email": email, "username": _unique_username("dup"), "password": "TestPass123!"})
    assert resp1.status_code == 200
    resp2 = client.post("/signup", json={"email": email, "username": _unique_username("dup"), "password": "TestPass123!"})
    assert resp2.status_code == 400


def test_signup_duplicate_username_rejected():
    username = _unique_username("dupname")
    resp1 = client.post("/signup", json={"email": _unique_email("dupname"), "username": username, "password": "TestPass123!"})
    assert resp1.status_code == 200
    resp2 = client.post("/signup", json={"email": _unique_email("dupname"), "username": username, "password": "TestPass123!"})
    assert resp2.status_code == 400
    assert "username" in resp2.json()["detail"].lower()


@pytest.mark.parametrize("bad_username", ["ab", "a" * 33, "has space", "has-dash", "has.dot"])
def test_signup_rejects_invalid_username(bad_username):
    resp = client.post(
        "/signup",
        json={"email": _unique_email("badname"), "username": bad_username, "password": "abc12345"},
    )
    assert resp.status_code == 422


@pytest.mark.parametrize("weak_password,missing", [
    ("short1!", "8 characters"),
    ("alllowercase123!", "uppercase"),
    ("ALLUPPERCASE123!", "lowercase"),
    ("NoDigitsHere!", "number"),
    ("NoSpecialChar123", "special character"),
])
def test_signup_rejects_a_password_missing_any_strength_rule(weak_password, missing):
    resp = client.post(
        "/signup",
        json={"email": _unique_email("weakpw"), "username": _unique_username("weakpw"), "password": weak_password},
    )
    assert resp.status_code == 400
    assert missing in resp.json()["detail"].lower()


def test_signup_accepts_a_password_meeting_every_rule():
    resp = client.post(
        "/signup",
        json={"email": _unique_email("strongpw"), "username": _unique_username("strongpw"), "password": "StrongPass123!"},
    )
    assert resp.status_code == 200


def test_reset_password_also_rejects_a_password_missing_a_strength_rule(monkeypatch):
    """/reset-password enforces the same full rule as /signup (unlike
    /me/change-password, which deliberately keeps the older length-only
    check — see test_change_password_accepts_a_new_password_weaker_than_signup_requires)."""
    sent = {}
    monkeypatch.setattr("main._send_reset_email", lambda to_email, token: sent.update(token=token))
    email, _ = _signup_and_login("resetweak")
    client.post("/forgot-password", json={"email": email})

    resp = client.post("/reset-password", json={"token": sent["token"], "new_password": "nouppercase123!"})
    assert resp.status_code == 400
    assert "uppercase" in resp.json()["detail"].lower()


def test_login_wrong_password_rejected():
    email = _unique_email("wrongpw")
    client.post("/signup", json={"email": email, "username": _unique_username("wrongpw"), "password": "CorrectPass123!"})
    _mark_verified(email)
    resp = client.post("/login", data={"username": email, "password": "wrong-password"})
    assert resp.status_code == 401


def test_login_blocked_before_email_verification():
    email = _unique_email("unverified")
    resp = client.post(
        "/signup",
        json={"email": email, "username": _unique_username("unverified"), "password": "TestPass123!"},
    )
    assert resp.status_code == 200
    resp = client.post("/login", data={"username": email, "password": "TestPass123!"})
    assert resp.status_code == 403
    assert "verify" in resp.json()["detail"].lower()


def test_verify_email_with_invalid_token_rejected():
    resp = client.post("/verify-email", json={"token": "not-a-real-token"})
    assert resp.status_code == 400


def test_verify_email_flow_unblocks_login(monkeypatch):
    sent = {}
    monkeypatch.setattr(
        "main._send_verification_email",
        lambda to_email, token: sent.update(to_email=to_email, token=token),
    )

    email = _unique_email("verifyflow")
    resp = client.post(
        "/signup",
        json={"email": email, "username": _unique_username("verifyflow"), "password": "TestPass123!"},
    )
    assert resp.status_code == 200
    assert sent["to_email"] == email

    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.email == email).first()
        assert user.is_verified is False
        from main import _hash_token
        assert user.verification_token_hash == _hash_token(sent["token"])
    finally:
        db.close()

    resp = client.post("/verify-email", json={"token": sent["token"]})
    assert resp.status_code == 200

    resp = client.post("/login", data={"username": email, "password": "TestPass123!"})
    assert resp.status_code == 200


def test_verify_email_is_idempotent_for_a_still_valid_token(monkeypatch):
    """Real-world verification links get hit more than once — corporate
    mail-security scanners (Safe Links, Proofpoint, etc.) pre-fetch links
    in emails before the user ever clicks, and this was caught live via
    React StrictMode double-invoking the frontend's verify effect. The
    second, legitimate hit must not 400 just because the first one already
    consumed the token."""
    sent = {}
    monkeypatch.setattr(
        "main._send_verification_email",
        lambda to_email, token: sent.update(token=token),
    )
    email = _unique_email("doubleverify")
    resp = client.post(
        "/signup",
        json={"email": email, "username": _unique_username("doubleverify"), "password": "TestPass123!"},
    )
    assert resp.status_code == 200

    resp1 = client.post("/verify-email", json={"token": sent["token"]})
    resp2 = client.post("/verify-email", json={"token": sent["token"]})
    assert resp1.status_code == 200
    assert resp2.status_code == 200


def test_resend_verification_for_unknown_email_404s():
    resp = client.post("/resend-verification", json={"email": "no-such-account@example.com"})
    assert resp.status_code == 404


def test_resend_verification_for_already_verified_account_is_a_noop():
    email, _ = _signup_and_login("resendverified")
    resp = client.post("/resend-verification", json={"email": email})
    assert resp.status_code == 200
    assert "already verified" in resp.json()["detail"].lower()


def test_resend_verification_issues_a_new_token():
    email = _unique_email("resendnew")
    client.post("/signup", json={"email": email, "username": _unique_username("resendnew"), "password": "TestPass123!"})
    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.email == email).first()
        first_hash = user.verification_token_hash
    finally:
        db.close()

    resp = client.post("/resend-verification", json={"email": email})
    assert resp.status_code == 200

    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.email == email).first()
        assert user.verification_token_hash is not None
        assert user.verification_token_hash != first_hash
    finally:
        db.close()


def test_forgot_password_gives_the_same_response_for_unknown_and_known_emails():
    """Deliberately not distinguishing the two responses (unlike
    /resend-verification, which 404s on an unknown email) — a password
    reset request is exactly the kind of probe that shouldn't let an
    attacker enumerate real accounts."""
    resp_unknown = client.post("/forgot-password", json={"email": "no-such-account@example.com"})
    email, _ = _signup_and_login("forgotknown")
    resp_known = client.post("/forgot-password", json={"email": email})

    assert resp_unknown.status_code == 200
    assert resp_known.status_code == 200
    assert resp_unknown.json()["detail"] == resp_known.json()["detail"]


def test_forgot_password_issues_a_reset_token_only_for_a_real_account(monkeypatch):
    sent = {}
    monkeypatch.setattr(
        "main._send_reset_email",
        lambda to_email, token: sent.update(to_email=to_email, token=token),
    )
    email, _ = _signup_and_login("forgotissue")

    client.post("/forgot-password", json={"email": "no-such-account@example.com"})
    assert sent == {}

    resp = client.post("/forgot-password", json={"email": email})
    assert resp.status_code == 200
    assert sent["to_email"] == email

    db = SessionLocal()
    try:
        user = db.query(models.User).filter(models.User.email == email).first()
        from main import _hash_token
        assert user.reset_token_hash == _hash_token(sent["token"])
    finally:
        db.close()


def test_reset_password_with_invalid_token_rejected():
    resp = client.post("/reset-password", json={"token": "not-a-real-token", "new_password": "NewPass123!"})
    assert resp.status_code == 400


def test_reset_password_rejects_a_too_short_new_password(monkeypatch):
    sent = {}
    monkeypatch.setattr("main._send_reset_email", lambda to_email, token: sent.update(token=token))
    email, _ = _signup_and_login("resettooshort")
    client.post("/forgot-password", json={"email": email})

    resp = client.post("/reset-password", json={"token": sent["token"], "new_password": "short"})
    assert resp.status_code == 400


def test_reset_password_flow_lets_the_user_log_in_with_the_new_password(monkeypatch):
    sent = {}
    monkeypatch.setattr("main._send_reset_email", lambda to_email, token: sent.update(token=token))
    email, _ = _signup_and_login("resetflow", password="OldPass123!")

    resp = client.post("/forgot-password", json={"email": email})
    assert resp.status_code == 200

    resp = client.post("/reset-password", json={"token": sent["token"], "new_password": "NewPass456!"})
    assert resp.status_code == 200

    resp = client.post("/login", data={"username": email, "password": "OldPass123!"})
    assert resp.status_code == 401

    resp = client.post("/login", data={"username": email, "password": "NewPass456!"})
    assert resp.status_code == 200


def test_reset_password_token_is_single_use_unlike_verify_email(monkeypatch):
    """Deliberately the opposite of /verify-email's idempotency — a reset
    token grants an actual account takeover if replayed, so the second hit
    on the same token must fail even though it succeeded once already."""
    sent = {}
    monkeypatch.setattr("main._send_reset_email", lambda to_email, token: sent.update(token=token))
    email, _ = _signup_and_login("resetsingleuse")
    client.post("/forgot-password", json={"email": email})

    resp1 = client.post("/reset-password", json={"token": sent["token"], "new_password": "FirstNew123!"})
    resp2 = client.post("/reset-password", json={"token": sent["token"], "new_password": "SecondNew123!"})

    assert resp1.status_code == 200
    assert resp2.status_code == 400


def test_change_password_requires_auth():
    resp = client.post("/me/change-password", json={"current_password": "x", "new_password": "newpass123"})
    assert resp.status_code == 401


def test_change_password_rejects_wrong_current_password():
    _, headers = _signup_and_login("pwchange")
    resp = client.post(
        "/me/change-password", headers=headers,
        json={"current_password": "totally-wrong", "new_password": "brandnewpass123"},
    )
    assert resp.status_code == 400
    assert "incorrect" in resp.json()["detail"].lower()


def test_change_password_rejects_too_short_new_password():
    _, headers = _signup_and_login("pwshort", password="TestPass123!")
    resp = client.post(
        "/me/change-password", headers=headers,
        json={"current_password": "TestPass123!", "new_password": "short"},
    )
    assert resp.status_code == 400
    assert "8 characters" in resp.json()["detail"]


def test_change_password_rejects_same_password():
    _, headers = _signup_and_login("pwsame", password="TestPass123!")
    resp = client.post(
        "/me/change-password", headers=headers,
        json={"current_password": "TestPass123!", "new_password": "TestPass123!"},
    )
    assert resp.status_code == 400
    assert "different" in resp.json()["detail"].lower()


def test_change_password_accepts_a_new_password_weaker_than_signup_requires():
    """/me/change-password deliberately keeps its original length-only check
    (not the fuller signup/reset-password strength rule) — this pins that
    as intentional rather than an oversight, so it doesn't get "fixed" into
    matching by accident later."""
    _, headers = _signup_and_login("pwweak", password="TestPass123!")
    resp = client.post(
        "/me/change-password", headers=headers,
        json={"current_password": "TestPass123!", "new_password": "nouppercase1"},
    )
    assert resp.status_code == 200, resp.text


def test_change_password_succeeds_and_new_password_logs_in_not_old():
    email, headers = _signup_and_login("pwok", password="OldPass123!")
    resp = client.post(
        "/me/change-password", headers=headers,
        json={"current_password": "OldPass123!", "new_password": "NewPass456"},
    )
    assert resp.status_code == 200, resp.text

    old_login = client.post("/login", data={"username": email, "password": "OldPass123!"})
    assert old_login.status_code == 401

    new_login = client.post("/login", data={"username": email, "password": "NewPass456"})
    assert new_login.status_code == 200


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

    meta = data["analysis_meta"]
    assert meta["model_version"] is not None  # derived from the real checkpoint's mtime
    assert meta["duration_seconds"] > 0
    assert meta["file_size_bytes"] == os.path.getsize(SAMPLE_IMAGE)
    assert meta["compression"]["estimated_jpeg_quality"] is not None  # SAMPLE_IMAGE is a real JPEG
    assert isinstance(meta["compression"]["heavily_compressed"], bool)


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


@pytest.mark.skipif(not os.path.exists(IMAGE_CHECKPOINT), reason="image checkpoint not present on this machine")
def test_analyze_image_uncertain_hides_confidence_and_breakdown(tmp_path):
    """A genuinely unusable upload (too small) must not ship a real/fake-
    leaning number or breakdown alongside the "we couldn't tell"
    admission — only the verdict and the real reason."""
    tiny_path = tmp_path / "tiny.jpg"
    Image.new("RGB", (20, 20), color=(120, 80, 40)).save(tiny_path)
    _, headers = _signup_and_login("imguncertain")
    with open(tiny_path, "rb") as f:
        resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("tiny.jpg", f, "image/jpeg")},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verdict"] == "UNCERTAIN"
    assert data["confidence"] is None
    assert data["class_scores"] is None
    assert data["heatmap_path"] is None
    assert "too small" in data["explanation"].lower()


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_analyze_image_accepts_webp(tmp_path):
    """WEBP is a real, currently-accepted format (see IMAGE_EXTENSIONS in
    Dashboard.js) — this proves the backend genuinely decodes it end to
    end, not just that Pillow can round-trip it in isolation."""
    webp_path = tmp_path / "sample.webp"
    Image.open(SAMPLE_IMAGE).convert("RGB").save(webp_path, format="WEBP")
    _, headers = _signup_and_login("webp")
    with open(webp_path, "rb") as f:
        resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("sample.webp", f, "image/webp")},
        )
    assert resp.status_code == 200, resp.text
    assert resp.json()["verdict"] in ("FAKE", "REAL")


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
    # With the face model installed, scoring is per person and each frame's
    # entry also says which person it shows.
    expected_keys = {"time", "fake_pct", "heatmap_path"}
    if (data.get("analysis_meta") or {}).get("people"):
        expected_keys.add("person")
    for entry in data["timeline"]:
        assert set(entry.keys()) == expected_keys
        assert entry["time"] >= 0
        assert 0 <= entry["fake_pct"] <= 100
        assert entry["heatmap_path"]  # a real per-frame heatmap, not just the one "worst" image
    # timestamps should be non-decreasing across the sampled frames
    times = [e["time"] for e in data["timeline"]]
    assert times == sorted(times)
    # every sampled frame's heatmap is a distinct, real file on disk
    heatmap_paths = [e["heatmap_path"] for e in data["timeline"]]
    assert len(set(heatmap_paths)) == len(heatmap_paths)
    for p in heatmap_paths:
        assert os.path.exists(_disk_path(p))
    assert data["heatmap_path"] in heatmap_paths  # the main heatmap IS one of the per-frame ones
    # ...and the signed link really serves it (the browser loads these as <img src>)
    served = client.get(heatmap_paths[0])
    assert served.status_code == 200 and served.content[:2] == b"\xff\xd8"  # a JPEG
    # real technical metadata (codec/fps/resolution), not fabricated
    assert data["file_metadata"] is not None
    assert "fps" in data["file_metadata"] and data["file_metadata"]["fps"] > 0
    assert "resolution" in data["file_metadata"]
    import cv2 as _cv2
    cap = _cv2.VideoCapture(DEEPFAKE_VIDEO)
    expected_w, expected_h = int(cap.get(_cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(_cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    assert data["file_metadata"]["resolution"] == f"{expected_w}x{expected_h}"

    meta = data["analysis_meta"]
    assert meta["model_version"] is not None
    assert meta["duration_seconds"] > 0
    assert meta["file_size_bytes"] == os.path.getsize(DEEPFAKE_VIDEO)
    # the sample clip is a real FaceForensics face-swap video — a face
    # should genuinely be detected (this is not just "not None", it's the
    # actual count YuNet found in the heatmap frame)
    if face_detector is not None:
        assert meta["face_count"] >= 1
    assert meta["compression"] is not None
    assert meta["compression"]["bits_per_pixel"] > 0
    assert isinstance(meta["compression"]["heavily_compressed"], bool)
    # Video Check no longer runs the secondary voice-spoof signal on the
    # video's audio track -- that's standalone Audio Check's job now.
    assert data["audio_analysis"] is None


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
    heatmap_paths = [e["heatmap_path"] for e in data["timeline"]]
    assert all(os.path.exists(_disk_path(p)) for p in heatmap_paths)
    assert data["heatmap_path"] in heatmap_paths

    meta = data["analysis_meta"]
    assert meta["model_version"] is not None
    assert meta["duration_seconds"] > 0
    # face detection only runs on the deepfake/face-swap check — this
    # model isn't face-specific, so there's genuinely nothing to report
    assert meta["face_count"] is None


class _FakeSyntheticModel:
    """Stands in for the real synthetic_model so analyze_ai_generated_video's
    threshold decision can be tested at exact scores, the same pattern as
    _FakeAudioModel below."""
    def __init__(self, fake_score):
        p0 = fake_score  # class index 0 is "fake"/synthetic, per MANIPULATION_CLASSES ordering
        p1 = 1 - p0
        self.logits = torch.tensor([[math.log(max(p0, 1e-9)), math.log(max(p1, 1e-9))]])

    def __call__(self, x):
        return self.logits


def _noise_frames(n=3):
    """Real, readable (non-blank, non-blurry) synthetic frames — passes
    assess_image_quality so the threshold logic is actually reached rather
    than short-circuiting to a quality-gated UNCERTAIN."""
    rng = np.random.default_rng(0)
    frames = []
    for i in range(n):
        arr = rng.integers(0, 256, (300, 300, 3), dtype="uint8")
        frames.append((Image.fromarray(arr, "RGB"), float(i)))
    return frames


def _fake_generate_heatmap(model, pil_image, predicted_class_index, save_path):
    """Stands in for the real Grad-CAM generate_heatmap, which needs a real
    CNN's intermediate layers (layer4) to hook into -- not something a
    simple logits-only fake model can support. The threshold decision
    under test happens entirely in the scoring loop before this runs, so
    this just needs to look like a successful heatmap write."""
    pil_image.resize((8, 8)).save(save_path)
    return {"heatmap_path": save_path, "focus_region": "center", "focus_intensity": 0.5}


def test_analyze_ai_generated_video_flags_just_above_the_calibrated_threshold(monkeypatch):
    import main
    score = min(SYNTHETIC_VIDEO_THRESHOLD + 0.01, 0.999)
    monkeypatch.setattr(main, "synthetic_model", _FakeSyntheticModel(score))
    monkeypatch.setattr(main, "generate_heatmap", _fake_generate_heatmap)
    result = analyze_ai_generated_video(_noise_frames(), "fake.mp4")
    assert result["verdict"] == "AI-GENERATED"


def test_analyze_ai_generated_video_treats_scores_at_or_below_threshold_as_real(monkeypatch):
    """The comparison is a strict >, so a score at or just below the
    calibrated threshold stays REAL, matching the old 0.5-boundary
    behavior's semantics, just recalibrated. (Not tested at the exact
    floating-point threshold value itself -- the fake model reconstructs
    its score via a log/softmax round-trip, which can land a hair off
    the literal float; "comfortably below" is the meaningful case.)"""
    import main
    score = max(SYNTHETIC_VIDEO_THRESHOLD - 0.05, 0.001)
    monkeypatch.setattr(main, "synthetic_model", _FakeSyntheticModel(score))
    monkeypatch.setattr(main, "generate_heatmap", _fake_generate_heatmap)
    result = analyze_ai_generated_video(_noise_frames(), "real.mp4")
    assert result["verdict"] == "REAL"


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


@pytest.mark.skipif(
    not os.path.exists(DEEPFAKE_VIDEO) or not shutil.which("ffmpeg"),
    reason="sample video or ffmpeg not available on this machine",
)
def test_analyze_video_accepts_webm(tmp_path):
    """WEBM is a real, currently-accepted format (see VIDEO_EXTENSIONS in
    Dashboard.js). Built via a real ffmpeg transcode (VP8 in a WebM
    container) rather than a hand-crafted file, so this proves cv2 (via its
    bundled ffmpeg backend) genuinely decodes it end to end."""
    fixture = tmp_path / "sample.webm"
    subprocess.run(
        ["ffmpeg", "-y", "-i", DEEPFAKE_VIDEO, "-t", "2", "-c:v", "libvpx", "-b:v", "1M", str(fixture)],
        check=True, capture_output=True,
    )
    _, headers = _signup_and_login("webm")
    with open(fixture, "rb") as f:
        resp = client.post(
            "/analyze/video", headers=headers,
            files={"file": ("sample.webm", f, "video/webm")},
            data={"detection_type": "deepfake"},
        )
    assert resp.status_code == 200, resp.text
    assert resp.json()["verdict"] in ("REAL", "DEEPFAKE", "FACESWAP", "UNCERTAIN")


@pytest.mark.skipif(not os.path.exists(AI_GENERATED_VIDEO), reason="sample video not present on this machine")
def test_analyze_video_uncertain_hides_confidence_and_breakdown(tmp_path):
    """A genuinely unusable upload (blank frames) must not ship a real/
    fake-leaning number, breakdown, timeline, or heatmap alongside the
    "we couldn't tell" admission — only the verdict and the real reason."""
    from moviepy import ColorClip

    video_path = tmp_path / "blank.mp4"
    clip = ColorClip(size=(64, 64), color=(0, 0, 0), duration=2)
    clip.write_videofile(str(video_path), fps=10, logger=None)
    clip.close()

    _, headers = _signup_and_login("videouncertain")
    with open(video_path, "rb") as f:
        resp = client.post(
            "/analyze/video", headers=headers,
            files={"file": ("blank.mp4", f, "video/mp4")},
            data={"detection_type": "ai_generated"},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verdict"] == "UNCERTAIN"
    assert data["confidence"] is None
    assert data["class_scores"] is None
    assert data["heatmap_path"] is None
    assert data["timeline"] is None
    assert "too blank" in data["explanation"].lower()


# ---------- audio / voice-spoof ----------

def test_analyze_audio_requires_auth():
    resp = client.post("/analyze/audio", files={"file": ("whatever.wav", b"irrelevant bytes", "audio/wav")})
    assert resp.status_code == 401


@needs_audio_model
def test_analyze_audio_real_model_inference(tmp_path):
    fixture = _make_sine_wav(tmp_path / "tone.wav")
    _, headers = _signup_and_login("audio")
    with open(fixture, "rb") as f:
        resp = client.post(
            "/analyze/audio", headers=headers,
            files={"file": ("tone.wav", f, "audio/wav")},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    # Never REAL automatically (see AUDIO_CONFIDENT_SPOOF_THRESHOLD) — a
    # synthetic sine tone lands as either a confident SPOOF or UNCERTAIN.
    assert data["verdict"] in ("SPOOF", "UNCERTAIN")
    assert data["media_type"] == "audio"
    assert data["detection_type"] is None
    if data["verdict"] == "SPOOF":
        assert 0 <= data["confidence"] <= 100
        assert set(data["class_scores"].keys()) == {"bonafide", "spoof"}
        assert abs(sum(data["class_scores"].values()) - 100) < 0.5
    else:
        assert data["confidence"] is None
        assert data["class_scores"] is None
    assert data["explanation"]
    assert data["heatmap_path"] is None  # no Grad-CAM for audio
    with open(fixture, "rb") as f:
        expected_hash = hashlib.sha256(f.read()).hexdigest()
    assert data["file_hash"] == expected_hash

    meta = data["analysis_meta"]
    assert meta["model_version"] is not None
    assert meta["duration_seconds"] > 0
    assert meta["file_size_bytes"] == os.path.getsize(fixture)


@needs_audio_model
def test_analyze_audio_accepts_m4a_files(tmp_path):
    """M4A is advertised as an accepted format (frontend's AUDIO_EXTENSIONS,
    and this endpoint's own 400-error message both list it) but soundfile —
    the library extract_audio_features/assess_audio_quality decode through —
    cannot read M4A/AAC at all, so a real M4A upload must not be rejected as
    an invalid file."""
    fixture = _make_sine_m4a(tmp_path / "tone.m4a")
    _, headers = _signup_and_login("audiom4a")
    with open(fixture, "rb") as f:
        resp = client.post(
            "/analyze/audio", headers=headers,
            files={"file": ("tone.m4a", f, "audio/mp4")},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verdict"] in ("SPOOF", "UNCERTAIN")
    assert data["media_type"] == "audio"


@needs_audio_model
def test_analyze_audio_rejects_non_audio_file():
    _, headers = _signup_and_login("badaudio")
    resp = client.post(
        "/analyze/audio", headers=headers,
        files={"file": ("not_audio.txt", b"this is definitely not audio", "text/plain")},
    )
    assert resp.status_code == 400
    assert "valid audio" in resp.json()["detail"].lower()


@needs_audio_model
def test_analyze_audio_uncertain_hides_confidence_and_breakdown(tmp_path):
    silent = tmp_path / "silence.wav"
    sf.write(str(silent), np.zeros(AUDIO_SAMPLE_RATE * 2, dtype="float32"), AUDIO_SAMPLE_RATE)
    _, headers = _signup_and_login("audiouncertain")
    with open(silent, "rb") as f:
        resp = client.post(
            "/analyze/audio", headers=headers,
            files={"file": ("silence.wav", f, "audio/wav")},
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verdict"] == "UNCERTAIN"
    assert data["confidence"] is None
    assert data["class_scores"] is None
    assert "too quiet" in data["explanation"].lower()
    # Unlike image/video, audio never asks the uploader to confirm REAL/
    # SPOOF -- INCONCLUSIVE (the display label for UNCERTAIN) is the
    # expected outcome for ~99% of genuine real audio, not a rare edge
    # case worth prompting on.
    assert data["review_status"] == "auto_approved"


class _FakeAudioModel:
    """Stands in for the real AudioSpoofCNN so predict_audio's confidence-
    band decision can be tested at exact scores without needing a real
    sample that happens to land there."""
    def __init__(self, bonafide_score):
        p1 = bonafide_score
        p0 = 1 - p1
        self.logits = torch.tensor([[math.log(p0), math.log(p1)]])

    def __call__(self, x):
        return self.logits


@needs_audio_model
def test_predict_audio_confident_spoof_at_or_below_threshold(tmp_path):
    fixture = _make_sine_wav(tmp_path / "tone.wav")
    score = max(AUDIO_CONFIDENT_SPOOF_THRESHOLD - 0.02, 0.001)
    verdict, confidence, class_scores, reason = predict_audio(_FakeAudioModel(score), fixture)
    assert verdict == "SPOOF"
    assert confidence is not None
    assert class_scores == {"bonafide": round(score * 100, 2), "spoof": round((1 - score) * 100, 2)}
    assert reason is None


@needs_audio_model
def test_predict_audio_never_asserts_real_above_threshold(tmp_path):
    """Scores above AUDIO_CONFIDENT_SPOOF_THRESHOLD never become a
    confident REAL — see the threshold's doc comment for why (measured
    ~78.5% best-case REAL precision at 50% recall, nowhere near SPOOF's
    99.9%/88.5%): they're UNCERTAIN instead, confidence/breakdown
    redacted, same as the quality-gate UNCERTAIN path."""
    fixture = _make_sine_wav(tmp_path / "tone.wav")
    score = min(AUDIO_CONFIDENT_SPOOF_THRESHOLD + 0.001, 0.99999)
    verdict, confidence, class_scores, reason = predict_audio(_FakeAudioModel(score), fixture)
    assert verdict == "UNCERTAIN"
    assert confidence is None
    assert class_scores is None
    assert "close" in reason.lower()
    explanation = build_audio_explanation(verdict, reason)
    assert "not because the model's prediction was close" not in explanation
    assert "UNCERTAIN" not in explanation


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


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_my_uploads_includes_filename_derived_from_file_path():
    """filename isn't a stored column — models.Upload.filename is a
    @property derived from file_path — this proves it actually reaches
    the API response, not just that the property exists in isolation."""
    _, headers = _signup_and_login("filename")
    with open(SAMPLE_IMAGE, "rb") as f:
        client.post("/analyze/image", headers=headers, files={"file": ("fake_10.jpg", f, "image/jpeg")})
    resp = client.get("/my-uploads", headers=headers)
    assert resp.status_code == 200
    assert resp.json()[0]["filename"] == "fake_10.jpg"


# ---------- active duplicate-file check (the "upload-time interrupt" Tier B item) ----------

def test_check_duplicate_requires_auth():
    resp = client.post("/check-duplicate", json={"file_hash": "abc", "media_type": "image"})
    assert resp.status_code == 401


def test_check_duplicate_is_false_for_a_hash_never_seen():
    _, headers = _signup_and_login("dupnew")
    resp = client.post(
        "/check-duplicate", headers=headers,
        json={"file_hash": "never-seen-before", "media_type": "image", "detection_type": "ai_generated"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_duplicate"] is False
    assert data["existing_upload_id"] is None


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_check_duplicate_is_true_after_a_real_analysis():
    _, headers = _signup_and_login("duphit")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers, files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload = analyze_resp.json()

    resp = client.post(
        "/check-duplicate", headers=headers,
        json={"file_hash": upload["file_hash"], "media_type": "image", "detection_type": "ai_generated"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_duplicate"] is True
    assert data["existing_upload_id"] == upload["id"]
    assert data["existing_verdict"] == upload["verdict"]
    assert data["existing_uploaded_at"] is not None


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_check_duplicate_is_scoped_per_user():
    """The same file hash existing under a different user's account is not
    a duplicate from this user's point of view — someone else re-uploading
    a common stock photo shouldn't warn you about your own uploads."""
    _, headers_a = _signup_and_login("dupuserA")
    _, headers_b = _signup_and_login("dupuserB")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers_a, files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    file_hash = analyze_resp.json()["file_hash"]

    resp_b = client.post(
        "/check-duplicate", headers=headers_b,
        json={"file_hash": file_hash, "media_type": "image", "detection_type": "ai_generated"},
    )
    assert resp_b.json()["is_duplicate"] is False


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_check_duplicate_is_scoped_per_detection_type():
    """Checking the same file under a different detection_type (e.g. the
    same video for deepfake vs. ai_generated) is a legitimately different
    analysis, not a wasteful repeat — must not be flagged as a duplicate."""
    _, headers = _signup_and_login("dupdettype")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers, files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    file_hash = analyze_resp.json()["file_hash"]

    resp = client.post(
        "/check-duplicate", headers=headers,
        json={"file_hash": file_hash, "media_type": "image", "detection_type": "something_else"},
    )
    assert resp.json()["is_duplicate"] is False


# ---------- profile stats (Tier A dashboard card) ----------

def _fake_upload(**kwargs):
    defaults = dict(
        media_type="image", detection_type=None, verdict="REAL", confidence=90.0,
        file_path="uploads/test.jpg", file_hash="abc123", file_metadata=None,
        provenance=None, review_status="auto_approved", uploaded_at=datetime(2026, 9, 1, 12, 0, 0),
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _fake_user(email="user@example.com", username="testuser", created_at=datetime(2026, 1, 1)):
    return SimpleNamespace(email=email, username=username, created_at=created_at)


def test_compute_user_stats_totals_and_media_split():
    uploads = [
        _fake_upload(media_type="image", verdict="REAL"),
        _fake_upload(media_type="image", verdict="FAKE"),
        _fake_upload(media_type="video", detection_type="deepfake", verdict="DEEPFAKE"),
        _fake_upload(media_type="video", detection_type="ai_generated", verdict="AI-GENERATED"),
    ]
    stats = compute_user_stats(_fake_user(), uploads, [])
    assert stats["total_scans"] == 4
    assert stats["images_checked"] == 2
    assert stats["videos_checked"] == 2
    assert stats["video_checks_by_type"] == {"deepfake": 1, "ai_generated": 1}


def test_compute_user_stats_verdict_breakdown_split_by_category():
    """The whole point of this split — a deepfake FACESWAP verdict must
    never get lumped in with an image FAKE verdict, they mean different
    things and come from different models."""
    uploads = [
        _fake_upload(media_type="image", verdict="REAL"),
        _fake_upload(media_type="image", verdict="REAL"),
        _fake_upload(media_type="image", verdict="FAKE"),
        _fake_upload(media_type="video", detection_type="deepfake", verdict="FACESWAP"),
        _fake_upload(media_type="video", detection_type="ai_generated", verdict="REAL"),
    ]
    stats = compute_user_stats(_fake_user(), uploads, [])
    assert stats["verdict_breakdown"]["image"] == {"REAL": 2, "FAKE": 1}
    assert stats["verdict_breakdown"]["deepfake_faceswap"] == {"FACESWAP": 1}
    assert stats["verdict_breakdown"]["ai_generated_video"] == {"REAL": 1}


def test_compute_user_stats_trust_signals_and_average_confidence():
    uploads = [
        _fake_upload(confidence=80.0, file_metadata={"camera_make": "Apple"}, provenance=None, review_status="auto_approved"),
        _fake_upload(confidence=90.0, file_metadata=None, provenance={"present": True}, review_status="confirmed"),
        _fake_upload(confidence=70.0, file_metadata=None, provenance=None, review_status="auto_approved"),
    ]
    stats = compute_user_stats(_fake_user(), uploads, [])
    assert stats["uploads_with_exif"] == 1
    assert stats["uploads_with_c2pa"] == 1
    assert stats["self_confirmed_count"] == 1
    assert stats["average_confidence"] == 80.0


def test_compute_user_stats_format_breakdown_and_most_common():
    uploads = [
        _fake_upload(file_path="uploads/a.jpg"),
        _fake_upload(file_path="uploads/b.jpg"),
        _fake_upload(file_path="uploads/c.mp4"),
    ]
    stats = compute_user_stats(_fake_user(), uploads, [])
    assert stats["format_breakdown"] == {"jpg": 2, "mp4": 1}
    assert stats["most_common_format"] == "jpg"


def test_compute_user_stats_flags_duplicate_files_by_hash():
    uploads = [
        _fake_upload(file_hash="same-hash"),
        _fake_upload(file_hash="same-hash"),
        _fake_upload(file_hash="different-hash"),
    ]
    stats = compute_user_stats(_fake_user(), uploads, [])
    assert stats["duplicate_files"] == [{"file_hash": "same-hash", "count": 2}]


def test_compute_user_stats_scans_over_time_grouped_by_day():
    uploads = [
        _fake_upload(uploaded_at=datetime(2026, 9, 1, 8, 0)),
        _fake_upload(uploaded_at=datetime(2026, 9, 1, 20, 0)),
        _fake_upload(uploaded_at=datetime(2026, 9, 2, 9, 0)),
    ]
    stats = compute_user_stats(_fake_user(), uploads, [])
    assert stats["scans_over_time"] == [
        {"date": "2026-09-01", "count": 2},
        {"date": "2026-09-02", "count": 1},
    ]


def test_compute_user_stats_handles_empty_history():
    """A brand-new user with zero uploads shouldn't crash the endpoint —
    no divide-by-zero on the average, no exceptions on empty groupings."""
    stats = compute_user_stats(_fake_user(), [], [])
    assert stats["total_scans"] == 0
    assert stats["average_confidence"] is None
    assert stats["most_common_format"] is None
    assert stats["duplicate_files"] == []
    assert stats["scans_over_time"] == []


def test_compute_user_stats_includes_fact_check_breakdown():
    user = type("U", (), {"email": "e", "username": "u", "created_at": datetime.utcnow()})()
    today = datetime.utcnow()
    yesterday = today - timedelta(days=1)
    fact_checks = [
        type("F", (), {"verdict": "SUPPORTED", "created_at": today})(),
        type("F", (), {"verdict": "SUPPORTED", "created_at": today})(),
        type("F", (), {"verdict": "CONTRADICTED", "created_at": yesterday})(),
    ]
    stats = main.compute_user_stats(user, [], fact_checks)

    assert stats["verdict_breakdown"]["fact_check"] == {"SUPPORTED": 2, "CONTRADICTED": 1}
    assert stats["fact_checks_total"] == 3


def test_compute_user_stats_handles_zero_fact_checks():
    user = type("U", (), {"email": "e", "username": "u", "created_at": datetime.utcnow()})()
    stats = main.compute_user_stats(user, [], [])
    assert stats["verdict_breakdown"]["fact_check"] == {}
    assert stats["fact_checks_total"] == 0


def test_compute_user_stats_includes_geolocation_breakdown():
    user = type("U", (), {"email": "e", "username": "u", "created_at": datetime.utcnow()})()
    today = datetime.utcnow()
    yesterday = today - timedelta(days=1)
    geolocations = [
        type("G", (), {"mismatch": True, "verified_at": today})(),
        type("G", (), {"mismatch": False, "verified_at": today})(),
        type("G", (), {"mismatch": False, "verified_at": yesterday})(),
        type("G", (), {"mismatch": False, "verified_at": None})(),  # never verified
    ]
    stats = main.compute_user_stats(user, [], [], geolocations)

    assert stats["geolocations_total"] == 4
    assert stats["geolocation_mismatches"] == 1


def test_compute_user_stats_handles_zero_geolocations():
    user = type("U", (), {"email": "e", "username": "u", "created_at": datetime.utcnow()})()
    stats = main.compute_user_stats(user, [], [])
    assert stats["geolocations_total"] == 0
    assert stats["geolocation_mismatches"] == 0


def test_get_my_stats_includes_fact_check_fields(monkeypatch):
    _, headers = _signup_and_login("factstats")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "e", "sources": [],
    })
    client.post("/fact-check", headers=headers, data={"claim": "x"})

    resp = client.get("/me/stats", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["fact_checks_total"] == 1
    assert data["verdict_breakdown"]["fact_check"]["SUPPORTED"] == 1


def test_my_stats_requires_auth():
    resp = client.get("/me/stats")
    assert resp.status_code == 401


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_my_stats_endpoint_reflects_a_real_upload():
    _, headers = _signup_and_login("stats")
    with open(SAMPLE_IMAGE, "rb") as f:
        client.post("/analyze/image", headers=headers, files={"file": ("fake_10.jpg", f, "image/jpeg")})
    resp = client.get("/me/stats", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["total_scans"] == 1
    assert data["images_checked"] == 1
    assert data["videos_checked"] == 0
    assert data["format_breakdown"] == {"jpg": 1}
    assert data["most_common_format"] == "jpg"
    assert data["verdict_breakdown"]["image"] in ({"REAL": 1}, {"FAKE": 1})
    assert "email" in data and data["email"]
    assert "member_since" in data


# ---------- model transparency ----------

def test_model_transparency_is_public():
    resp = client.get("/model-transparency")
    assert resp.status_code == 200
    data = resp.json()
    assert "in_distribution" in data
    assert "df26_cross_generator" in data
    assert data["df26_cross_generator"]["models"]["deepfake_faceswap"]["macro_avg_roc_auc_pct"] < 55


# ---------- quality-gated (not confidence-gated) uncertainty ----------

def _sharp_frame():
    """A frame guaranteed to pass assess_image_quality regardless of
    whether the real sample dataset is present on this machine: random
    noise has genuine high-frequency detail (high Laplacian variance) and
    real pixel variance (not flat like a solid Image.new(...) fill, which
    would itself read as blank)."""
    if os.path.exists(SAMPLE_IMAGE):
        return Image.open(SAMPLE_IMAGE)
    import numpy as np
    rng = np.random.default_rng(0)
    noise = rng.integers(0, 256, (300, 300, 3), dtype="uint8")
    return Image.fromarray(noise, "RGB")


def test_assess_image_quality_flags_too_small_image():
    tiny = Image.new("RGB", (20, 20), color=(120, 80, 40))
    assert assess_image_quality(tiny) == "too small to analyze reliably"


def test_assess_image_quality_flags_blank_image():
    blank = Image.new("RGB", (300, 300), color=(30, 30, 30))
    assert assess_image_quality(blank) == "too blank to make anything out"


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_assess_image_quality_flags_blurry_image():
    sharp = Image.open(SAMPLE_IMAGE)
    blurred = sharp.filter(ImageFilter.GaussianBlur(radius=8))
    assert assess_image_quality(blurred) == "too blurry to analyze reliably"


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_assess_image_quality_passes_a_real_sharp_image():
    assert assess_image_quality(Image.open(SAMPLE_IMAGE)) is None


# ---------- compression badge (informational only, never changes a verdict) ----------

def _jpeg_at_quality(quality):
    """A real JPEG-encoded PIL image at a controlled encoder quality —
    opened fresh from bytes (not .convert()'d) so it still carries the
    quantization table estimate_jpeg_quality reads."""
    import numpy as np
    rng = np.random.default_rng(1)
    noise = Image.fromarray(rng.integers(0, 256, (300, 300, 3), dtype="uint8"), "RGB")
    buf = io.BytesIO()
    noise.save(buf, format="JPEG", quality=quality)
    buf.seek(0)
    return Image.open(buf)


def test_estimate_jpeg_quality_returns_none_for_lossless_formats():
    png = Image.new("RGB", (300, 300), color=(120, 80, 40))
    assert estimate_jpeg_quality(png) is None
    assert assess_image_compression(png) is None


def test_estimate_jpeg_quality_is_high_for_a_barely_compressed_jpeg():
    quality = estimate_jpeg_quality(_jpeg_at_quality(95))
    assert quality is not None and quality >= 80


def test_estimate_jpeg_quality_is_low_for_a_heavily_compressed_jpeg():
    quality = estimate_jpeg_quality(_jpeg_at_quality(10))
    assert quality is not None and quality <= 30


def test_assess_image_compression_flags_heavy_compression():
    result = assess_image_compression(_jpeg_at_quality(10))
    assert result["heavily_compressed"] is True


def test_assess_image_compression_does_not_flag_light_compression():
    result = assess_image_compression(_jpeg_at_quality(95))
    assert result["heavily_compressed"] is False


def test_assess_video_compression_returns_none_without_metadata():
    assert assess_video_compression("/nonexistent.mp4", None) is None


def test_assess_video_compression_returns_none_with_unreadable_video():
    assert assess_video_compression("/nonexistent.mp4", {"resolution": "1920x1080", "fps": 30}) is None


@pytest.mark.skipif(not os.path.exists(DEEPFAKE_VIDEO), reason="sample video not present on this machine")
def test_assess_video_compression_returns_real_bits_per_pixel():
    metadata = extract_video_metadata(DEEPFAKE_VIDEO)
    result = assess_video_compression(DEEPFAKE_VIDEO, metadata)
    assert result is not None
    assert result["bits_per_pixel"] > 0
    assert isinstance(result["heavily_compressed"], bool)


def test_assess_video_quality_passes_when_frames_are_fine():
    good_frame = _sharp_frame()
    frames = [(good_frame, 0.0), (good_frame, 1.0), (good_frame, 2.0)]
    assert assess_video_quality(frames) is None


def test_assess_video_quality_flags_when_most_frames_are_blank():
    blank = Image.new("RGB", (300, 300), color=(30, 30, 30))
    good_frame = _sharp_frame()
    frames = [(blank, 0.0), (blank, 1.0), (good_frame, 2.0)]
    assert assess_video_quality(frames) == "too blank to make anything out"


def test_assess_video_quality_tolerates_a_single_bad_frame():
    blank = Image.new("RGB", (300, 300), color=(30, 30, 30))
    good_frame = _sharp_frame()
    frames = [(blank, 0.0), (good_frame, 1.0), (good_frame, 2.0)]
    assert assess_video_quality(frames) is None


def test_assess_audio_quality_flags_near_silence(tmp_path):
    silent = tmp_path / "silence.wav"
    sf.write(str(silent), np.zeros(AUDIO_SAMPLE_RATE * 2, dtype="float32"), AUDIO_SAMPLE_RATE)
    assert assess_audio_quality(str(silent)) == "too quiet to analyze reliably"


def test_assess_audio_quality_passes_a_real_sample(tmp_path):
    fixture = _make_sine_wav(tmp_path / "tone.wav")
    assert assess_audio_quality(fixture) is None


# ---------- face-presence gate (deepfake/face-swap check only) ----------

@needs_face_detector
@pytest.mark.skipif(not os.path.exists(BIRD_PHOTO), reason="sample data not present on this machine")
def test_has_face_finds_no_face_in_a_non_face_photo():
    assert _has_face(Image.open(BIRD_PHOTO)) is False


@needs_face_detector
@pytest.mark.skipif(not os.path.exists(BIRD_PHOTO), reason="sample data not present on this machine")
def test_face_count_is_zero_for_a_non_face_photo():
    assert _face_count(Image.open(BIRD_PHOTO)) == 0


@needs_face_detector
@pytest.mark.skipif(not os.path.exists(REAL_VIDEO), reason="sample video not present on this machine")
def test_has_face_finds_a_face_in_a_real_face_video_frame():
    frame, _ = extract_frames_from_video(REAL_VIDEO, max_frames=1)[0]
    assert _has_face(frame) is True


@needs_face_detector
@pytest.mark.skipif(not os.path.exists(REAL_VIDEO), reason="sample video not present on this machine")
def test_face_count_matches_has_face_on_a_real_frame():
    """_has_face is now a thin wrapper over _face_count — this proves the
    refactor didn't change behavior, not just that each function works in
    isolation."""
    frame, _ = extract_frames_from_video(REAL_VIDEO, max_frames=1)[0]
    assert _face_count(frame) >= 1
    assert _has_face(frame) == (_face_count(frame) > 0)


@needs_face_detector
@pytest.mark.skipif(not os.path.exists(BIRD_PHOTO), reason="sample data not present on this machine")
def test_assess_video_quality_flags_no_face_when_required_and_absent():
    bird = Image.open(BIRD_PHOTO)
    frames = [(bird, 0.0), (bird, 1.0), (bird, 2.0)]
    assert assess_video_quality(frames, require_face=True) == "no face visible — this check needs a face to analyze"


def test_assess_video_quality_ignores_missing_face_when_not_required():
    bird = Image.open(BIRD_PHOTO) if os.path.exists(BIRD_PHOTO) else _sharp_frame()
    frames = [(bird, 0.0), (bird, 1.0), (bird, 2.0)]
    assert assess_video_quality(frames, require_face=False) is None


@needs_face_detector
@pytest.mark.skipif(not os.path.exists(REAL_VIDEO), reason="sample video not present on this machine")
def test_assess_video_quality_passes_require_face_when_face_present():
    frames = extract_frames_from_video(REAL_VIDEO, max_frames=3)
    assert assess_video_quality(frames, require_face=True) is None


@needs_face_detector
@pytest.mark.skipif(not os.path.exists(REAL_VIDEO) or not os.path.exists(BIRD_PHOTO),
                     reason="sample data not present on this machine")
def test_assess_video_quality_tolerates_a_face_briefly_missing():
    """A face gone from one sampled frame out of several (glanced away,
    briefly out of shot) shouldn't flip a genuinely on-topic video to
    UNCERTAIN — only a majority of faceless frames should."""
    face_frame, _ = extract_frames_from_video(REAL_VIDEO, max_frames=1)[0]
    bird = Image.open(BIRD_PHOTO)
    frames = [(face_frame, 0.0), (face_frame, 1.0), (bird, 2.0)]
    assert assess_video_quality(frames, require_face=True) is None


# ---------- analysis metadata (Tier B) ----------

def test_model_version_derived_from_real_checkpoint_mtime(tmp_path):
    fake_checkpoint = tmp_path / "best_model.pth"
    fake_checkpoint.write_bytes(b"not a real checkpoint, just needs to exist")
    mtime = datetime.fromtimestamp(os.path.getmtime(fake_checkpoint))
    assert _model_version(str(fake_checkpoint)) == mtime.strftime("%Y-%m-%d")


def test_model_version_returns_none_for_a_missing_checkpoint():
    assert _model_version("this/path/does/not/exist.pth") is None


@pytest.mark.skipif(not os.path.exists(IMAGE_CHECKPOINT), reason="image checkpoint not present on this machine")
def test_model_version_reads_the_real_production_checkpoint():
    version = _model_version(IMAGE_CHECKPOINT)
    assert version is not None
    datetime.strptime(version, "%Y-%m-%d")  # real, parseable date, not a placeholder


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


# ---------- public report verification (QR code on the PDF) ----------

def test_case_id_round_trips_and_rejects_bad_input():
    assert _case_id_for(42) == "DG-00042"
    assert _upload_id_from_case_id("DG-00042") == 42
    assert _upload_id_from_case_id("DG-1") == 1  # not zero-padded is still valid digits
    assert _upload_id_from_case_id("not-a-case-id") is None
    assert _upload_id_from_case_id("DG-abc") is None
    assert _upload_id_from_case_id("") is None
    assert _upload_id_from_case_id(None) is None


def test_verdict_label_relabels_only_audio_uncertain():
    audio_uncertain = SimpleNamespace(media_type="audio", verdict="UNCERTAIN")
    assert _verdict_label(audio_uncertain) == "INCONCLUSIVE"

    audio_spoof = SimpleNamespace(media_type="audio", verdict="SPOOF")
    assert _verdict_label(audio_spoof) == "SPOOF"

    video_uncertain = SimpleNamespace(media_type="video", verdict="UNCERTAIN")
    assert _verdict_label(video_uncertain) == "UNCERTAIN"  # unaffected -- a real quality-gate failure, not the common case


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_verify_report_works_with_no_auth_at_all():
    """The whole point of the QR code — whoever scans it isn't logged in
    and never will be, so this must work with zero Authorization header."""
    _, headers = _signup_and_login("verifypub")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers, files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload = analyze_resp.json()

    resp = client.get(f"/verify/{_case_id_for(upload['id'])}")  # no headers at all
    assert resp.status_code == 200
    data = resp.json()
    assert data["case_id"] == _case_id_for(upload["id"])
    assert data["verdict"] == upload["verdict"]
    assert data["confidence"] == upload["confidence"]
    assert data["file_hash"] == upload["file_hash"]
    assert data["media_type"] == "image"
    assert data["detection_type"] == "ai_generated"
    assert data["model_version"] == upload["analysis_meta"]["model_version"]
    # must NOT leak anything identifying the uploader or private file paths
    assert set(data.keys()) == {
        "case_id", "media_type", "detection_type", "verdict", "confidence",
        "uploaded_at", "file_hash", "review_status", "model_version",
    }


def test_verify_report_404s_for_a_nonexistent_case_id():
    resp = client.get("/verify/DG-99999")
    assert resp.status_code == 404


def test_verify_report_404s_for_a_malformed_case_id_rather_than_crashing():
    resp = client.get("/verify/not-a-real-case-id")
    assert resp.status_code == 404


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_download_report_increments_a_real_download_counter():
    _, headers = _signup_and_login("reportcount")
    with open(SAMPLE_IMAGE, "rb") as f:
        analyze_resp = client.post(
            "/analyze/image", headers=headers,
            files={"file": ("fake_10.jpg", f, "image/jpeg")},
        )
    upload_id = analyze_resp.json()["id"]
    assert analyze_resp.json()["analysis_meta"].get("report_download_count") is None

    client.get(f"/my-uploads/{upload_id}/report", headers=headers)
    client.get(f"/my-uploads/{upload_id}/report", headers=headers)

    resp = client.get("/my-uploads", headers=headers)
    record = next(u for u in resp.json() if u["id"] == upload_id)
    assert record["analysis_meta"]["report_download_count"] == 2
    # the fields set at analyze-time must still be intact, not clobbered
    # by the dict-reassignment in download_report
    assert record["analysis_meta"]["model_version"] is not None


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


# ---------- self-service verdict confirmation (legacy rows only --
# compute_review_status no longer produces needs_confirmation for new
# analyses, see below) ----------

def test_compute_review_status_always_auto_approves():
    """No media type prompts the uploader to self-report a verdict the
    model couldn't determine -- not just for UNCERTAIN, for every verdict,
    regardless of media type."""
    assert compute_review_status("UNCERTAIN") == "auto_approved"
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


# --- Per-person deepfake scoring (multi-person videos) ---

import json  # noqa: E402
from urllib import error as urllib_error  # noqa: E402

import main  # noqa: E402
from main import analyze_deepfake, analyze_people, summarize_person, track_faces  # noqa: E402


def test_track_faces_keeps_two_side_by_side_people_apart_across_frames():
    left, right = (100, 100, 80, 80), (600, 100, 80, 80)
    frames = [
        [left, right],
        [right, (110, 105, 80, 80)],  # order swapped and left person moved slightly
        [(615, 98, 80, 80)],          # left person not visible in this frame
        [(105, 100, 80, 80), (608, 102, 80, 80)],
    ]
    tracks = sorted(track_faces(frames), key=lambda t: frames[t[0][0]][t[0][1]][0])
    assert len(tracks) == 2
    assert tracks[0] == [(0, 0), (1, 1), (3, 0)]          # left person, 3 frames
    assert tracks[1] == [(0, 1), (1, 0), (2, 0), (3, 1)]  # right person, all 4 frames


def test_track_faces_starts_a_new_person_when_a_face_jumps_too_far():
    frames = [[(100, 100, 80, 80)], [(100 + 80 * 3, 100, 80, 80)]]  # moved 3 face widths
    assert len(track_faces(frames, max_move=1.5)) == 2


def test_track_faces_splits_a_track_when_identity_disagrees_despite_close_position():
    # Two DIFFERENT people whose faces land in nearly the same screen
    # position one after another (e.g. across a scene cut in a compilation
    # video) must not be merged into one track just because the position is
    # close — this is the real conflation bug found on a real cut-heavy
    # promo video, where four different people got stitched into one fake
    # "Person 1" by position alone.
    boxes = [[(100, 100, 80, 80)], [(105, 102, 80, 80)]]
    e1 = torch.tensor([1.0, 0.0])
    e2 = torch.tensor([0.0, 1.0])  # orthogonal: a different identity
    tracks = track_faces(boxes, per_frame_embeddings=[[e1], [e2]])
    assert len(tracks) == 2


def test_track_faces_still_links_same_identity_when_position_is_close():
    boxes = [[(100, 100, 80, 80)], [(105, 102, 80, 80)]]
    e1 = torch.tensor([1.0, 0.0])
    e2 = torch.tensor([0.9, 0.43589])
    e2 = e2 / e2.norm()  # cosine sim with e1 ~0.9 — same person, natural frame-to-frame variation
    tracks = track_faces(boxes, per_frame_embeddings=[[e1], [e2]])
    assert len(tracks) == 1


def test_track_faces_without_embeddings_still_works_position_only():
    # Backward compatible: callers that don't pass embeddings (or whose
    # embedder isn't loaded) still get the original position-only behavior.
    left, right = (100, 100, 80, 80), (600, 100, 80, 80)
    frames = [[left, right], [right, (110, 105, 80, 80)]]
    assert len(track_faces(frames)) == 2


def test_summarize_person_averages_frames_and_reports_suspicion():
    # MANIPULATION_CLASSES order: deepfake, faceswap, real
    verdict, confidence, scores, suspicion = summarize_person([[0.1, 0.7, 0.2], [0.1, 0.5, 0.4]])
    assert verdict == "FACESWAP"
    assert confidence == pytest.approx(60.0)
    assert scores == {"deepfake": 10.0, "faceswap": 60.0, "real": 30.0}
    assert suspicion == pytest.approx(0.7)


class _BrightnessStubModel(torch.nn.Module):
    """Stands in for the face model: bright crops look like a face swap,
    dark crops look real. Lets analyze_people run without a checkpoint."""
    def forward(self, x):
        swap = (x.mean(dim=(1, 2, 3)) > 0).float()
        return torch.stack([torch.zeros_like(swap), swap * 4, (1 - swap) * 4], dim=1)


def _two_person_frames(n=10):
    # Left half dark (real person), right half bright (swapped person).
    arr = np.zeros((200, 400, 3), dtype=np.uint8)
    arr[:, 200:] = 230
    return [(Image.fromarray(arr), i * 0.5) for i in range(n)]


def _stub_per_person(monkeypatch, boxes_per_frame, embed_fn=None):
    """embed_fn(pil_crop) -> torch tensor, defaults to every crop sharing one
    identity (so existing tests, which only vary position, are unaffected by
    the identity gate) — pass a real one to test conflation/separation."""
    calls = iter(boxes_per_frame)
    monkeypatch.setattr(main, "_detect_faces", lambda img: next(calls))
    monkeypatch.setattr(main, "face_model", _BrightnessStubModel())
    monkeypatch.setattr(main, "face_detector", object())
    monkeypatch.setattr(main, "_embed_face", embed_fn or (lambda crop: torch.tensor([1.0, 0.0])))
    monkeypatch.setattr(main, "assess_video_quality", lambda frames, require_face=False: None)
    monkeypatch.setattr(main, "generate_heatmap", lambda model, img, idx, path: {
        "heatmap_path": path, "focus_region": "center", "focus_intensity": 0.5})


def test_analyze_people_flags_the_one_swapped_person_among_two(monkeypatch):
    frames = _two_person_frames()
    _stub_per_person(monkeypatch, [[(250, 50, 80, 80), (50, 50, 80, 80)]] * len(frames))
    result = analyze_people(frames, "two_people.mp4")

    assert result["verdict"] == "FACESWAP"
    assert result["face_count"] == 2
    people = result["people"]
    assert [p["person"] for p in people] == [1, 2]  # numbered left to right
    assert people[0]["verdict"] == "REAL"
    assert people[1]["verdict"] == "FACESWAP"
    assert people[1]["frames_seen"] == people[1]["frames_sampled"] == len(frames)
    assert result["class_scores"] == people[1]["class_scores"]
    assert "Person 2 was flagged" in result["explanation"]
    assert all(e["person"] == 2 for e in result["timeline"])  # most suspicious face per frame
    json.dumps(result)  # must be storable in the JSON columns as-is


def test_analyze_people_returns_none_when_no_one_is_visible_often_enough(monkeypatch):
    frames = _two_person_frames()
    boxes = [[(50, 50, 80, 80)]] + [[] for _ in range(len(frames) - 1)]  # 1 of 10 frames
    _stub_per_person(monkeypatch, boxes)
    assert analyze_people(frames, "mostly_empty.mp4") is None


def test_analyze_people_does_not_conflate_different_people_at_the_same_position(monkeypatch):
    # Regression test for a real bug found on a cut-heavy promo video: a
    # face box appears in the same screen position across the 10 sampled
    # frames (the real production sample count), but is actually a
    # DIFFERENT real person several times over (scene cuts between shots).
    # Position-only tracking stitched these into one fake "Person 1" and
    # scored their average — each distinct identity here appears in only 3
    # of 10 frames (same as the real video that surfaced this bug), under
    # the 4-frame minimum, so this must now fall back to the whole-frame
    # path rather than confidently attributing a conflated identity.
    frames = _two_person_frames(n=10)
    boxes = [[(50, 50, 80, 80)]] * 9 + [[]]  # same position in 9/10 frames
    identities = [torch.tensor([1.0, 0.0]), torch.tensor([0.0, 1.0]), torch.tensor([-1.0, 0.0])]
    embeds = iter([identities[i % 3] for i in range(9)])
    _stub_per_person(monkeypatch, boxes, embed_fn=lambda crop: next(embeds))
    assert analyze_people(frames, "scene_cuts.mp4") is None


def test_analyze_deepfake_is_uncertain_rather_than_crashing_with_no_models(monkeypatch):
    for name in ("face_model", "manipulation_model", "manipulation_feature_extractor", "temporal_gru"):
        monkeypatch.setattr(main, name, None)
    monkeypatch.setattr(main, "assess_video_quality", lambda frames, require_face=False: None)
    result = analyze_deepfake(_two_person_frames(), "no_models.mp4")
    assert result["verdict"] == "UNCERTAIN"
    assert result["confidence"] is None and result["people"] is None


# --- Fact-checking assistant ---

def test_fact_check_model_round_trips_via_db(db_session=None):
    db = SessionLocal()
    try:
        user = models.User(email="facttest@example.com", username="facttest",
                            hashed_password="x", is_verified=True)
        db.add(user)
        db.commit()
        db.refresh(user)

        fc = models.FactCheck(
            user_id=user.id, upload_id=None, claim="The sky is blue.",
            verdict="SUPPORTED", explanation="Multiple sources confirm this.",
            sources=[{"title": "Sky color", "url": "https://example.com", "snippet": "..."}],
        )
        db.add(fc)
        db.commit()
        db.refresh(fc)

        assert fc.id is not None
        assert fc.upload_id is None
        assert fc.sources[0]["title"] == "Sky color"
        assert fc.created_at is not None
    finally:
        db.query(models.FactCheck).filter(models.FactCheck.id == fc.id).delete()
        db.query(models.User).filter(models.User.email == "facttest@example.com").delete()
        db.commit()
        db.close()


import fact_check  # noqa: E402


def test_search_brave_returns_empty_list_without_an_api_key(monkeypatch):
    monkeypatch.setattr(fact_check, "BRAVE_API_KEY", None)
    assert fact_check.search_brave("is the sky blue") == []


def test_search_brave_parses_real_shaped_results(monkeypatch):
    monkeypatch.setattr(fact_check, "BRAVE_API_KEY", "fake-key-for-test")

    class _FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({
                "web": {"results": [
                    {"title": "Sky Color Explained", "url": "https://example.com/sky",
                     "description": "The sky appears blue due to Rayleigh scattering."},
                    {"title": "Second result", "url": "https://example.com/2",
                     "description": "Another snippet."},
                ]}
            }).encode()

    monkeypatch.setattr(fact_check.urllib_request, "urlopen", lambda req, timeout=10: _FakeResponse())
    results = fact_check.search_brave("why is the sky blue")
    assert len(results) == 2
    assert results[0] == {
        "title": "Sky Color Explained", "url": "https://example.com/sky",
        "snippet": "The sky appears blue due to Rayleigh scattering.",
    }


def test_search_brave_requests_undecorated_snippets(monkeypatch):
    """Brave highlights query-matched terms in snippets with <strong>
    markers by default, which rendered as literal "<strong>" text in the
    UI (snippets are shown as plain text, never parsed as HTML) --
    text_decorations=false asks Brave for clean text instead."""
    monkeypatch.setattr(fact_check, "BRAVE_API_KEY", "fake-key-for-test")

    class _FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({"web": {"results": []}}).encode()

    captured = {}
    def _fake_urlopen(req, timeout=10):
        captured["url"] = req.full_url
        return _FakeResponse()
    monkeypatch.setattr(fact_check.urllib_request, "urlopen", _fake_urlopen)

    fact_check.search_brave("why is the sky blue")
    assert "text_decorations=false" in captured["url"]


def test_search_brave_unescapes_html_entities_in_title_and_snippet(monkeypatch):
    """Brave still HTML-entity-encodes special characters (e.g. an
    apostrophe as &#x27;) even with text_decorations=false -- that param
    only controls the <strong> markers, not entity encoding."""
    monkeypatch.setattr(fact_check, "BRAVE_API_KEY", "fake-key-for-test")

    class _FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({
                "web": {"results": [
                    {"title": "Rayleigh&#x27;s law", "url": "https://example.com",
                     "description": "Named after Lord Rayleigh, who described it in the 1870&#x27;s &amp; beyond."},
                ]}
            }).encode()

    monkeypatch.setattr(fact_check.urllib_request, "urlopen", lambda req, timeout=10: _FakeResponse())
    results = fact_check.search_brave("rayleigh scattering")
    assert results[0]["title"] == "Rayleigh's law"
    assert results[0]["snippet"] == "Named after Lord Rayleigh, who described it in the 1870's & beyond."


def test_search_brave_returns_empty_list_on_request_failure(monkeypatch):
    monkeypatch.setattr(fact_check, "BRAVE_API_KEY", "fake-key-for-test")

    def _raise(*a, **kw):
        raise urllib_error.URLError("boom")

    monkeypatch.setattr(fact_check.urllib_request, "urlopen", _raise)
    assert fact_check.search_brave("anything") == []


def test_search_brave_returns_empty_list_on_read_phase_timeout(monkeypatch):
    """A TimeoutError/ConnectionResetError raised during resp.read() (not
    urlopen itself) is not wrapped in URLError and must still degrade to
    [] rather than escaping as an uncaught 500."""
    monkeypatch.setattr(fact_check, "BRAVE_API_KEY", "fake-key-for-test")

    class _TimingOutResponse:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            raise TimeoutError("timed out reading response")

    monkeypatch.setattr(fact_check.urllib_request, "urlopen", lambda req, timeout=10: _TimingOutResponse())
    assert fact_check.search_brave("anything") == []


class _FakeToolUseBlock:
    def __init__(self, input_dict):
        self.type = "tool_use"
        self.input = input_dict


class _FakeMessage:
    def __init__(self, input_dict):
        self.content = [_FakeToolUseBlock(input_dict)]


class _FakeMessagesAPI:
    def __init__(self, input_dict):
        self._input_dict = input_dict
        self.last_kwargs = None

    def create(self, **kwargs):
        self.last_kwargs = kwargs
        return _FakeMessage(self._input_dict)


class _FakeAnthropicClient:
    def __init__(self, input_dict):
        self.messages = _FakeMessagesAPI(input_dict)


def test_ask_claude_returns_structured_verdict_without_an_api_key(monkeypatch):
    monkeypatch.setattr(fact_check, "ANTHROPIC_API_KEY", None)
    result = fact_check.ask_claude("claim", [{"title": "t", "url": "u", "snippet": "s"}])
    assert result["verdict"] == "UNCLEAR"
    assert "DEV MODE" in result["explanation"] or "not configured" in result["explanation"].lower()
    assert result["cited_source_indices"] == []


def test_ask_claude_parses_the_tool_use_response(monkeypatch):
    monkeypatch.setattr(fact_check, "ANTHROPIC_API_KEY", "fake-key-for-test")
    fake_client = _FakeAnthropicClient({
        "verdict": "SUPPORTED", "explanation": "Source 1 confirms this directly.",
        "cited_source_indices": [0],
    })
    monkeypatch.setattr(fact_check, "_get_anthropic_client", lambda: fake_client)

    sources = [{"title": "A", "url": "https://a.example", "snippet": "confirms it"}]
    result = fact_check.ask_claude("the claim", sources)

    assert result == {
        "verdict": "SUPPORTED", "explanation": "Source 1 confirms this directly.",
        "cited_source_indices": [0],
    }
    # No vision block when no image_path is given.
    sent_messages = fake_client.messages.last_kwargs["messages"]
    user_content = sent_messages[0]["content"]
    assert isinstance(user_content, str) or all(b["type"] != "image" for b in user_content)


def test_ask_claude_falls_back_to_unclear_on_api_error(monkeypatch):
    monkeypatch.setattr(fact_check, "ANTHROPIC_API_KEY", "fake-key-for-test")

    class _RaisingMessagesAPI:
        def create(self, **kwargs):
            raise RuntimeError("simulated API failure")

    class _RaisingClient:
        messages = _RaisingMessagesAPI()

    monkeypatch.setattr(fact_check, "_get_anthropic_client", lambda: _RaisingClient())
    result = fact_check.ask_claude("claim", [{"title": "t", "url": "u", "snippet": "s"}])
    assert result["verdict"] == "UNCLEAR"
    assert result["cited_source_indices"] == []


class _FakeTextBlock:
    def __init__(self, text):
        self.type = "text"
        self.text = text


def test_ask_claude_falls_back_to_unclear_when_image_path_is_missing(monkeypatch):
    """A missing/corrupt file at image_path must degrade to the documented
    UNCLEAR fallback instead of raising uncaught — the image load now
    happens inside the same try/except as the API call."""
    monkeypatch.setattr(fact_check, "ANTHROPIC_API_KEY", "fake-key-for-test")
    fake_client = _FakeAnthropicClient({
        "verdict": "SUPPORTED", "explanation": "should never get here", "cited_source_indices": [],
    })
    monkeypatch.setattr(fact_check, "_get_anthropic_client", lambda: fake_client)

    result = fact_check.ask_claude(
        "claim", [{"title": "t", "url": "u", "snippet": "s"}],
        image_path="/nonexistent/path/does_not_exist.jpg",
    )
    assert result["verdict"] == "UNCLEAR"
    assert fake_client.messages.last_kwargs is None  # never even reached the API call


def test_ask_claude_processes_a_png_image_without_erroring(monkeypatch, tmp_path):
    """PNG is a first-class image format elsewhere in this app
    (IMAGE_EXTENSIONS in main.py); ask_claude must normalize it through PIL
    rather than hardcoding image/jpeg against non-JPEG bytes."""
    from PIL import Image as PILImage

    png_path = tmp_path / "claim_photo.png"
    PILImage.new("RGB", (40, 30), color=(10, 200, 50)).save(png_path, format="PNG")

    monkeypatch.setattr(fact_check, "ANTHROPIC_API_KEY", "fake-key-for-test")
    fake_client = _FakeAnthropicClient({
        "verdict": "SUPPORTED", "explanation": "looks fine", "cited_source_indices": [],
    })
    monkeypatch.setattr(fact_check, "_get_anthropic_client", lambda: fake_client)

    result = fact_check.ask_claude(
        "claim", [{"title": "t", "url": "u", "snippet": "s"}], image_path=str(png_path),
    )
    assert result["verdict"] == "SUPPORTED"
    assert fake_client.messages.last_kwargs is not None  # the API call was actually reached
    sent_content = fake_client.messages.last_kwargs["messages"][0]["content"]
    image_blocks = [b for b in sent_content if b.get("type") == "image"]
    assert len(image_blocks) == 1
    assert image_blocks[0]["source"]["media_type"] == "image/jpeg"  # normalized, regardless of PNG input


def test_ask_claude_falls_back_to_unclear_when_response_has_no_tool_use_block(monkeypatch):
    monkeypatch.setattr(fact_check, "ANTHROPIC_API_KEY", "fake-key-for-test")

    class _NoToolUseMessage:
        def __init__(self):
            self.content = [_FakeTextBlock("I can't help with that request.")]

    class _NoToolUseMessagesAPI:
        def create(self, **kwargs):
            return _NoToolUseMessage()

    class _NoToolUseClient:
        messages = _NoToolUseMessagesAPI()

    monkeypatch.setattr(fact_check, "_get_anthropic_client", lambda: _NoToolUseClient())
    result = fact_check.ask_claude("claim", [{"title": "t", "url": "u", "snippet": "s"}])
    assert result["verdict"] == "UNCLEAR"
    assert result["cited_source_indices"] == []


def test_run_fact_check_is_uncertain_with_no_search_results_and_never_calls_claude(monkeypatch):
    monkeypatch.setattr(fact_check, "search_brave", lambda claim: [])
    calls = []
    monkeypatch.setattr(fact_check, "ask_claude", lambda *a, **kw: calls.append(1))

    result = fact_check.run_fact_check("an unfindable claim")

    assert result == {
        "verdict": "UNCERTAIN",
        "explanation": "No relevant sources were found to check this claim against.",
        "sources": None,
    }
    assert calls == []  # Claude is never called — saves the cost on a dead end.


def test_run_fact_check_filters_sources_to_only_the_cited_ones(monkeypatch):
    sources = [
        {"title": "A", "url": "https://a.example", "snippet": "s1"},
        {"title": "B", "url": "https://b.example", "snippet": "s2"},
        {"title": "C", "url": "https://c.example", "snippet": "s3"},
    ]
    monkeypatch.setattr(fact_check, "search_brave", lambda claim: sources)
    monkeypatch.setattr(fact_check, "ask_claude", lambda claim, srcs, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "Confirmed by A and C.",
        "cited_source_indices": [0, 2],
    })

    result = fact_check.run_fact_check("some claim")

    assert result["verdict"] == "SUPPORTED"
    assert result["explanation"] == "Confirmed by A and C."
    assert result["sources"] == [sources[0], sources[2]]


# --- POST /fact-check and GET /fact-checks/recent ---


def test_fact_check_requires_auth():
    resp = client.post("/fact-check", data={"claim": "x"})
    assert resp.status_code == 401


def test_fact_check_standalone_with_no_media(monkeypatch):
    _, headers = _signup_and_login("factstandalone")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "Confirmed.",
        "sources": [{"title": "T", "url": "https://u", "snippet": "s"}],
    })

    resp = client.post("/fact-check", headers=headers, data={"claim": "the sky is blue"})

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verdict"] == "SUPPORTED"
    assert data["upload_id"] is None
    assert data["sources"][0]["title"] == "T"


def test_fact_check_embedded_reuses_an_existing_uploads_file(monkeypatch):
    _, headers = _signup_and_login("factembed")
    with open(SAMPLE_IMAGE, "rb") as f:
        upload_resp = client.post("/analyze/image", headers=headers,
                                   files={"file": ("fake_10.jpg", f, "image/jpeg")})
    upload_id = upload_resp.json()["id"]

    captured = {}
    def _fake_run(claim, image_path=None):
        captured["image_path"] = image_path
        return {"verdict": "UNCLEAR", "explanation": "Mixed evidence.", "sources": []}
    monkeypatch.setattr(main.fact_check, "run_fact_check", _fake_run)

    resp = client.post("/fact-check", headers=headers,
                        data={"claim": "this is AI-generated", "upload_id": str(upload_id)})

    assert resp.status_code == 200, resp.text
    assert resp.json()["upload_id"] == upload_id
    assert captured["image_path"] is not None  # reused the existing file, no new upload needed


@pytest.mark.skipif(not os.path.exists(AI_GENERATED_VIDEO), reason="sample video not present on this machine")
def test_fact_check_embedded_reuses_an_existing_video_uploads_extracted_frame(monkeypatch):
    """Reusing a VIDEO upload's id must extract a frame for Claude rather
    than handing the raw video file to the image-only vision API — and
    must leave the user's persisted original upload untouched (unlike the
    fresh-video-upload sub-path, this file is still needed by other
    features, e.g. re-viewing/re-downloading that upload)."""
    _, headers = _signup_and_login("factvidreuse")
    with open(AI_GENERATED_VIDEO, "rb") as f:
        upload_resp = client.post(
            "/analyze/video", headers=headers,
            files={"file": ("fact_check_video_src.mp4", f, "video/mp4")},
            data={"detection_type": "ai_generated"},
        )
    assert upload_resp.status_code == 200, upload_resp.text
    upload_id = upload_resp.json()["id"]
    # Saved under a random u<hex>_ prefix (see main._stored_name) so two
    # uploads of the same filename never collide -- match by suffix.
    matches = glob.glob(os.path.join(main.UPLOAD_DIR, "*_fact_check_video_src.mp4"))
    assert len(matches) == 1
    original_path = matches[0]
    assert os.path.exists(original_path)

    captured = {}
    def _fake_run(claim, image_path=None):
        captured["image_path"] = image_path
        captured["existed_during_call"] = image_path is not None and os.path.exists(image_path)
        return {"verdict": "UNCLEAR", "explanation": "e", "sources": []}
    monkeypatch.setattr(main.fact_check, "run_fact_check", _fake_run)

    resp = client.post("/fact-check", headers=headers,
                        data={"claim": "this video is AI-generated", "upload_id": str(upload_id)})

    assert resp.status_code == 200, resp.text
    assert captured["image_path"] is not None
    assert captured["existed_during_call"]
    assert captured["image_path"] != original_path  # a derived frame, not the raw video
    assert os.path.exists(original_path)  # the original persisted upload is untouched
    assert not os.path.exists(captured["image_path"])  # temp frame cleaned up after use


@needs_audio_model
def test_fact_check_embedded_with_audio_upload_sends_no_image(tmp_path, monkeypatch):
    """Reusing an AUDIO upload's id has no visual media to send — the
    claim-only text path must still run (image_path=None), not attempt to
    read/encode the raw audio bytes as an image."""
    fixture = _make_sine_wav(tmp_path / "tone.wav")
    _, headers = _signup_and_login("factaudioreuse")
    with open(fixture, "rb") as f:
        upload_resp = client.post("/analyze/audio", headers=headers,
                                   files={"file": ("tone.wav", f, "audio/wav")})
    assert upload_resp.status_code == 200, upload_resp.text
    upload_id = upload_resp.json()["id"]

    captured = {}
    def _fake_run(claim, image_path=None):
        captured["image_path"] = image_path
        return {"verdict": "UNCLEAR", "explanation": "e", "sources": []}
    monkeypatch.setattr(main.fact_check, "run_fact_check", _fake_run)

    resp = client.post("/fact-check", headers=headers,
                        data={"claim": "this audio is a deepfake", "upload_id": str(upload_id)})

    assert resp.status_code == 200, resp.text
    assert captured["image_path"] is None


def test_fact_check_rejects_another_users_upload_id(monkeypatch):
    _, headers_a = _signup_and_login("factowner")
    with open(SAMPLE_IMAGE, "rb") as f:
        upload_resp = client.post("/analyze/image", headers=headers_a,
                                   files={"file": ("fake_10.jpg", f, "image/jpeg")})
    upload_id = upload_resp.json()["id"]

    _, headers_b = _signup_and_login("factintruder")
    resp = client.post("/fact-check", headers=headers_b,
                        data={"claim": "x", "upload_id": str(upload_id)})
    assert resp.status_code == 404


@pytest.mark.skipif(not os.path.exists(SAMPLE_IMAGE), reason="sample data not present on this machine")
def test_fact_check_with_fresh_image_upload(monkeypatch):
    """Posting a raw file (no upload_id) for an image takes the
    validate-and-save-new-file sub-path: the uploaded file is verified via
    PIL and used directly as the media (media_path = file_path), so it must
    be kept on disk afterwards — mirroring the upload_id-reuse sub-path,
    which also just points at an already-saved file."""
    _, headers = _signup_and_login("factfreshimg")
    captured = {}
    def _fake_run(claim, image_path=None):
        captured["image_path"] = image_path
        return {"verdict": "UNCLEAR", "explanation": "e", "sources": []}
    monkeypatch.setattr(main.fact_check, "run_fact_check", _fake_run)

    with open(SAMPLE_IMAGE, "rb") as f:
        resp = client.post(
            "/fact-check", headers=headers,
            data={"claim": "this photo is AI-generated"},
            files={"file": ("fresh_fact_check.jpg", f, "image/jpeg")},
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["verdict"] == "UNCLEAR"
    # Saved under a random u<hex>_ prefix (see main._stored_name) -- match
    # by suffix rather than the exact pre-fix filename.
    assert captured["image_path"] is not None
    assert os.path.dirname(captured["image_path"]) == main.UPLOAD_DIR
    assert os.path.basename(captured["image_path"]).endswith("_fresh_fact_check.jpg")
    assert os.path.exists(captured["image_path"])  # kept, exactly like the upload_id sub-path


@pytest.mark.skipif(not os.path.exists(DEEPFAKE_VIDEO), reason="sample video not present on this machine")
def test_fact_check_with_fresh_video_upload_extracts_frame_and_deletes_original(monkeypatch):
    """Posting a raw video file takes the video sub-path: a middle frame is
    extracted and used as the media. Nothing references the full original
    video once that frame exists, so it must be deleted rather than leaked
    into uploads/ forever (the orphaned-video-file leak fix)."""
    _, headers = _signup_and_login("factfreshvid")
    captured = {}
    def _fake_run(claim, image_path=None):
        captured["image_path"] = image_path
        return {"verdict": "UNCLEAR", "explanation": "e", "sources": []}
    monkeypatch.setattr(main.fact_check, "run_fact_check", _fake_run)

    with open(DEEPFAKE_VIDEO, "rb") as f:
        resp = client.post(
            "/fact-check", headers=headers,
            data={"claim": "this video is a deepfake"},
            files={"file": ("fresh_fact_check_video.mp4", f, "video/mp4")},
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["verdict"] == "UNCLEAR"
    # Saved/extracted names carry a random u<hex>_ prefix (see
    # main._stored_name) -- match by suffix. The ".mp4" (no ".jpg") suffix
    # pattern below can't accidentally match the extracted ".mp4.jpg" frame.
    assert not glob.glob(os.path.join(main.UPLOAD_DIR, "*_fresh_fact_check_video.mp4"))  # the leak fix: original video is gone
    assert captured["image_path"] is not None
    frame_name = os.path.basename(captured["image_path"])
    assert frame_name.startswith("factcheck_frame_") and frame_name.endswith("_fresh_fact_check_video.mp4.jpg")
    assert os.path.exists(captured["image_path"])  # kept instead of the original


def test_fact_check_rejects_invalid_file_and_cleans_up_the_upload():
    """The validate-and-save-new-file sub-path's failure branch: an invalid
    file is rejected with 400 and the just-saved file must not be left
    behind on disk (same cleanup instinct the leak fix applies to the
    success path)."""
    _, headers = _signup_and_login("factbadfile")
    resp = client.post(
        "/fact-check", headers=headers,
        data={"claim": "x"},
        files={"file": ("not_a_real_file.jpg", b"this is definitely not an image", "image/jpeg")},
    )
    assert resp.status_code == 400
    assert "valid image or video" in resp.json()["detail"].lower()
    assert not os.path.exists(os.path.join(main.UPLOAD_DIR, "not_a_real_file.jpg"))


def test_fact_check_enforces_the_daily_cap(monkeypatch):
    _, headers = _signup_and_login("factcap")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "UNCLEAR", "explanation": "e", "sources": [],
    })
    monkeypatch.setattr(main, "FACT_CHECK_DAILY_LIMIT", 2)

    for _ in range(2):
        resp = client.post("/fact-check", headers=headers, data={"claim": "x"})
        assert resp.status_code == 200, resp.text

    resp = client.post("/fact-check", headers=headers, data={"claim": "one too many"})
    assert resp.status_code == 429


def test_recent_fact_checks_lists_only_this_users_standalone_checks(monkeypatch):
    _, headers = _signup_and_login("factrecent")
    monkeypatch.setattr(main.fact_check, "run_fact_check", lambda claim, image_path=None: {
        "verdict": "SUPPORTED", "explanation": "e", "sources": [],
    })
    # A standalone check (upload_id=None) for this user.
    client.post("/fact-check", headers=headers, data={"claim": "standalone claim"})
    # An embedded check (upload_id set) for this same user — must NOT appear.
    with open(SAMPLE_IMAGE, "rb") as f:
        upload_resp = client.post("/analyze/image", headers=headers,
                                   files={"file": ("fake_10.jpg", f, "image/jpeg")})
    client.post("/fact-check", headers=headers,
                data={"claim": "embedded claim", "upload_id": str(upload_resp.json()["id"])})
    # Another user's standalone check — must NOT appear.
    _, other_headers = _signup_and_login("factrecentother")
    client.post("/fact-check", headers=other_headers, data={"claim": "someone else's claim"})

    resp = client.get("/fact-checks/recent", headers=headers)
    assert resp.status_code == 200, resp.text
    claims = [fc["claim"] for fc in resp.json()]
    assert claims == ["standalone claim"]


# ---------- geolocation ----------

import geolocation  # noqa: E402


class _FakeGeocodedLocation:
    def __init__(self, address):
        self.address = address


def test_reverse_geocode_returns_address_from_nominatim(monkeypatch):
    monkeypatch.setattr(
        geolocation, "_rate_limited_reverse",
        lambda query, **kw: _FakeGeocodedLocation("Seattle, Washington, United States"),
    )
    assert geolocation.reverse_geocode(47.6, -122.3) == "Seattle, Washington, United States"


def test_reverse_geocode_degrades_to_none_on_no_result(monkeypatch):
    monkeypatch.setattr(geolocation, "_rate_limited_reverse", lambda query, **kw: None)
    assert geolocation.reverse_geocode(0.0, 0.0) is None


def test_reverse_geocode_degrades_to_none_on_failure(monkeypatch):
    def _raise(query, **kw):
        raise TimeoutError("nominatim timed out")
    monkeypatch.setattr(geolocation, "_rate_limited_reverse", _raise)
    assert geolocation.reverse_geocode(1.0, 1.0) is None


class _FakeGeoTensor:
    """Minimal stand-in for the torch tensors GeoCLIP.predict returns —
    just enough surface (.tolist()) for analyze_geolocation to consume,
    without needing the real model loaded in every test run."""
    def __init__(self, rows):
        self._rows = rows
    def tolist(self):
        return self._rows


class _FakeGeoCLIPModel:
    def __init__(self, gps_rows, prob_rows):
        self._gps_rows = gps_rows
        self._prob_rows = prob_rows
    def predict(self, image_path, top_k=5):
        return _FakeGeoTensor(self._gps_rows), _FakeGeoTensor(self._prob_rows)


def test_analyze_geolocation_with_no_geoclip_model_returns_exif_only(monkeypatch, tmp_path):
    monkeypatch.setattr(geolocation, "geoclip_model", None)
    monkeypatch.setattr(geolocation, "reverse_geocode", lambda lat, lon: "Lahore, Pakistan")
    result = geolocation.analyze_geolocation(
        str(tmp_path / "x.jpg"), exif_gps={"gps_latitude": 31.52, "gps_longitude": 74.36},
    )
    assert result["exif"] == {"latitude": 31.52, "longitude": 74.36, "place_name": "Lahore, Pakistan"}
    assert result["visual_candidates"] == []
    assert result["mismatch"] is False
    assert result["mismatch_distance_km"] is None


def test_analyze_geolocation_with_no_exif_returns_visual_candidates_only(monkeypatch, tmp_path):
    fake_model = _FakeGeoCLIPModel([[48.93, -122.26], [48.94, -122.25]], [0.03, 0.02])
    monkeypatch.setattr(geolocation, "geoclip_model", fake_model)
    monkeypatch.setattr(geolocation, "reverse_geocode", lambda lat, lon: f"{lat},{lon} place")
    result = geolocation.analyze_geolocation(str(tmp_path / "x.jpg"), exif_gps=None)
    assert result["exif"] is None
    assert len(result["visual_candidates"]) == 2
    assert result["visual_candidates"][0]["latitude"] == 48.93
    assert result["visual_candidates"][0]["probability"] == 0.03
    assert result["mismatch"] is False
    assert result["mismatch_distance_km"] is None


def test_analyze_geolocation_flags_mismatch_when_exif_and_visual_disagree(monkeypatch, tmp_path):
    """EXIF says Lahore; the visual top candidate is Seattle — thousands of
    km apart, well past MISMATCH_THRESHOLD_KM."""
    fake_model = _FakeGeoCLIPModel([[47.6, -122.3]], [0.5])
    monkeypatch.setattr(geolocation, "geoclip_model", fake_model)
    monkeypatch.setattr(geolocation, "reverse_geocode", lambda lat, lon: "somewhere")
    result = geolocation.analyze_geolocation(
        str(tmp_path / "x.jpg"), exif_gps={"gps_latitude": 31.52, "gps_longitude": 74.36},
    )
    assert result["mismatch"] is True
    assert result["mismatch_distance_km"] > geolocation.MISMATCH_THRESHOLD_KM


def test_analyze_geolocation_no_mismatch_when_exif_and_visual_agree(monkeypatch, tmp_path):
    fake_model = _FakeGeoCLIPModel([[31.53, 74.37]], [0.5])  # ~1-2km from the EXIF point
    monkeypatch.setattr(geolocation, "geoclip_model", fake_model)
    monkeypatch.setattr(geolocation, "reverse_geocode", lambda lat, lon: "somewhere")
    result = geolocation.analyze_geolocation(
        str(tmp_path / "x.jpg"), exif_gps={"gps_latitude": 31.52, "gps_longitude": 74.36},
    )
    assert result["mismatch"] is False
    assert result["mismatch_distance_km"] < geolocation.MISMATCH_THRESHOLD_KM


def test_geolocate_endpoint_requires_auth():
    with open(SAMPLE_IMAGE, "rb") as f:
        resp = client.post("/geolocate", files={"file": ("x.jpg", f, "image/jpeg")})
    assert resp.status_code == 401


def test_geolocate_endpoint_rejects_invalid_file():
    _, headers = _signup_and_login("geoinvalid")
    resp = client.post("/geolocate", headers=headers,
                        files={"file": ("not_an_image.jpg", io.BytesIO(b"not an image"), "image/jpeg")})
    assert resp.status_code == 400


def test_geolocate_endpoint_combines_exif_and_visual_estimate(monkeypatch, tmp_path):
    _, headers = _signup_and_login("geoendpoint")

    def _fake_analyze(image_path, exif_gps=None):
        return {
            "exif": {"latitude": 31.52, "longitude": 74.36, "place_name": "Lahore, Pakistan"},
            "visual_candidates": [
                {"latitude": 31.53, "longitude": 74.37, "probability": 0.4, "place_name": "Lahore, Pakistan"},
            ],
            "mismatch": False,
            "mismatch_distance_km": 1.5,
        }
    monkeypatch.setattr(main.geolocation, "analyze_geolocation", _fake_analyze)

    image_path = _make_image_with_exif(tmp_path / "geo_exif_test.jpg")
    with open(image_path, "rb") as f:
        resp = client.post("/geolocate", headers=headers,
                            files={"file": ("geo_exif_test.jpg", f, "image/jpeg")})

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["id"] is not None
    assert data["exif"]["place_name"] == "Lahore, Pakistan"
    assert len(data["visual_candidates"]) == 1
    assert data["mismatch"] is False
    assert data["mismatch_distance_km"] == 1.5
    assert data["verification_verdict"] is None  # not verified yet


def test_geolocate_endpoint_persists_the_uploaded_file(monkeypatch):
    """Unlike the feature's first (deliberately stateless) cut, every
    check now gets a real DB row and keeps its file on disk — matching
    every other analysis endpoint, and needed so /geolocate/{id}/verify
    can look the file back up without a second upload."""
    _, headers = _signup_and_login("geopersist")
    monkeypatch.setattr(main.geolocation, "analyze_geolocation", lambda image_path, exif_gps=None: {
        "exif": None, "visual_candidates": [], "mismatch": False, "mismatch_distance_km": None,
    })

    with open(SAMPLE_IMAGE, "rb") as f:
        resp = client.post("/geolocate", headers=headers,
                            files={"file": ("geo_persist_test.jpg", f, "image/jpeg")})
    assert resp.status_code == 200, resp.text
    # Saved under a random u<hex>_ prefix (see main._stored_name) -- match
    # by suffix rather than the exact pre-fix filename.
    matches = glob.glob(os.path.join(main.UPLOAD_DIR, "*_geo_persist_test.jpg"))
    assert len(matches) == 1
    assert os.path.exists(matches[0])


def test_geolocate_endpoint_appears_in_recent_geolocations(monkeypatch):
    _, headers = _signup_and_login("georecent")
    monkeypatch.setattr(main.geolocation, "analyze_geolocation", lambda image_path, exif_gps=None: {
        "exif": {"latitude": 1.0, "longitude": 2.0, "place_name": "Nowhere"},
        "visual_candidates": [], "mismatch": False, "mismatch_distance_km": None,
    })
    with open(SAMPLE_IMAGE, "rb") as f:
        resp = client.post("/geolocate", headers=headers,
                            files={"file": ("geo_recent_test.jpg", f, "image/jpeg")})
    created_id = resp.json()["id"]

    resp = client.get("/geolocations/recent", headers=headers)
    assert resp.status_code == 200, resp.text
    ids = [g["id"] for g in resp.json()]
    assert created_id in ids


def test_recent_geolocations_only_lists_this_users_checks(monkeypatch):
    _, headers_a = _signup_and_login("geoownera")
    monkeypatch.setattr(main.geolocation, "analyze_geolocation", lambda image_path, exif_gps=None: {
        "exif": None, "visual_candidates": [], "mismatch": False, "mismatch_distance_km": None,
    })
    with open(SAMPLE_IMAGE, "rb") as f:
        client.post("/geolocate", headers=headers_a, files={"file": ("geo_owner_a.jpg", f, "image/jpeg")})

    _, headers_b = _signup_and_login("geoownerb")
    resp = client.get("/geolocations/recent", headers=headers_b)
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


def test_verify_geolocation_endpoint_updates_the_record(monkeypatch):
    _, headers = _signup_and_login("geoverify")
    monkeypatch.setattr(main.geolocation, "analyze_geolocation", lambda image_path, exif_gps=None: {
        "exif": None,
        "visual_candidates": [{"latitude": 1.0, "longitude": 2.0, "probability": 0.5, "place_name": "Nowhere"}],
        "mismatch": False, "mismatch_distance_km": None,
    })
    with open(SAMPLE_IMAGE, "rb") as f:
        resp = client.post("/geolocate", headers=headers, files={"file": ("geo_verify_test.jpg", f, "image/jpeg")})
    geo_id = resp.json()["id"]

    def _fake_verify(image_path, candidates):
        return {
            "verdict": "MATCH", "matched_candidate_index": 0, "explanation": "The building matches.",
            "comparisons": [{"candidate_index": 0, "image_source": "street_view", "image_base64": "abc"}],
        }
    monkeypatch.setattr(main.geolocation, "verify_candidates_with_claude", _fake_verify)

    resp = client.post(f"/geolocate/{geo_id}/verify", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verification_verdict"] == "MATCH"
    assert data["verification_matched_index"] == 0
    assert data["verification_explanation"] == "The building matches."
    assert data["verification_comparisons"][0]["image_source"] == "street_view"
    assert data["verified_at"] is not None


def test_verify_geolocation_endpoint_rejects_another_users_check(monkeypatch):
    _, headers_a = _signup_and_login("geoverifyownera")
    monkeypatch.setattr(main.geolocation, "analyze_geolocation", lambda image_path, exif_gps=None: {
        "exif": None,
        "visual_candidates": [{"latitude": 1.0, "longitude": 2.0, "probability": 0.5, "place_name": "Nowhere"}],
        "mismatch": False, "mismatch_distance_km": None,
    })
    with open(SAMPLE_IMAGE, "rb") as f:
        resp = client.post("/geolocate", headers=headers_a, files={"file": ("geo_verify_owner_a.jpg", f, "image/jpeg")})
    geo_id = resp.json()["id"]

    _, headers_b = _signup_and_login("geoverifyintruder")
    resp = client.post(f"/geolocate/{geo_id}/verify", headers=headers_b)
    assert resp.status_code == 404


def test_verify_geolocation_endpoint_rejects_when_no_visual_candidates(monkeypatch):
    _, headers = _signup_and_login("geoverifynocand")
    monkeypatch.setattr(main.geolocation, "analyze_geolocation", lambda image_path, exif_gps=None: {
        "exif": {"latitude": 1.0, "longitude": 2.0, "place_name": "Nowhere"},
        "visual_candidates": [], "mismatch": False, "mismatch_distance_km": None,
    })
    with open(SAMPLE_IMAGE, "rb") as f:
        resp = client.post("/geolocate", headers=headers, files={"file": ("geo_verify_nocand.jpg", f, "image/jpeg")})
    geo_id = resp.json()["id"]

    resp = client.post(f"/geolocate/{geo_id}/verify", headers=headers)
    assert resp.status_code == 400


def test_verify_geolocation_endpoint_enforces_the_daily_cap(monkeypatch):
    _, headers = _signup_and_login("geoverifycap")
    monkeypatch.setattr(main.geolocation, "analyze_geolocation", lambda image_path, exif_gps=None: {
        "exif": None,
        "visual_candidates": [{"latitude": 1.0, "longitude": 2.0, "probability": 0.5, "place_name": "Nowhere"}],
        "mismatch": False, "mismatch_distance_km": None,
    })
    monkeypatch.setattr(main.geolocation, "verify_candidates_with_claude", lambda image_path, candidates: {
        "verdict": "UNCERTAIN", "matched_candidate_index": None, "explanation": "e", "comparisons": [],
    })
    monkeypatch.setattr(main, "STREETVIEW_VERIFY_DAILY_LIMIT", 2)

    geo_ids = []
    for i in range(3):
        with open(SAMPLE_IMAGE, "rb") as f:
            resp = client.post("/geolocate", headers=headers, files={"file": (f"geo_verify_cap_{i}.jpg", f, "image/jpeg")})
        geo_ids.append(resp.json()["id"])

    for geo_id in geo_ids[:2]:
        resp = client.post(f"/geolocate/{geo_id}/verify", headers=headers)
        assert resp.status_code == 200, resp.text

    resp = client.post(f"/geolocate/{geo_ids[2]}/verify", headers=headers)
    assert resp.status_code == 429


# ---------- Street View verification (geolocation.verify_candidates_with_claude) ----------

def _tiny_jpeg_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), color=(50, 100, 150)).save(buf, format="JPEG")
    return buf.getvalue()


_SAMPLE_CANDIDATES = [
    {"latitude": 1.0, "longitude": 2.0, "probability": 0.5, "place_name": "A"},
    {"latitude": 3.0, "longitude": 4.0, "probability": 0.3, "place_name": "B"},
]


def test_verify_candidates_with_claude_dev_mode_without_google_key(monkeypatch, tmp_path):
    monkeypatch.setattr(geolocation, "GOOGLE_MAPS_API_KEY", None)
    monkeypatch.setattr(geolocation, "ANTHROPIC_API_KEY", "fake-key-for-test")
    img_path = tmp_path / "x.jpg"
    img_path.write_bytes(_tiny_jpeg_bytes())
    result = geolocation.verify_candidates_with_claude(str(img_path), _SAMPLE_CANDIDATES)
    assert result["verdict"] == "UNCERTAIN"
    assert result["matched_candidate_index"] is None
    assert result["comparisons"] == []
    assert "DEV MODE" in result["explanation"]


def test_street_view_covers_returns_true_on_ok_status(monkeypatch):
    monkeypatch.setattr(geolocation, "GOOGLE_MAPS_API_KEY", "fake-key-for-test")

    class _FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({"status": "OK"}).encode()

    monkeypatch.setattr(geolocation.urllib_request, "urlopen", lambda url, timeout=10: _FakeResponse())
    assert geolocation._street_view_covers(1.0, 2.0) is True


def test_street_view_covers_returns_false_on_zero_results(monkeypatch):
    monkeypatch.setattr(geolocation, "GOOGLE_MAPS_API_KEY", "fake-key-for-test")

    class _FakeResponse:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({"status": "ZERO_RESULTS"}).encode()

    monkeypatch.setattr(geolocation.urllib_request, "urlopen", lambda url, timeout=10: _FakeResponse())
    assert geolocation._street_view_covers(1.0, 2.0) is False


def test_street_view_covers_degrades_to_false_on_request_failure(monkeypatch):
    monkeypatch.setattr(geolocation, "GOOGLE_MAPS_API_KEY", "fake-key-for-test")

    def _raise(url, timeout=10):
        raise urllib_error.URLError("boom")
    monkeypatch.setattr(geolocation.urllib_request, "urlopen", _raise)
    assert geolocation._street_view_covers(1.0, 2.0) is False


def test_fetch_image_degrades_to_none_on_request_failure(monkeypatch):
    def _raise(url, timeout=10):
        raise urllib_error.URLError("boom")
    monkeypatch.setattr(geolocation.urllib_request, "urlopen", _raise)
    assert geolocation._fetch_image("https://example.com", {"a": "b"}) is None


def test_verify_candidates_with_claude_fetches_images_and_reports_match(monkeypatch, tmp_path):
    monkeypatch.setattr(geolocation, "GOOGLE_MAPS_API_KEY", "fake-key-for-test")
    monkeypatch.setattr(geolocation, "ANTHROPIC_API_KEY", "fake-key-for-test")
    # Alternate coverage so both the street_view and satellite fetch paths are exercised.
    monkeypatch.setattr(geolocation, "_street_view_covers", lambda lat, lon: lat == 1.0)
    monkeypatch.setattr(geolocation, "_fetch_street_view_image", lambda lat, lon: _tiny_jpeg_bytes())
    monkeypatch.setattr(geolocation, "_fetch_satellite_image", lambda lat, lon: _tiny_jpeg_bytes())

    fake_client = _FakeAnthropicClient({
        "verdict": "MATCH", "matched_candidate_index": 0, "explanation": "The storefront sign matches exactly.",
    })
    monkeypatch.setattr(geolocation, "_get_anthropic_client", lambda: fake_client)

    img_path = tmp_path / "original.jpg"
    img_path.write_bytes(_tiny_jpeg_bytes())
    result = geolocation.verify_candidates_with_claude(str(img_path), _SAMPLE_CANDIDATES)

    assert result["verdict"] == "MATCH"
    assert result["matched_candidate_index"] == 0
    assert result["explanation"] == "The storefront sign matches exactly."
    assert len(result["comparisons"]) == 2
    assert result["comparisons"][0]["image_source"] == "street_view"
    assert result["comparisons"][1]["image_source"] == "satellite"
    assert all(c["image_base64"] for c in result["comparisons"])


def test_verify_candidates_with_claude_limits_to_max_verify_candidates(monkeypatch, tmp_path):
    monkeypatch.setattr(geolocation, "GOOGLE_MAPS_API_KEY", "fake-key-for-test")
    monkeypatch.setattr(geolocation, "ANTHROPIC_API_KEY", "fake-key-for-test")
    monkeypatch.setattr(geolocation, "_street_view_covers", lambda lat, lon: True)
    monkeypatch.setattr(geolocation, "_fetch_street_view_image", lambda lat, lon: _tiny_jpeg_bytes())

    fake_client = _FakeAnthropicClient({
        "verdict": "NO_MATCH", "matched_candidate_index": -1, "explanation": "None of these match.",
    })
    monkeypatch.setattr(geolocation, "_get_anthropic_client", lambda: fake_client)

    five_candidates = _SAMPLE_CANDIDATES + [
        {"latitude": 5.0, "longitude": 6.0, "probability": 0.1, "place_name": "C"},
        {"latitude": 7.0, "longitude": 8.0, "probability": 0.05, "place_name": "D"},
        {"latitude": 9.0, "longitude": 10.0, "probability": 0.02, "place_name": "E"},
    ]
    img_path = tmp_path / "original.jpg"
    img_path.write_bytes(_tiny_jpeg_bytes())
    result = geolocation.verify_candidates_with_claude(str(img_path), five_candidates)

    assert len(result["comparisons"]) == geolocation.MAX_VERIFY_CANDIDATES
    assert result["matched_candidate_index"] is None  # NO_MATCH, never surfaces an index


def test_verify_candidates_with_claude_handles_unavailable_imagery(monkeypatch, tmp_path):
    monkeypatch.setattr(geolocation, "GOOGLE_MAPS_API_KEY", "fake-key-for-test")
    monkeypatch.setattr(geolocation, "ANTHROPIC_API_KEY", "fake-key-for-test")
    monkeypatch.setattr(geolocation, "_street_view_covers", lambda lat, lon: False)
    monkeypatch.setattr(geolocation, "_fetch_satellite_image", lambda lat, lon: None)  # no imagery at all

    fake_client = _FakeAnthropicClient({
        "verdict": "UNCERTAIN", "matched_candidate_index": -1, "explanation": "No imagery was available to compare.",
    })
    monkeypatch.setattr(geolocation, "_get_anthropic_client", lambda: fake_client)

    img_path = tmp_path / "original.jpg"
    img_path.write_bytes(_tiny_jpeg_bytes())
    result = geolocation.verify_candidates_with_claude(str(img_path), _SAMPLE_CANDIDATES)

    assert result["comparisons"][0]["image_source"] == "unavailable"
    assert result["comparisons"][0]["image_base64"] is None


def test_verify_candidates_with_claude_falls_back_on_api_error(monkeypatch, tmp_path):
    monkeypatch.setattr(geolocation, "GOOGLE_MAPS_API_KEY", "fake-key-for-test")
    monkeypatch.setattr(geolocation, "ANTHROPIC_API_KEY", "fake-key-for-test")
    monkeypatch.setattr(geolocation, "_street_view_covers", lambda lat, lon: True)
    monkeypatch.setattr(geolocation, "_fetch_street_view_image", lambda lat, lon: _tiny_jpeg_bytes())

    class _RaisingMessagesAPI:
        def create(self, **kwargs):
            raise RuntimeError("simulated API failure")

    class _RaisingClient:
        messages = _RaisingMessagesAPI()

    monkeypatch.setattr(geolocation, "_get_anthropic_client", lambda: _RaisingClient())

    img_path = tmp_path / "original.jpg"
    img_path.write_bytes(_tiny_jpeg_bytes())
    result = geolocation.verify_candidates_with_claude(str(img_path), _SAMPLE_CANDIDATES)

    assert result["verdict"] == "UNCERTAIN"
    assert result["matched_candidate_index"] is None
    # Comparisons (the real fetched images) are still returned even though
    # the Claude call itself failed -- the fetch work isn't wasted.
    assert len(result["comparisons"]) == 2


def test_same_filename_gets_distinct_stored_names_and_displays_original():
    """Two uploads called photo.jpg must not share a path, or the second
    would overwrite the first (and its heatmap); the API still shows the
    original name."""
    from types import SimpleNamespace
    import main
    a = main._stored_name(SimpleNamespace(filename="photo.jpg"))
    b = main._stored_name(SimpleNamespace(filename="photo.jpg"))
    assert a != b
    assert a.endswith("_photo.jpg")
    assert models.Upload(file_path=os.path.join("uploads", a)).filename == "photo.jpg"


def test_stored_name_cannot_escape_the_upload_folder():
    from types import SimpleNamespace
    import main
    name = main._stored_name(SimpleNamespace(filename="../../etc/passwd"))
    assert "/" not in name and "\\" not in name and name.endswith("_passwd")
    assert main._stored_name(SimpleNamespace(filename=None)).endswith("_upload")
