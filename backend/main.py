from fastapi import FastAPI, Depends, Form, HTTPException, Request, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, Response
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session
import hashlib, html, json, os, re, secrets, shutil, time, torch, torch.nn as nn
from datetime import datetime, timedelta
from urllib import request as urllib_request, error as urllib_error
from torchvision import transforms, models as tv_models
from PIL import Image, UnidentifiedImageError
from PIL.ExifTags import TAGS, GPSTAGS
import cv2
from hachoir.parser import createParser
from hachoir.metadata import extractMetadata
import c2pa
import numpy as np
import soundfile as sf
import torchaudio
from moviepy import AudioFileClip
from pytorch_grad_cam import GradCAM
from pytorch_grad_cam.utils.model_targets import ClassifierOutputTarget
from pytorch_grad_cam.utils.image import show_cam_on_image
from facenet_pytorch import InceptionResnetV1

import models, schemas, auth, billing, gating, payments, plans, subscriptions, teams
import fact_check
import geolocation
from database import engine, get_db, Base
from report import generate_report_pdf, _case_id_for, _upload_id_from_case_id

Base.metadata.create_all(bind=engine)

# Lightweight migration: add detection_type to an existing uploads table
# from before this column existed, without touching existing rows.
_inspector = inspect(engine)
if "uploads" in _inspector.get_table_names():
    existing_cols = {c["name"] for c in _inspector.get_columns("uploads")}
    if "detection_type" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN detection_type VARCHAR"))
            conn.commit()
    if "class_scores" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN class_scores JSON"))
            conn.commit()
    if "file_hash" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN file_hash VARCHAR"))
            conn.commit()
    if "timeline" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN timeline JSON"))
            conn.commit()
    if "file_metadata" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN file_metadata JSON"))
            conn.commit()
    if "review_status" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN review_status VARCHAR"))
            conn.execute(text("UPDATE uploads SET review_status = 'auto_approved' WHERE review_status IS NULL"))
            conn.commit()
    else:
        # Earlier revision of this feature used an admin-approval queue with
        # different status values — normalize any leftover rows to the
        # current self-confirmation scheme so nothing gets silently stuck.
        with engine.connect() as conn:
            conn.execute(text("UPDATE uploads SET review_status = 'needs_confirmation' WHERE review_status = 'needs_review'"))
            conn.execute(text("UPDATE uploads SET review_status = 'confirmed' WHERE review_status IN ('approved', 'rejected')"))
            conn.commit()
    if "original_verdict" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN original_verdict VARCHAR"))
            conn.commit()
    if "confirmed_at" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN confirmed_at TIMESTAMP"))
            conn.commit()
    if "provenance" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN provenance JSON"))
            conn.commit()
    if "analysis_meta" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN analysis_meta JSON"))
            conn.commit()
    if "audio_analysis" not in existing_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE uploads ADD COLUMN audio_analysis JSON"))
            conn.commit()

if "users" in _inspector.get_table_names():
    existing_user_cols = {c["name"] for c in _inspector.get_columns("users")}
    if "username" not in existing_user_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN username VARCHAR"))
            conn.commit()
        # Backfill accounts that predate usernames with a derived, unique
        # placeholder so existing logins keep working without being forced
        # through a "set your username" flow that was never asked for.
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT id, email FROM users WHERE username IS NULL")).fetchall()
            taken = set()
            for row in rows:
                base = "".join(ch for ch in row.email.split("@")[0] if ch.isalnum() or ch == "_")[:28] or "user"
                candidate, suffix = base, 0
                while candidate in taken:
                    suffix += 1
                    candidate = f"{base}{suffix}"
                taken.add(candidate)
                conn.execute(text("UPDATE users SET username = :username WHERE id = :id"), {"username": candidate, "id": row.id})
            conn.commit()
        with engine.connect() as conn:
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username_unique ON users (username)"))
            conn.commit()
    if "is_verified" not in existing_user_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN is_verified BOOLEAN"))
            # Accounts created before email verification existed are
            # grandfathered in as verified — otherwise every existing user
            # would be locked out of login the moment this deploys.
            conn.execute(text("UPDATE users SET is_verified = :v WHERE is_verified IS NULL"), {"v": True})
            conn.commit()
    if "verification_token_hash" not in existing_user_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN verification_token_hash VARCHAR"))
            conn.commit()
    if "verification_token_expires" not in existing_user_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN verification_token_expires TIMESTAMP"))
            conn.commit()
    if "reset_token_hash" not in existing_user_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN reset_token_hash VARCHAR"))
            conn.commit()
    if "reset_token_expires" not in existing_user_cols:
        with engine.connect() as conn:
            # TIMESTAMP, not DATETIME — the latter isn't a valid Postgres
            # type and previously took production down on a live migration
            # for this exact column pattern (see verification_token_expires
            # above / the username-and-email-verification incident).
            conn.execute(text("ALTER TABLE users ADD COLUMN reset_token_expires TIMESTAMP"))
            conn.commit()
    if "stripe_customer_id" not in existing_user_cols:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE users ADD COLUMN stripe_customer_id VARCHAR"))
            conn.commit()
    _sub_cols = {c["name"] for c in _inspector.get_columns("subscriptions")}
    for _col in ("pending_plan", "pending_interval", "schedule_id"):
        if _col not in _sub_cols:
            with engine.connect() as conn:
                conn.execute(text(f"ALTER TABLE subscriptions ADD COLUMN {_col} VARCHAR"))
                conn.commit()
    if "actor_user_id" not in {c["name"] for c in _inspector.get_columns("credit_transactions")}:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE credit_transactions ADD COLUMN actor_user_id INTEGER"))
            conn.commit()

app = FastAPI()

allowed_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)


def _stored_name(file):
    """Name an upload is saved under. A random prefix keeps two users (or
    two uploads) with the same original filename from overwriting each
    other's file and heatmap; models.Upload.filename strips it again."""
    base = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename((file.filename or "upload").replace("\\", "/")))[-80:] or "upload"
    return f"u{secrets.token_hex(6)}_{base}"
# NOTE: uploads are deliberately NOT mounted as a public static folder. Heatmaps
# and thumbnails are paid evidence and are served only through signed,
# expiring links (GET /files/{name}, see gating.py).

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

def load_model(path, num_classes):
    """Returns None (with a warning) instead of crashing when the checkpoint
    file isn't present — trained weights are large binaries kept out of git,
    so CI environments won't have them. Endpoints check for None and return
    a 503 rather than attempting inference without a real model."""
    if not os.path.exists(path):
        print(f"WARNING: checkpoint not found at {path} — this model will be unavailable.")
        return None
    model = tv_models.resnet18(weights=None)
    model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, num_classes))
    model.load_state_dict(torch.load(path, map_location=device))
    model.to(device)
    model.eval()
    return model

def load_feature_extractor(path):
    """Same backbone as load_model, but with the classifier head stripped —
    used to feed frame sequences into the temporal GRU instead of averaging
    independent per-frame classifier outputs."""
    if not os.path.exists(path):
        return None
    model = tv_models.resnet18(weights=None)
    model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, 3))
    model.load_state_dict(torch.load(path, map_location=device))
    model.fc = nn.Identity()
    model.to(device)
    model.eval()
    return model

class TemporalClassifier(nn.Module):
    """GRU over a video's per-frame CNN features. Phase 2 result: 93.50%
    video-level accuracy vs. 92.00% for the naive median-of-per-frame-probs
    baseline on the same 200 held-out FaceForensics videos (both using the
    same frozen manipulation_model backbone) — measurably better at using
    the whole frame sequence instead of treating frames independently."""

    def __init__(self, input_size=512, hidden_size=128, num_classes=3):
        super().__init__()
        self.gru = nn.GRU(input_size, hidden_size, num_layers=1, batch_first=True)
        self.dropout = nn.Dropout(0.3)
        self.fc = nn.Linear(hidden_size, num_classes)

    def forward(self, x):
        _, h_n = self.gru(x)
        h = self.dropout(h_n.squeeze(0))
        return self.fc(h)

def _model_version(path):
    """Derived from the checkpoint file's own last-modified date rather
    than a manually maintained version string — automatically reflects
    the real retrain date with no risk of someone forgetting to bump a
    constant when a model is retrained. Returns None if the checkpoint
    isn't present (matches load_model's own defensive None pattern)."""
    if not os.path.exists(path):
        return None
    return datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d")

IMAGE_MODEL_PATH = "../checkpoints/best_model.pth"
MANIPULATION_MODEL_PATH = "../checkpoints_video_v2/best_model.pth"
SYNTHETIC_MODEL_PATH = "../checkpoints_video_synthetic/best_model.pth"

image_model = load_model(IMAGE_MODEL_PATH, 2)
manipulation_model = load_model(MANIPULATION_MODEL_PATH, 3)
synthetic_model = load_model(SYNTHETIC_MODEL_PATH, 2)

IMAGE_MODEL_VERSION = _model_version(IMAGE_MODEL_PATH)
MANIPULATION_MODEL_VERSION = _model_version(MANIPULATION_MODEL_PATH)
SYNTHETIC_MODEL_VERSION = _model_version(SYNTHETIC_MODEL_PATH)

manipulation_feature_extractor = load_feature_extractor(MANIPULATION_MODEL_PATH)

_temporal_gru_path = "../checkpoints_video_v2_temporal/best_model.pth"
if os.path.exists(_temporal_gru_path):
    temporal_gru = TemporalClassifier(num_classes=3)
    temporal_gru.load_state_dict(torch.load(_temporal_gru_path, map_location=device))
    temporal_gru.to(device)
    temporal_gru.eval()
else:
    print(f"WARNING: checkpoint not found at {_temporal_gru_path} — deepfake/faceswap detection will be unavailable.")
    temporal_gru = None

# Optional per-person face model: same 3-class ResNet18, but trained on
# YuNet face crops instead of whole frames. When present, the deepfake check
# scores every person in the video separately (see analyze_people) instead
# of the whole frame, so one swapped face among several real people isn't
# diluted away. Absent by default -- the whole-frame temporal GRU above
# stays the deepfake path until this checkpoint is deliberately installed.
FACE_MODEL_PATH = "../checkpoints_video_faces/best_model.pth"
face_model = load_model(FACE_MODEL_PATH, 3)
FACE_MODEL_VERSION = _model_version(FACE_MODEL_PATH)

# --- Audio / voice-spoof detection ---
# Trained on ASVspoof2019 LA (TTS + voice-conversion spoofs); class index
# 0=spoof, 1=bonafide, matching train_audio_model.py exactly.
class AudioSpoofCNN(nn.Module):
    def __init__(self, num_classes=2):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(1, 16, 3, padding=1), nn.BatchNorm2d(16), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(16, 32, 3, padding=1), nn.BatchNorm2d(32), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(32, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(64, 128, 3, padding=1), nn.BatchNorm2d(128), nn.ReLU(),
            nn.AdaptiveAvgPool2d((1, 1)),
        )
        self.classifier = nn.Sequential(
            nn.Flatten(),
            nn.Linear(128, 64), nn.ReLU(), nn.Dropout(0.5),
            nn.Linear(64, num_classes),
        )

    def forward(self, x):
        return self.classifier(self.features(x))

def load_audio_model(path):
    if not os.path.exists(path):
        print(f"WARNING: checkpoint not found at {path} — audio/voice-spoof detection will be unavailable.")
        return None
    model = AudioSpoofCNN(num_classes=2)
    model.load_state_dict(torch.load(path, map_location=device))
    model.to(device)
    model.eval()
    return model

AUDIO_MODEL_PATH = "../checkpoints_audio/best_model.pth"
AUDIO_NORM_PATH = "../checkpoints_audio/normalization.json"
audio_model = load_audio_model(AUDIO_MODEL_PATH)
AUDIO_MODEL_VERSION = _model_version(AUDIO_MODEL_PATH)

# Train-set mean/std for z-score normalization — not recomputable from a
# single clip, must match what the model was trained on exactly. See
# compute_audio_normalization.py at the repo root.
if os.path.exists(AUDIO_NORM_PATH):
    with open(AUDIO_NORM_PATH) as f:
        _audio_norm = json.load(f)
    AUDIO_NORM_MEAN, AUDIO_NORM_STD = _audio_norm["mean"], _audio_norm["std"]
else:
    print(f"WARNING: normalization stats not found at {AUDIO_NORM_PATH} — audio/voice-spoof detection will be unavailable.")
    AUDIO_NORM_MEAN, AUDIO_NORM_STD = None, None

AUDIO_SAMPLE_RATE = 16000
AUDIO_FIXED_LEN = int(AUDIO_SAMPLE_RATE * 4.0)  # 4.0s, matching training
audio_mel_transform = torchaudio.transforms.MelSpectrogram(
    sample_rate=AUDIO_SAMPLE_RATE, n_fft=512, win_length=400, hop_length=160, n_mels=80
)

def extract_audio_features(path):
    """Mirrors extract_audio_features.py's per-sample preprocessing exactly:
    load -> resample -> fixed-length pad/center-crop -> log-mel -> z-score
    normalize with the training set's mean/std. Raises on an unreadable
    file so callers can turn that into a 400."""
    audio, sr = sf.read(path, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)  # downmix stereo — training data was mono
    waveform = torch.from_numpy(audio).unsqueeze(0)
    if sr != AUDIO_SAMPLE_RATE:
        waveform = torchaudio.functional.resample(waveform, sr, AUDIO_SAMPLE_RATE)

    n = waveform.shape[1]
    if n < AUDIO_FIXED_LEN:
        waveform = torch.nn.functional.pad(waveform, (0, AUDIO_FIXED_LEN - n))
    elif n > AUDIO_FIXED_LEN:
        start = (n - AUDIO_FIXED_LEN) // 2
        waveform = waveform[:, start:start + AUDIO_FIXED_LEN]

    mel = audio_mel_transform(waveform)
    log_mel = torch.log(mel + 1e-9)
    x = (log_mel - AUDIO_NORM_MEAN) / AUDIO_NORM_STD
    return x.unsqueeze(0)  # [1, 1, 80, 401]

def ensure_soundfile_readable(path):
    """soundfile/libsndfile can't decode every format this endpoint
    advertises -- M4A/AAC in particular isn't in sf.available_formats() at
    all, so a genuinely valid M4A upload fails with a misleading "not a
    valid audio file" error. If the file isn't directly readable, transcode
    it to WAV via moviepy's bundled ffmpeg (no system ffmpeg binary needed,
    confirmed absent from PATH on this machine) and return the new path;
    the original path is deleted and replaced. Returns the original path
    unchanged if it was already readable. Raises if the file isn't readable
    even after transcoding, so callers can turn that into a 400 exactly as
    before."""
    try:
        sf.info(path)
        return path
    except Exception:
        pass
    wav_path = path + ".converted.wav"
    clip = AudioFileClip(path)
    try:
        clip.write_audiofile(wav_path, fps=AUDIO_SAMPLE_RATE, logger=None)
    finally:
        clip.close()
    os.remove(path)
    return wav_path

# Audio equivalent of assess_image_quality's "too blank" check — a clip
# with no real signal has nothing for the model to classify. Calibrated
# against 100 real ASVspoof2019 LA training clips (bonafide + spoof,
# seeded sample): measured RMS min 0.0543, p1 0.0572, p5 0.0733, median
# 0.1236. 0.01 sits with a >5x safety margin below the real minimum
# measured, same "wide margin below every real sample checked" approach
# as BLUR_VARIANCE_THRESHOLD/FLAT_STD_THRESHOLD above. Computed on the
# raw uploaded file before any zero-padding (that only happens later,
# in-memory, inside extract_audio_features) — a short-but-real clip's
# own content never gets diluted by padding, so duration alone never
# trips this.
AUDIO_RMS_SILENCE_THRESHOLD = 0.01

def assess_audio_quality(path):
    """Returns a short, honest reason this audio can't be analyzed
    reliably (effectively silent/too quiet), or None if it's fine."""
    audio, sr = sf.read(path, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    rms = float(np.sqrt(np.mean(audio ** 2))) if audio.size else 0.0
    if rms < AUDIO_RMS_SILENCE_THRESHOLD:
        return "too quiet to analyze reliably"
    return None

# Calibrated via calibrate_audio_threshold.py against real eval-set
# (unseen-attack) scores — see checkpoints_audio/calibration_results.json.
# At the old single 0.5 cutoff, eval precision was badly skewed (spoof:
# precision 100%/recall 67%; bonafide: precision 26%/recall 100%) despite
# strong ROC-AUC (0.9775). Measuring the real score distribution found this
# ISN'T a tunable-threshold problem: SPOOF can be made near-perfect
# precision (bonafide clips essentially never score this low), but REAL
# precision has a hard ceiling of ~78.5% even at the single most extreme
# possible cutoff (and only at 50% recall there) — a real share of unseen
# spoofing attacks score indistinguishable from genuine speech. So REAL is
# deliberately never asserted automatically; only SPOOF gets a confidence
# band. 0.9986 is the largest threshold still hitting >=99.9% measured
# precision: 99.90% precision / 88.54% recall on the eval set (up from
# 100%/66.6% at the old naive 0.5 cutoff — a real improvement on recall at
# an even higher precision), with 20.52% of eval landing UNCERTAIN.
AUDIO_CONFIDENT_SPOOF_THRESHOLD = 0.9986

def predict_audio(model, path):
    """Two-outcome decision from the model (confident SPOOF or UNCERTAIN —
    see AUDIO_CONFIDENT_SPOOF_THRESHOLD above for why REAL never comes from
    here) plus the quality gate's own UNCERTAIN path. Either way, UNCERTAIN
    redacts confidence/class_scores, same as the quality-gate path, so a
    'too close to call' result never leaks a real/fake lean."""
    quality_issue = assess_audio_quality(path)
    if quality_issue:
        # Skip the mel-spectrogram + model forward pass entirely — no
        # real/fake-leaning number or breakdown alongside a clip the model
        # never got a usable look at.
        return "UNCERTAIN", None, None, quality_issue
    x = extract_audio_features(path).to(device)
    with torch.no_grad():
        probs = torch.softmax(model(x), dim=1)[0]
    spoof_score, bonafide_score = probs[0].item(), probs[1].item()
    if bonafide_score > AUDIO_CONFIDENT_SPOOF_THRESHOLD:
        return "UNCERTAIN", None, None, "too close a call to resolve reliably"
    confidence = spoof_score * 100
    class_scores = {"bonafide": round(bonafide_score * 100, 2), "spoof": round(spoof_score * 100, 2)}
    return "SPOOF", confidence, class_scores, None

def build_audio_explanation(verdict, quality_issue=None):
    if verdict == "UNCERTAIN":
        reason = quality_issue or "not usable for a reliable analysis"
        return (f"This result is inconclusive because it's {reason}. "
                f"Try a clearer recording for a reliable verdict.")
    if verdict == "SPOOF":
        return ("The model's decision was based on this clip's mel-spectrogram "
                "(its time-frequency energy pattern) and found characteristics "
                "typically associated with synthetic text-to-speech or "
                "voice-conversion audio, rather than natural human speech.")
    return ("The model's decision was based on this clip's mel-spectrogram "
            "(its time-frequency energy pattern) and found it consistent with "
            "natural human speech, with no strong synthetic-voice characteristics.")

# Face presence gate for the deepfake/face-swap check specifically — that
# model was trained exclusively on FaceForensics (human face-swap videos),
# so running it on content with no face at all (an animal, a landscape) has
# no real signal behind it. YuNet (bundled here as a small ONNX file, not a
# checkpoint) rather than cv2.CascadeClassifier: this environment's
# opencv-python 5.0 build doesn't expose CascadeClassifier or ship any Haar
# cascade data at all, confirmed by testing, not assumed.
_face_detector_path = os.path.join(os.path.dirname(__file__), "data", "face_detection_yunet_2023mar.onnx")
try:
    face_detector = cv2.FaceDetectorYN_create(_face_detector_path, "", (320, 320))
except cv2.error:
    print(f"WARNING: face detector model not found at {_face_detector_path} — face-presence gating will be unavailable.")
    face_detector = None

# Identity check for per-person tracking (analyze_people/track_faces below):
# position proximity alone isn't enough to say two detections are the same
# person -- confirmed on a real cut-heavy promo video, where the pure
# position-based tracker silently stitched four different people together
# into one fake "Person 1" because each one's face happened to land near the
# same screen position across a scene cut. A pretrained face-verification
# embedding (VGGFace2, via facenet-pytorch -- already used once in this repo
# for crop_faces_manipulation.py's MTCNN cropping, not previously wired into
# the live backend) is required to actually catch that: measured cosine
# similarity on that same real video (9 face crops, 4 distinct people,
# correct identity confirmed by eye) came out 0.62-0.96 for genuinely same-
# person pairs and 0.03-0.63 for different-person pairs -- not a perfect
# separation (a narrow overlap band around 0.62-0.63) but a real, usable
# signal, unlike a plain color-histogram comparison tried first on the same
# data, which did not separate identity at all (different people scored
# 0.82-0.89, same person across one continuous shot scored 0.46-0.70 --
# dominated by lighting, not identity, so it was discarded).
FACE_IDENTITY_MIN_SIM = 0.6
try:
    face_embedder = InceptionResnetV1(pretrained="vggface2").eval().to(device)
except Exception as e:
    print(f"WARNING: face identity embedder unavailable ({e}) — per-person tracking will fall back to position-only matching.")
    face_embedder = None

_face_embed_transform = transforms.Compose([
    transforms.Resize((160, 160)),
    transforms.ToTensor(),
])

def _embed_face(pil_crop):
    """L2-normalized 512-dim identity embedding for one face crop, or None
    if the embedder isn't loaded."""
    if face_embedder is None:
        return None
    x = _face_embed_transform(pil_crop.convert("RGB")).unsqueeze(0).to(device)
    x = (x - 0.5) / 0.5  # facenet-pytorch's expected [-1, 1] input range
    with torch.no_grad():
        e = face_embedder(x)[0]
    return e / e.norm()

transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])

def center_square(pil_image):
    """Center square crop on the short side. The AI-generated-video model
    (train_synthetic_video_v2.py) was trained on square crops so that 16:9
    real footage and square generator output aren't told apart by
    aspect-ratio distortion; its inputs must be cropped the same way here."""
    w, h = pil_image.size
    side = min(w, h)
    x, y = (w - side) // 2, (h - side) // 2
    return pil_image.crop((x, y, x + side, y + side))

MANIPULATION_CLASSES = ["deepfake", "faceswap", "real"]

# UNCERTAIN is reserved for content the model genuinely couldn't get a
# usable look at — too blurry, too small, or effectively blank — not for
# low model confidence. The model always gives its real best call
# (REAL/FAKE/DEEPFAKE/FACESWAP/AI-GENERATED) otherwise, even when its own
# confidence is close to a coin flip, so a shaky guess isn't hidden behind
# a hedge; it's shown plainly, backed by the confidence % already on screen.
#
# Thresholds calibrated against real data in this repo, not guessed. Blur
# was re-measured on 2026-10-23 with calibrate_blur_threshold.py
# (blur_calibration.json): the old value of 80 flagged 69% of real DF26 web
# clips and 61% of DF26 fakes as "too blurry" (their median per-clip
# Laplacian variance is only ~47-53; FF++ ~221). After a Gaussian blur of
# radius 3px, 95% of clips in every dataset score <= 5.3 and 100% are
# flagged at 10, while at 10 only 4-7% of the unblurred clips are. The same
# threshold gates image uploads; a radius-3 blurred image scores ~3. A
# solid/blank frame has ~0 pixel standard deviation, while every real
# sample checked here sits at 30+.
BLUR_VARIANCE_THRESHOLD = 10.0
MIN_DIMENSION_PX = 64
FLAT_STD_THRESHOLD = 8.0
# The deepfake/face-swap model was trained only on human face-swap videos —
# a face needs to actually be visible in most sampled frames for its
# verdict to mean anything. A third of sampled frames is enough to tolerate
# a face briefly turning away or leaving frame without flagging a genuinely
# on-topic video as UNCERTAIN.
FACE_PRESENCE_MIN_RATIO = 1.0 / 3.0

def _quality_metrics(pil_image):
    gray = cv2.cvtColor(np.array(pil_image.convert("RGB")), cv2.COLOR_RGB2GRAY)
    return {
        "blur_variance": float(cv2.Laplacian(gray, cv2.CV_64F).var()),
        "std_brightness": float(gray.std()),
    }

def _face_count(pil_image):
    """How many faces YuNet finds in this frame (0 if none). Only called
    when face_detector is confirmed non-None by the caller."""
    img = cv2.cvtColor(np.array(pil_image.convert("RGB")), cv2.COLOR_RGB2BGR)
    height, width = img.shape[:2]
    face_detector.setInputSize((width, height))
    _, faces = face_detector.detect(img)
    return len(faces) if faces is not None else 0

def _has_face(pil_image):
    return _face_count(pil_image) > 0

def assess_image_quality(pil_image):
    """Returns a short, honest reason the image can't be analyzed reliably
    (too small, too blurry, or effectively blank/not visible), or None if
    it's fine. This — not model confidence — is what produces an
    UNCERTAIN verdict now. Standalone and unit-testable without real
    model inference, same reasoning as the old apply_uncertainty."""
    width, height = pil_image.size
    if width < MIN_DIMENSION_PX or height < MIN_DIMENSION_PX:
        return "too small to analyze reliably"
    metrics = _quality_metrics(pil_image)
    if metrics["std_brightness"] < FLAT_STD_THRESHOLD:
        return "too blank to make anything out"
    if metrics["blur_variance"] < BLUR_VARIANCE_THRESHOLD:
        return "too blurry to analyze reliably"
    return None

def assess_video_quality(frames, require_face=False):
    """Same idea as assess_image_quality, applied across the sampled video
    frames: only flags the video when MOST sampled frames are unusable, so
    a single bad frame among several good ones doesn't flip the whole
    verdict to UNCERTAIN.

    require_face=True additionally flags a video where a face isn't
    actually visible in most sampled frames — for the deepfake/face-swap
    check only, whose model has no real signal on non-face content. Skipped
    entirely (not just returns None) if the face detector model wasn't
    available at startup, same as every other model-availability check in
    this file — never silently claims a face was found when it couldn't
    check."""
    if not frames:
        return "no readable frames"
    reasons = [assess_image_quality(f) for f, _ in frames]
    bad = [r for r in reasons if r]
    if len(bad) / len(frames) > 0.5:
        return max(set(bad), key=bad.count)  # most common reason, for an honest, specific message
    if require_face and face_detector is not None:
        face_ratio = sum(1 for f, _ in frames if _has_face(f)) / len(frames)
        if face_ratio < FACE_PRESENCE_MIN_RATIO:
            return "no face visible — this check needs a face to analyze"
    return None

# Standard IJG luminance quantization table at quality=50 (from libjpeg's
# jcparam.c) — used only as a reference point to back out an approximate
# encoder "quality" from whatever quant table a JPEG actually used. Same
# sum-based scale-factor inversion ImageMagick's `identify -format "%Q"`
# uses; necessarily approximate (encoders round/clamp table entries), but
# accurate enough to flag "this went through a heavy recompression pass."
_STD_LUMINANCE_QT_50 = [
    16, 11, 10, 16, 24, 40, 51, 61,
    12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56,
    14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77,
    24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101,
    72, 92, 95, 98, 112, 100, 103, 99,
]
_STD_LUMINANCE_QT_50_SUM = sum(_STD_LUMINANCE_QT_50)

# Measured via evaluate_compression_robustness.py against a stratified
# subsample of the real held-out val splits (see MODEL_CARD.md for the full
# sweep) — and the result was more reassuring than assumed going in: accuracy
# and ROC-AUC stay flat all the way down to JPEG quality 30 for every
# production model. A real, measured drop only shows up at quality 10 (most
# pronounced on the deepfake/face-swap model: 90.33% -> 83.78% accuracy,
# ROC-AUC 0.972 -> 0.960). The threshold sits just above that breakpoint,
# not at a guessed "WhatsApp-grade" midpoint.
COMPRESSION_QUALITY_THRESHOLD = 20

# No per-frame quantization data is available for video without parsing the
# codec bitstream directly, so this works at the container level instead:
# bits-per-pixel-per-frame (file size vs. resolution x frame count x fps) is
# a standard rule-of-thumb in video encoding — roughly 0.1-0.2 is considered
# "visually lossless" H.264, below ~0.04 is squarely social-media-grade
# compression. This threshold is a documented heuristic, not measured the
# same way COMPRESSION_QUALITY_THRESHOLD was: evaluate_compression_robustness.py
# proxies video-frame compression via per-frame JPEG re-encoding (the video
# models classify per-frame features), which doesn't map to a bitrate figure.
VIDEO_COMPRESSION_BPP_THRESHOLD = 0.04

def estimate_jpeg_quality(pil_image):
    """Approximate the JPEG encoder quality (1-100) that produced this
    image. Only meaningful for images that actually went through JPEG
    encoding — returns None for PNG/WEBP (lossless, no quant table) or if
    PIL didn't expose one (must be read before any .convert(), which drops
    the JPEG-specific attribute)."""
    qt = getattr(pil_image, "quantization", None)
    if not qt or 0 not in qt:
        return None
    table_sum = sum(qt[0])
    if table_sum <= 0:
        return None
    scale_factor = table_sum / _STD_LUMINANCE_QT_50_SUM * 100
    quality = 5000 / scale_factor if scale_factor >= 100 else (200 - scale_factor) / 2
    return max(1, min(100, round(quality)))

def assess_image_compression(pil_image):
    """Informational only — unlike assess_image_quality, never changes the
    verdict. Flags heavily-recompressed uploads (WhatsApp, Instagram,
    screenshots of screenshots, ...) so a user knows *why* a result might be
    less reliable, backed by a measured accuracy drop at this quality level
    rather than a guess."""
    quality = estimate_jpeg_quality(pil_image)
    if quality is None:
        return None
    return {
        "estimated_jpeg_quality": quality,
        "heavily_compressed": quality < COMPRESSION_QUALITY_THRESHOLD,
    }

def assess_video_compression(path, video_metadata):
    """Same idea as assess_image_compression, for video — see
    VIDEO_COMPRESSION_BPP_THRESHOLD for why this is a heuristic rather than
    a measured threshold."""
    if not video_metadata or "resolution" not in video_metadata or "fps" not in video_metadata:
        return None
    try:
        width, height = (int(x) for x in video_metadata["resolution"].split("x"))
    except ValueError:
        return None
    fps = video_metadata["fps"]
    cap = cv2.VideoCapture(path)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    if width <= 0 or height <= 0 or total_frames <= 0 or fps <= 0:
        return None
    duration_seconds = total_frames / fps
    bitrate_bps = os.path.getsize(path) * 8 / duration_seconds
    bits_per_pixel = bitrate_bps / (width * height * fps)
    return {
        "bits_per_pixel": round(bits_per_pixel, 4),
        "heavily_compressed": bits_per_pixel < VIDEO_COMPRESSION_BPP_THRESHOLD,
    }

def compute_review_status(verdict):
    """Always auto-approved -- no media type prompts the uploader to
    self-report which it actually is. Originally UNCERTAIN verdicts (image/
    video/audio alike) used to wait on a "which is it, really?" confirmation;
    removed by explicit product decision since self-reporting a verdict the
    model couldn't determine isn't meaningful confirmation for any of the
    three checks, not just audio's especially-common case. The `verdict`
    parameter is kept (rather than removed) so existing call sites and the
    historical /confirm-verdict endpoint -- still live for any row already
    sitting in needs_confirmation from before this change -- don't need to
    change shape. Standalone for the same reason as apply_uncertainty:
    unit-testable without real model inference."""
    return "auto_approved"

def verdict_options_for(media_type, detection_type):
    """The set of verdicts a user can pick from to resolve an UNCERTAIN
    result — matches the classes that check's model actually predicts, so
    a confirmation can never introduce a category the model wasn't even
    considering."""
    if media_type == "image":
        return ["REAL", "FAKE"]
    if media_type == "audio":
        return ["REAL", "SPOOF"]
    if detection_type == "deepfake":
        return ["REAL", "DEEPFAKE", "FACESWAP"]
    return ["REAL", "AI-GENERATED"]

def compute_user_stats(user, uploads, fact_checks, geolocations=None):
    """Aggregates a user's own real upload history into dashboard stats —
    pure aggregation over columns already stored (no new inference, no new
    DB columns), so it's Tier A: everything here is computed in Python
    from a single query result rather than dialect-specific SQL, kept
    portable across SQLite/Postgres and standalone-testable without a real
    DB session, same reasoning as assess_image_quality/compute_review_status."""
    geolocations = geolocations or []
    images = [u for u in uploads if u.media_type == "image"]
    videos = [u for u in uploads if u.media_type == "video"]
    deepfake_videos = [u for u in videos if u.detection_type == "deepfake"]
    ai_gen_videos = [u for u in videos if u.detection_type == "ai_generated"]

    def verdict_counts(items):
        counts = {}
        for u in items:
            counts[u.verdict] = counts.get(u.verdict, 0) + 1
        return counts

    confidences = [u.confidence for u in uploads if u.confidence is not None]

    formats = {}
    for u in uploads:
        ext = os.path.splitext(u.file_path)[1].lstrip(".").lower()
        if ext:
            formats[ext] = formats.get(ext, 0) + 1

    hash_counts = {}
    for u in uploads:
        if u.file_hash:
            hash_counts[u.file_hash] = hash_counts.get(u.file_hash, 0) + 1
    duplicate_files = [{"file_hash": h, "count": c} for h, c in hash_counts.items() if c > 1]

    activity = {}
    for u in uploads:
        day = u.uploaded_at.strftime("%Y-%m-%d")
        activity[day] = activity.get(day, 0) + 1
    scans_over_time = [{"date": d, "count": c} for d, c in sorted(activity.items())]

    return {
        "email": user.email,
        "username": user.username,
        "member_since": user.created_at,
        "total_scans": len(uploads),
        "images_checked": len(images),
        "videos_checked": len(videos),
        "video_checks_by_type": {
            "deepfake": len(deepfake_videos),
            "ai_generated": len(ai_gen_videos),
        },
        "verdict_breakdown": {
            "image": verdict_counts(images),
            "deepfake_faceswap": verdict_counts(deepfake_videos),
            "ai_generated_video": verdict_counts(ai_gen_videos),
            "fact_check": verdict_counts(fact_checks),
        },
        "uploads_with_exif": sum(1 for u in uploads if u.file_metadata),
        "uploads_with_c2pa": sum(1 for u in uploads if u.provenance),
        "self_confirmed_count": sum(1 for u in uploads if u.review_status == "confirmed"),
        "average_confidence": round(sum(confidences) / len(confidences), 2) if confidences else None,
        "format_breakdown": formats,
        "most_common_format": max(formats, key=formats.get) if formats else None,
        "scans_over_time": scans_over_time,
        "duplicate_files": duplicate_files,
        "fact_checks_total": len(fact_checks),
        "geolocations_total": len(geolocations),
        "geolocation_mismatches": sum(1 for g in geolocations if g.mismatch),
    }

# --- Grad-CAM + explanation ---
def generate_heatmap(model, pil_image, predicted_class_index, save_path):
    img_resized = pil_image.resize((224, 224))
    img_np = np.array(img_resized).astype(np.float32) / 255.0
    tensor = transform(pil_image).unsqueeze(0).to(device)

    target_layer = model.layer4[-1]
    cam = GradCAM(model=model, target_layers=[target_layer])
    grayscale_cam = cam(input_tensor=tensor, targets=[ClassifierOutputTarget(predicted_class_index)])[0, :]

    visualization = show_cam_on_image(img_np, grayscale_cam, use_rgb=True)
    cv2.imwrite(save_path, cv2.cvtColor(visualization, cv2.COLOR_RGB2BGR))

    h, w = grayscale_cam.shape
    regions = {
        "upper-left": grayscale_cam[:h//2, :w//2].mean(),
        "upper-right": grayscale_cam[:h//2, w//2:].mean(),
        "lower-left": grayscale_cam[h//2:, :w//2].mean(),
        "lower-right": grayscale_cam[h//2:, w//2:].mean(),
        "center": grayscale_cam[h//4:3*h//4, w//4:3*w//4].mean(),
    }
    top_region = max(regions, key=regions.get)
    overall_intensity = float(grayscale_cam.mean())

    return {
        "heatmap_path": save_path,
        "focus_region": top_region,
        "focus_intensity": round(overall_intensity, 3),
    }

def build_explanation(verdict, heatmap_info, quality_issue=None):
    if verdict == "UNCERTAIN":
        reason = quality_issue or "not usable for a reliable analysis"
        return (f"This file was flagged UNCERTAIN because it's {reason} — not because the "
                f"model's prediction was close. Try a clearer, higher-resolution upload for "
                f"a reliable verdict.")

    # heatmap_info is only ever None in the UNCERTAIN branch above (quality-
    # gated calls skip Grad-CAM entirely), so it's always real here.
    region = heatmap_info["focus_region"]
    intensity = heatmap_info["focus_intensity"]

    region_map = {
        "center": "the central region of the frame, often where a face sits",
        "upper-left": "the upper-left area of the frame",
        "upper-right": "the upper-right area of the frame",
        "lower-left": "the lower-left area of the frame",
        "lower-right": "the lower-right area of the frame",
    }

    if verdict in ("FAKE", "DEEPFAKE", "FACESWAP", "AI-GENERATED"):
        strength = "strong" if intensity > 0.4 else "moderate" if intensity > 0.2 else "subtle"
        return (f"The model's decision was most influenced by {region_map[region]}, "
                f"showing a {strength} concentration of visual patterns typically associated "
                f"with AI-generated or manipulated content, such as texture inconsistencies, "
                f"unnatural edges, or blending artifacts.")
    else:
        return (f"The model found no strong concentration of manipulation-associated patterns. "
                f"Attention was relatively evenly distributed, consistent with authentic content.")

def predict_image(model, pil_image):
    tensor = transform(pil_image).unsqueeze(0).to(device)
    with torch.no_grad():
        probs = torch.softmax(model(tensor), dim=1)[0]
    fake_score = probs[0].item()
    raw_verdict = "FAKE" if fake_score > 0.5 else "REAL"
    quality_issue = assess_image_quality(pil_image)
    verdict = "UNCERTAIN" if quality_issue else raw_verdict
    if quality_issue:
        # The input couldn't be meaningfully analyzed — don't ship a
        # real/fake-leaning number or breakdown alongside that admission.
        return verdict, None, None, raw_verdict, quality_issue
    confidence = (fake_score if raw_verdict == "FAKE" else (1 - fake_score)) * 100
    class_scores = {"fake": round(fake_score * 100, 2), "real": round((1 - fake_score) * 100, 2)}
    return verdict, confidence, class_scores, raw_verdict, quality_issue

def extract_frames_from_video(path, max_frames=10):
    """Sample up to max_frames evenly across the WHOLE video, not just its
    first few seconds — a fixed every_n_frames stride only ever covered the
    start of longer videos. Returns (PIL image, timestamp_seconds) pairs —
    the timestamp is what lets the per-frame scores become a real timeline
    instead of just an unordered bag of frames."""
    cap = cv2.VideoCapture(path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0  # sane fallback if a codec doesn't report one
    if total <= 0:
        # Frame count unavailable (some codecs/containers) — fall back to a
        # fixed stride over whatever frames we can read.
        frames = []
        count = 0
        while len(frames) < max_frames:
            ret, frame = cap.read()
            if not ret:
                break
            if count % 15 == 0:
                frames.append((Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), count / fps))
            count += 1
        cap.release()
        return frames

    target_indices = set(np.linspace(0, total - 1, num=min(max_frames, total), dtype=int).tolist())
    frames = []
    idx = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        if idx in target_indices:
            frames.append((Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), idx / fps))
        idx += 1
    cap.release()
    return frames

def is_valid_video_file(path):
    """Server-side check that this is actually a readable video with at
    least one decodable frame — never trust the client's declared type."""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        cap.release()
        return False
    ret, _ = cap.read()
    cap.release()
    return ret

def extract_video_metadata(path):
    """Basic technical video metadata — codec, frame rate, resolution.
    No new dependency: cv2.VideoCapture (already used for frame extraction
    and validation) exposes all of this directly."""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        cap.release()
        return None

    fourcc_int = int(cap.get(cv2.CAP_PROP_FOURCC))
    codec = "".join(chr((fourcc_int >> 8 * i) & 0xFF) for i in range(4)).strip().strip("\x00")
    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()

    metadata = {}
    if codec:
        metadata["codec"] = codec
    if fps:
        metadata["fps"] = round(fps, 2)
    if width and height:
        metadata["resolution"] = f"{width}x{height}"
    return metadata or None

# The MP4/QuickTime container format stores creation time as seconds since
# 1904-01-01 (the Mac HFS epoch). A file that never had this field set
# reports a raw value of 0, which decodes to exactly this timestamp — not
# a real creation date. hachoir doesn't distinguish "unset" from "genuinely
# midnight on 1904-01-01", so this sentinel is filtered out explicitly
# rather than ever being shown to a user as if it were real.
_MP4_EPOCH_SENTINEL = datetime(1904, 1, 1, 0, 0, 0)

def extract_video_creation_metadata(path):
    """Container-level creation metadata (e.g. an MP4 `creation_time` atom)
    — distinct from codec/FPS/resolution (which cv2 reads directly): this
    lives in MP4/MOV metadata boxes. Uses hachoir (pure Python, no native
    library dependency, unlike pymediainfo which needs the MediaInfo
    shared library installed separately). Most re-encoded or dataset video
    files never had this field set at all — that absence is real and is
    surfaced as None, not papered over with the container's zero-value
    sentinel date."""
    try:
        parser = createParser(path)
        if not parser:
            return None
        with parser:
            metadata = extractMetadata(parser)
    except Exception:
        return None
    if not metadata:
        return None

    result = {}
    for item in metadata:
        if item.key == "creation_date" and item.values:
            value = item.values[0].value
            if isinstance(value, datetime) and value != _MP4_EPOCH_SENTINEL:
                result["creation_date"] = value.strftime("%Y-%m-%d %H:%M:%S")
        elif item.key == "producer" and item.values and item.values[0].value:
            result["software"] = str(item.values[0].value)
    return result or None

def extract_c2pa_provenance(path):
    """C2PA Content Credentials — a cryptographically signed provenance
    manifest some tools (Adobe Firefly, some AI generators, some cameras)
    embed directly in a file, declaring who/what created or edited it.
    Fundamentally different from EXIF/container metadata: it's a *signed
    claim*, so both its presence and whether the signature actually
    validates against a trusted authority matter — both are reported,
    never just one. Uses the official c2pa-python bindings.

    Most files today have no C2PA data at all (adoption is still low) —
    that absence is real and reported as None, not an error. And a
    present-but-untrusted manifest (e.g. a self-signed test signature) is
    reported honestly as such, never upgraded to look verified."""
    try:
        reader = c2pa.Reader.try_create(path)
    except Exception:
        return None
    if reader is None:
        return None

    try:
        active = reader.get_active_manifest()
        validation_state = reader.get_validation_state()
    except Exception:
        return None
    if not active:
        return None

    generators = active.get("claim_generator_info") or []
    claim_generator = generators[0].get("name") if generators else None
    signature_info = active.get("signature_info") or {}

    digital_source_type = None
    for assertion in active.get("assertions", []):
        for action in (assertion.get("data") or {}).get("actions", []):
            if action.get("digitalSourceType"):
                digital_source_type = action["digitalSourceType"]
                break

    return {
        "present": True,
        "validated": validation_state == "Trusted",
        "validation_state": validation_state,
        "claim_generator": claim_generator,
        "signer": signature_info.get("common_name"),
        "digital_source_type": digital_source_type,
    }

def sha256_of_file(path):
    """Evidence-integrity hash of exactly what's stored on disk — lets a
    report recipient confirm which exact file a given verdict belongs to."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def _dms_to_decimal_degrees(dms):
    degrees, minutes, seconds = dms[0], dms[1], dms[2]
    return float(degrees) + float(minutes) / 60.0 + float(seconds) / 3600.0

def extract_image_metadata(path):
    """Best-effort EXIF metadata: camera make/model, capture timestamp, GPS
    coordinates. Most AI-generated images and photos shared through apps
    that strip EXIF (WhatsApp, Instagram, etc.) will have none of this —
    that absence is itself a real signal, so it's surfaced as-is (an empty
    result) rather than hidden or faked."""
    try:
        img = Image.open(path)
        exif = img.getexif()
    except Exception:
        return None
    if not exif:
        return None

    ifd0 = {TAGS.get(tag_id, tag_id): value for tag_id, value in exif.items()}
    try:
        exif_ifd = {TAGS.get(tag_id, tag_id): value for tag_id, value in exif.get_ifd(0x8769).items()}
    except Exception:
        exif_ifd = {}
    try:
        gps_ifd = {GPSTAGS.get(tag_id, tag_id): value for tag_id, value in exif.get_ifd(0x8825).items()}
    except Exception:
        gps_ifd = {}

    metadata = {
        "camera_make": ifd0.get("Make"),
        "camera_model": ifd0.get("Model"),
        "lens_model": exif_ifd.get("LensModel"),
        "software": ifd0.get("Software"),
        "datetime_original": exif_ifd.get("DateTimeOriginal") or ifd0.get("DateTime"),
        "orientation": ifd0.get("Orientation"),
        "image_width": exif_ifd.get("ExifImageWidth"),
        "image_height": exif_ifd.get("ExifImageHeight"),
    }

    lat, lon = gps_ifd.get("GPSLatitude"), gps_ifd.get("GPSLongitude")
    if lat and lon:
        latitude = _dms_to_decimal_degrees(lat)
        if gps_ifd.get("GPSLatitudeRef") == "S":
            latitude = -latitude
        longitude = _dms_to_decimal_degrees(lon)
        if gps_ifd.get("GPSLongitudeRef") == "W":
            longitude = -longitude
        metadata["gps_latitude"] = round(latitude, 6)
        metadata["gps_longitude"] = round(longitude, 6)

    # Only keep fields that were actually present, and make sure every
    # value is a plain JSON-safe type (some EXIF values come back as
    # PIL's IFDRational or similar, not raw int/float/str).
    clean = {}
    for key, value in metadata.items():
        if value in (None, ""):
            continue
        if isinstance(value, (int, float, str)):
            clean[key] = value
        else:
            clean[key] = str(value)
    return clean or None

# --- Per-person deepfake scoring (multi-person videos) ---
FACE_CROP_MARGIN = 0.3  # fraction of box width/height added per side; matches training crops
# Max distance (in face widths) a person's face center may move between two
# consecutive sampled frames and still count as the same person. Measured on
# held-out Celeb-DF++ clips: the same person moved at most ~1 face width
# between samples, while two people side by side are several widths apart.
# Position, not appearance, does the matching: the face model's features
# aren't identity embeddings (same-person cosine similarity went as low as
# 0.41 while two different people reached 0.83 on the same clips).
TRACK_MAX_MOVE = 1.5


def _detect_faces(pil_image):
    """Every face YuNet finds in this frame, as (x, y, w, h) boxes."""
    img = cv2.cvtColor(np.array(pil_image.convert("RGB")), cv2.COLOR_RGB2BGR)
    height, width = img.shape[:2]
    face_detector.setInputSize((width, height))
    _, faces = face_detector.detect(img)
    if faces is None:
        return []
    return [tuple(float(v) for v in f[:4]) for f in faces]


def _crop_face(pil_image, box, margin=FACE_CROP_MARGIN):
    x, y, w, h = box
    mx, my = w * margin, h * margin
    return pil_image.crop((max(0, x - mx), max(0, y - my),
                           min(pil_image.width, x + w + mx), min(pil_image.height, y + h + my)))


def track_faces(per_frame_boxes, per_frame_embeddings=None, max_move=TRACK_MAX_MOVE, min_sim=FACE_IDENTITY_MIN_SIM):
    """Groups faces across sampled frames into people. per_frame_boxes is one
    list of (x, y, w, h) boxes per frame. Returns a list of tracks, each a
    list of (frame_index, box_index). A face joins the nearest track whose
    last-seen center is within max_move face widths (one face per track per
    frame, closest pairs first) AND, when per_frame_embeddings is given,
    whose identity embedding cosine-similarity to that track's first
    detection is at least min_sim -- position proximity alone isn't enough:
    on a real cut-heavy video, two different people's faces landing near the
    same screen position across a scene cut were otherwise silently stitched
    into one track (see the comment above FACE_IDENTITY_MIN_SIM). Anything
    left unmatched starts a new track."""
    tracks = []  # each: {"last": box, "embed": first detection's embedding, "dets": [(fi, bi), ...]}
    for fi, boxes in enumerate(per_frame_boxes):
        embeds = per_frame_embeddings[fi] if per_frame_embeddings is not None else [None] * len(boxes)
        pairs = []
        for ti, tr in enumerate(tracks):
            lx, ly, lw, lh = tr["last"]
            for bi, (x, y, w, h) in enumerate(boxes):
                dist = np.hypot((x + w / 2) - (lx + lw / 2), (y + h / 2) - (ly + lh / 2)) / max(lw, w)
                if dist > max_move:
                    continue
                if tr["embed"] is not None and embeds[bi] is not None:
                    sim = float((tr["embed"] * embeds[bi]).sum())
                    if sim < min_sim:
                        continue
                pairs.append((dist, ti, bi))
        used_t, used_b = set(), set()
        for _, ti, bi in sorted(pairs):
            if ti in used_t or bi in used_b:
                continue
            tracks[ti]["last"] = boxes[bi]
            tracks[ti]["dets"].append((fi, bi))
            used_t.add(ti)
            used_b.add(bi)
        for bi, box in enumerate(boxes):
            if bi not in used_b:
                tracks.append({"last": box, "embed": embeds[bi], "dets": [(fi, bi)]})
    return [tr["dets"] for tr in tracks]


def summarize_person(frame_probs):
    """frame_probs: list of per-crop softmax vectors (MANIPULATION_CLASSES
    order) for one person. Averages them -- the same mean-softmax-over-frames
    aggregation the face model was evaluated with -- and returns
    (verdict, confidence_pct, class_scores, suspicion), where suspicion is
    1 - P(real), used to pick the most suspicious person."""
    avg = np.mean(np.asarray(frame_probs, dtype=float), axis=0)
    top = int(avg.argmax())
    verdict = "REAL" if MANIPULATION_CLASSES[top] == "real" else MANIPULATION_CLASSES[top].upper()
    class_scores = {c: round(float(avg[i]) * 100, 2) for i, c in enumerate(MANIPULATION_CLASSES)}
    suspicion = 1.0 - float(avg[MANIPULATION_CLASSES.index("real")])
    return verdict, float(avg[top]) * 100, class_scores, suspicion


def analyze_people(frames, filename):
    """Deepfake / face-swap detection, one person at a time. Finds every
    face in every sampled frame, groups faces into people by position,
    scores each person's face crops with face_model, and calls the video by
    its MOST suspicious person -- so a single swapped face among real people
    is caught rather than averaged away, and the result says which person.
    Returns None when no person is visible in enough frames to score (the
    caller then falls back to the whole-frame path)."""
    per_frame_boxes = [_detect_faces(f) for f, _ in frames]
    per_frame_embeddings = [
        [_embed_face(_crop_face(frames[fi][0], box)) for box in boxes]
        for fi, boxes in enumerate(per_frame_boxes)
    ]
    min_frames = max(1, int(np.ceil(len(frames) * FACE_PRESENCE_MIN_RATIO)))
    tracks = [t for t in track_faces(per_frame_boxes, per_frame_embeddings) if len(t) >= min_frames]
    if not tracks:
        return None
    # Left-to-right numbering by where each person first appears, so
    # "Person 1" means the same thing as reading the frame.
    tracks.sort(key=lambda t: per_frame_boxes[t[0][0]][t[0][1]][0])

    real_idx = MANIPULATION_CLASSES.index("real")
    people = []
    crop_probs = {}  # (frame_index, person_index) -> softmax vector
    crops = {}
    with torch.no_grad():
        for pi, track in enumerate(tracks):
            probs = []
            for fi, bi in track:
                crop = _crop_face(frames[fi][0], per_frame_boxes[fi][bi])
                p = torch.softmax(face_model(transform(crop).unsqueeze(0).to(device)), dim=1)[0].cpu().numpy()
                probs.append(p)
                crop_probs[(fi, pi)] = p
                crops[(fi, pi)] = crop
            verdict, confidence, class_scores, suspicion = summarize_person(probs)
            # Thumbnail: this person's most suspicious crop, so the face shown
            # is the one that drove their score.
            best_fi = max(track, key=lambda d: 1 - crop_probs[(d[0], pi)][real_idx])[0]
            thumb_path = os.path.join(UPLOAD_DIR, f"person_{filename}_{pi + 1}.jpg")
            crops[(best_fi, pi)].convert("RGB").save(thumb_path, quality=90)
            people.append({
                "person": pi + 1,
                "verdict": verdict,
                "confidence": round(confidence, 2),
                "class_scores": class_scores,
                "frames_seen": len(track),
                "frames_sampled": len(frames),
                "thumbnail_path": thumb_path,
                "_suspicion": suspicion,
            })

    worst = max(people, key=lambda p: p["_suspicion"])
    for p in people:
        del p["_suspicion"]
    raw_verdict = worst["verdict"]
    quality_issue = assess_video_quality(frames, require_face=True)
    final_verdict = "UNCERTAIN" if quality_issue else raw_verdict
    face_count = len(people)

    if quality_issue:
        return {
            "verdict": final_verdict, "confidence": None, "heatmap_path": None,
            "explanation": build_explanation(final_verdict, None, quality_issue),
            "class_scores": None, "timeline": None, "face_count": face_count, "people": None,
        }

    # Timeline + heatmaps follow the face crops: each frame's entry is its
    # most suspicious visible face, and its heatmap is Grad-CAM on that crop.
    # Frames where no tracked person is visible are left out of the timeline.
    class_index = MANIPULATION_CLASSES.index("real" if raw_verdict == "REAL" else raw_verdict.lower())
    worst_pi = worst["person"] - 1
    timeline = []
    heatmap_path, heatmap_info, worst_frame_score = None, None, -1.0
    for fi, (_img, t) in enumerate(frames):
        visible = [pi for pi in range(len(people)) if (fi, pi) in crop_probs]
        if not visible:
            continue
        pi = max(visible, key=lambda k: 1 - crop_probs[(fi, k)][real_idx])
        path = os.path.join(UPLOAD_DIR, f"heatmap_{filename}_frame{fi}.jpg")
        info = generate_heatmap(face_model, crops[(fi, pi)], class_index, path)
        timeline.append({"time": round(t, 1), "fake_pct": round(float(1 - crop_probs[(fi, pi)][real_idx]) * 100, 1),
                         "heatmap_path": path, "person": pi + 1})
        if pi == worst_pi and float(crop_probs[(fi, pi)][class_index]) > worst_frame_score:
            worst_frame_score = float(crop_probs[(fi, pi)][class_index])
            heatmap_path, heatmap_info = path, info

    explanation = build_explanation(final_verdict, heatmap_info, quality_issue)
    if len(people) > 1:
        flagged = [p["person"] for p in people if p["verdict"] != "REAL"]
        if flagged:
            who = ", ".join(f"Person {n}" for n in flagged)
            explanation += (f" {len(people)} people were analyzed separately; {who} "
                            f"{'was' if len(flagged) == 1 else 'were'} flagged, and the overall verdict "
                            f"follows the most suspicious person (Person {worst['person']}).")
        else:
            explanation += f" {len(people)} people were analyzed separately, and none was flagged."

    return {
        "verdict": final_verdict,
        "confidence": worst["confidence"],
        "heatmap_path": heatmap_path,
        "explanation": explanation,
        "class_scores": worst["class_scores"],
        "timeline": timeline,
        "face_count": face_count,
        "people": people,
    }


def analyze_deepfake(frames, filename):
    """Per-person scoring when the face model is installed (and at least one
    person is visible often enough to score); otherwise the whole-frame
    temporal GRU below."""
    if face_model is not None and face_detector is not None:
        result = analyze_people(frames, filename)
        if result is not None:
            return result
    if manipulation_model is None or manipulation_feature_extractor is None or temporal_gru is None:
        quality_issue = assess_video_quality(frames, require_face=True) or "no face visible often enough to analyze"
        return {
            "verdict": "UNCERTAIN", "confidence": None, "heatmap_path": None,
            "explanation": build_explanation("UNCERTAIN", None, quality_issue),
            "class_scores": None, "timeline": None, "face_count": 0, "people": None,
        }
    return analyze_deepfake_whole_frame(frames, filename)


def analyze_deepfake_whole_frame(frames, filename):
    """Deepfake / face-swap detection: verdict comes from the temporal GRU
    (Phase 2) over the manipulation CNN's per-frame features; the CNN's own
    per-frame scores are kept only to choose which frame gets the heatmap."""
    manip_scores = {c: [] for c in MANIPULATION_CLASSES}
    frame_features = []
    timeline = []
    with torch.no_grad():
        for f, t in frames:
            tensor = transform(f).unsqueeze(0).to(device)
            probs = torch.softmax(manipulation_model(tensor), dim=1)[0]
            for i, c in enumerate(MANIPULATION_CLASSES):
                manip_scores[c].append(probs[i].item())
            real_idx = MANIPULATION_CLASSES.index("real")
            timeline.append({"time": round(t, 1), "fake_pct": round((1 - probs[real_idx].item()) * 100, 1)})
            frame_features.append(manipulation_feature_extractor(tensor).squeeze(0))

    feat_seq = torch.stack(frame_features)  # [n_frames, 512]
    if feat_seq.size(0) < 10:
        pad = feat_seq[-1:].repeat(10 - feat_seq.size(0), 1)
        feat_seq = torch.cat([feat_seq, pad], dim=0)
    elif feat_seq.size(0) > 10:
        feat_seq = feat_seq[:10]
    with torch.no_grad():
        gru_probs = torch.softmax(temporal_gru(feat_seq.unsqueeze(0)), dim=1)[0]
    manip_avg = {c: gru_probs[i].item() for i, c in enumerate(MANIPULATION_CLASSES)}
    manip_verdict = max(manip_avg, key=manip_avg.get)
    manip_confidence = manip_avg[manip_verdict] * 100
    raw_verdict = "REAL" if manip_verdict == "real" else manip_verdict.upper()
    quality_issue = assess_video_quality(frames, require_face=True)
    final_verdict = "UNCERTAIN" if quality_issue else raw_verdict
    class_index = MANIPULATION_CLASSES.index(manip_verdict)

    worst_idx = manip_scores[manip_verdict].index(max(manip_scores[manip_verdict]))
    worst_frame = frames[worst_idx][0]
    # Same frame any heatmap would be generated from, so the face count
    # shown to the user always matches "the frame you're looking at" by
    # default — not a second, separately-chosen frame, and not an extra
    # detector pass on top of the one assess_video_quality already ran for
    # the presence gate above. Kept even when quality-gated: it's a factual
    # detection count that supports a "no face visible" reason, not a
    # real/fake-leaning number.
    face_count = _face_count(worst_frame) if face_detector is not None else None

    if quality_issue:
        # The input couldn't be meaningfully analyzed — don't spend up to
        # 10 Grad-CAM generations on frames nobody will see a breakdown
        # for, and don't ship a real/fake-leaning number or breakdown
        # alongside the "we couldn't tell" admission.
        explanation = build_explanation(final_verdict, None, quality_issue)
        return {
            "verdict": final_verdict,
            "confidence": None,
            "heatmap_path": None,
            "explanation": explanation,
            "class_scores": None,
            "timeline": None,
            "face_count": face_count,
        }

    # A heatmap for EVERY sampled frame, not just the worst one — lets a
    # user click any timestamp in the frame-level timeline and see what
    # the model focused on right there, not only at its single most-
    # suspicious moment. Real cost, not free: up to 10 Grad-CAM
    # generations per video instead of 1 (see analysis_meta.duration_seconds
    # for the measured impact). Each frame is only ever run through
    # generate_heatmap once — the worst frame's result is reused for the
    # main heatmap_path/explanation rather than recomputed.
    heatmap_info = None
    frame_heatmap_paths = []
    for i, (frame_img, _t) in enumerate(frames):
        frame_heatmap_path = os.path.join(UPLOAD_DIR, f"heatmap_{filename}_frame{i}.jpg")
        info = generate_heatmap(manipulation_model, frame_img, class_index, frame_heatmap_path)
        frame_heatmap_paths.append(frame_heatmap_path)
        if i == worst_idx:
            heatmap_info = info
    heatmap_path = frame_heatmap_paths[worst_idx]
    for entry, path in zip(timeline, frame_heatmap_paths):
        entry["heatmap_path"] = path

    explanation = build_explanation(final_verdict, heatmap_info, quality_issue)

    return {
        "verdict": final_verdict,
        "confidence": manip_confidence,
        "heatmap_path": heatmap_path,
        "explanation": explanation,
        "class_scores": {c: round(manip_avg[c] * 100, 2) for c in MANIPULATION_CLASSES},
        "timeline": timeline,
        "face_count": face_count,
    }

# Calibrated 2026-10-26 against a real per-clip score sweep (271 DF26 real
# clips + 20-per-generator samples across all 10 DF26 fake generators, see
# MODEL_CARD.md's "ROC-AUC vs. actual catch rate" section for the full
# numbers). The plain 0.5 default was needlessly conservative: dropping to
# 0.4 costs only 2 more misflagged real clips out of 271 (93.0% -> 92.25%
# real-pass) while recovering +5 to +10 points of fake-catch on every
# generator the model has real learned signal on (Veo 3.1, Grok Imagine,
# Hunyuan t2v, LTX t2v) -- and leaves the genuinely-at-chance generators
# (the open-weight i2v models) exactly as unreachable as before, since
# their fake scores are statistically indistinguishable from real ones
# regardless of where the cutoff sits.
SYNTHETIC_VIDEO_THRESHOLD = 0.4

def analyze_ai_generated_video(frames, filename):
    """AI-generated (synthetic) video detection — is this footage real,
    camera-captured video, or produced by a generative model?"""
    synth_scores = []
    timeline = []
    with torch.no_grad():
        for f, t in frames:
            tensor = transform(center_square(f)).unsqueeze(0).to(device)
            probs = torch.softmax(synthetic_model(tensor), dim=1)[0]
            synth_scores.append(probs[0].item())
            timeline.append({"time": round(t, 1), "fake_pct": round(probs[0].item() * 100, 1)})
    synth_avg = float(np.median(synth_scores))
    is_synthetic = synth_avg > SYNTHETIC_VIDEO_THRESHOLD
    raw_verdict = "AI-GENERATED" if is_synthetic else "REAL"
    final_confidence = (synth_avg if is_synthetic else (1 - synth_avg)) * 100
    quality_issue = assess_video_quality(frames)
    final_verdict = "UNCERTAIN" if quality_issue else raw_verdict
    class_index = 0  # "fake"/synthetic class index in this 2-class model

    worst_idx = synth_scores.index(max(synth_scores))

    if quality_issue:
        # See the matching branch in analyze_deepfake: skip the Grad-CAM
        # cost entirely and don't ship a real/fake-leaning number or
        # breakdown alongside the "we couldn't tell" admission.
        explanation = build_explanation(final_verdict, None, quality_issue)
        return {
            "verdict": final_verdict,
            "confidence": None,
            "heatmap_path": None,
            "explanation": explanation,
            "class_scores": None,
            "timeline": None,
        }

    # Per-frame heatmaps for the interactive timeline — see the matching
    # comment in analyze_deepfake for the real storage/compute cost this
    # carries and why the worst frame's result is reused, not recomputed.
    heatmap_info = None
    frame_heatmap_paths = []
    for i, (frame_img, _t) in enumerate(frames):
        frame_heatmap_path = os.path.join(UPLOAD_DIR, f"heatmap_{filename}_frame{i}.jpg")
        info = generate_heatmap(synthetic_model, center_square(frame_img), class_index, frame_heatmap_path)
        frame_heatmap_paths.append(frame_heatmap_path)
        if i == worst_idx:
            heatmap_info = info
    heatmap_path = frame_heatmap_paths[worst_idx]
    for entry, path in zip(timeline, frame_heatmap_paths):
        entry["heatmap_path"] = path

    explanation = build_explanation(final_verdict, heatmap_info, quality_issue)

    return {
        "verdict": final_verdict,
        "confidence": final_confidence,
        "heatmap_path": heatmap_path,
        "explanation": explanation,
        "class_scores": {
            "ai_generated": round(synth_avg * 100, 2),
            "real": round((1 - synth_avg) * 100, 2),
        },
        "timeline": timeline,
    }

BREVO_API_KEY = os.getenv("BREVO_API_KEY")
BREVO_FROM_EMAIL = os.getenv("BREVO_FROM_EMAIL")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
# Per-user daily safety ceilings, NOT a product limit. Credits (billing.py)
# are what actually meter usage and pay for each call; these exist only so
# a stolen login or a runaway script can't burn through a paying user's
# whole balance (or Google's shared Street View free quota) in minutes.
# Deliberately high enough that normal use never reaches them, and
# deliberately not shown anywhere in the UI or the stats API.
FACT_CHECK_DAILY_LIMIT = 100
# Scoped to Street View verification specifically (not every /geolocate
# check) — that's the one step that spends real Google Maps money.
STREETVIEW_VERIFY_DAILY_LIMIT = 100
VERIFICATION_TOKEN_TTL_HOURS = 24

def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def _send_verification_email(to_email: str, token: str):
    """Best-effort send via Brevo's REST API (stdlib urllib — no new
    dependency). Switched from Resend: Resend's sandbox sender can only
    deliver to the email on the Resend account itself without a verified
    *domain* (DNS records), which this project doesn't have. Brevo only
    requires verifying a single sender *email address* (no domain
    ownership needed) and can then deliver to any recipient — confirmed
    against a real signup from a different address after Resend silently
    failed to deliver to anyone but the account owner. A failed/skipped
    send never breaks signup itself; the user can always request a fresh
    link via /resend-verification."""
    verify_url = f"{FRONTEND_URL.rstrip('/')}/verify-email?token={token}"
    if not BREVO_API_KEY or not BREVO_FROM_EMAIL:
        # Mirrors the JWT_SECRET_KEY dev-mode warning in auth.py: no real
        # email infra configured locally, so the link is just logged
        # instead of silently vanishing.
        print(f"DEV MODE: BREVO_API_KEY/BREVO_FROM_EMAIL not set — verification link for {to_email}: {verify_url}")
        return
    body = json.dumps({
        "sender": {"email": BREVO_FROM_EMAIL, "name": "DeepGuard"},
        "to": [{"email": to_email}],
        "subject": "Verify your DeepGuard account",
        "htmlContent": (
            f"<p>Welcome to DeepGuard. Click the link below to verify your email address:</p>"
            f"<p><a href=\"{verify_url}\">{verify_url}</a></p>"
            f"<p>This link expires in {VERIFICATION_TOKEN_TTL_HOURS} hours.</p>"
        ),
    }).encode()
    req = urllib_request.Request(
        "https://api.brevo.com/v3/smtp/email", data=body, method="POST",
        headers={"api-key": BREVO_API_KEY, "Content-Type": "application/json"},
    )
    try:
        with urllib_request.urlopen(req, timeout=10) as resp:
            resp.read()
    except urllib_error.URLError as e:
        print(f"WARNING: failed to send verification email to {to_email}: {e}")

def _send_team_invite_email(to_email: str, team_name: str, inviter: str, token: str):
    """Same Brevo/urllib integration as the verification email. The link
    opens a public page that carries the token through login/signup."""
    invite_url = f"{FRONTEND_URL.rstrip('/')}/accept-invite?token={token}"
    if not BREVO_API_KEY or not BREVO_FROM_EMAIL:
        print(f"DEV MODE: BREVO_API_KEY/BREVO_FROM_EMAIL not set — team invite link for {to_email}: {invite_url}")
        return
    team, who = html.escape(team_name), html.escape(inviter)
    body = json.dumps({
        "sender": {"email": BREVO_FROM_EMAIL, "name": "DeepGuard"},
        "to": [{"email": to_email}],
        "subject": f"{inviter} invited you to {team_name} on DeepGuard",
        "htmlContent": (
            f"<p>{who} invited you to join the <b>{team}</b> workspace on DeepGuard.</p>"
            f"<p><a href=\"{invite_url}\">Accept the invitation</a></p>"
            f"<p>Use the account for this email address ({html.escape(to_email)}). "
            f"The link expires in {teams.INVITE_TTL_DAYS} days.</p>"
        ),
    }).encode()
    req = urllib_request.Request(
        "https://api.brevo.com/v3/smtp/email", data=body, method="POST",
        headers={"api-key": BREVO_API_KEY, "Content-Type": "application/json"},
    )
    try:
        with urllib_request.urlopen(req, timeout=10) as resp:
            resp.read()
    except urllib_error.URLError as e:
        print(f"WARNING: failed to send team invite to {to_email}: {e}")

RESET_TOKEN_TTL_HOURS = 1

def _send_reset_email(to_email: str, token: str):
    """Same Brevo/urllib integration as _send_verification_email, own
    subject/body and a shorter TTL — a password-reset link grants account
    takeover if intercepted, so it shouldn't stay valid as long as a
    signup-verification link does."""
    reset_url = f"{FRONTEND_URL.rstrip('/')}/reset-password?token={token}"
    if not BREVO_API_KEY or not BREVO_FROM_EMAIL:
        print(f"DEV MODE: BREVO_API_KEY/BREVO_FROM_EMAIL not set — password reset link for {to_email}: {reset_url}")
        return
    body = json.dumps({
        "sender": {"email": BREVO_FROM_EMAIL, "name": "DeepGuard"},
        "to": [{"email": to_email}],
        "subject": "Reset your DeepGuard password",
        "htmlContent": (
            f"<p>We received a request to reset your DeepGuard password. Click the link below to choose a new one:</p>"
            f"<p><a href=\"{reset_url}\">{reset_url}</a></p>"
            f"<p>This link expires in {RESET_TOKEN_TTL_HOURS} hour(s). If you didn't request this, you can safely ignore this email.</p>"
        ),
    }).encode()
    req = urllib_request.Request(
        "https://api.brevo.com/v3/smtp/email", data=body, method="POST",
        headers={"api-key": BREVO_API_KEY, "Content-Type": "application/json"},
    )
    try:
        with urllib_request.urlopen(req, timeout=10) as resp:
            resp.read()
    except urllib_error.URLError as e:
        print(f"WARNING: failed to send password reset email to {to_email}: {e}")

def _issue_verification_token(user: models.User, db: Session):
    token = secrets.token_urlsafe(32)
    user.verification_token_hash = _hash_token(token)
    user.verification_token_expires = datetime.utcnow() + timedelta(hours=VERIFICATION_TOKEN_TTL_HOURS)
    db.commit()
    _send_verification_email(user.email, token)

MIN_PASSWORD_LENGTH = 8

def _validate_password_strength(password: str):
    """Shared by /signup and /reset-password — kept out of /me/change-password
    deliberately, matching that endpoint's existing (weaker, length-only)
    check, since strengthening it wasn't asked for and would silently
    change behavior for an unrelated flow. Mirrored in the frontend's
    utils/passwordRules.js for live feedback; this is the actual enforced
    rule, the frontend copy is only a UX hint."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(status_code=400, detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if not re.search(r'[A-Z]', password):
        raise HTTPException(status_code=400, detail="Password must contain at least one uppercase letter.")
    if not re.search(r'[a-z]', password):
        raise HTTPException(status_code=400, detail="Password must contain at least one lowercase letter.")
    if not re.search(r'[0-9]', password):
        raise HTTPException(status_code=400, detail="Password must contain at least one number.")
    if not re.search(r'[^A-Za-z0-9]', password):
        raise HTTPException(status_code=400, detail="Password must contain at least one special character.")

@app.post("/signup", response_model=schemas.UserOut)
def signup(user: schemas.UserCreate, db: Session = Depends(get_db)):
    existing = db.query(models.User).filter(models.User.email == user.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    existing_username = db.query(models.User).filter(models.User.username == user.username).first()
    if existing_username:
        raise HTTPException(status_code=400, detail="Username already taken")
    _validate_password_strength(user.password)
    new_user = models.User(
        email=user.email, username=user.username,
        hashed_password=auth.hash_password(user.password), is_verified=False,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    _issue_verification_token(new_user, db)
    return new_user

@app.post("/login", response_model=schemas.Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == form_data.username).first()
    if not user or not auth.verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if not user.is_verified:
        raise HTTPException(
            status_code=403,
            detail="Please verify your email before logging in. Check your inbox for the verification link.",
        )
    token = auth.create_access_token({"sub": user.email})
    return {"access_token": token, "token_type": "bearer"}

@app.post("/verify-email")
def verify_email(payload: schemas.VerifyEmailRequest, db: Session = Depends(get_db)):
    """Deliberately idempotent: the token is NOT cleared on success, only
    checked against expiry. Email verification links are routinely
    pre-fetched by corporate mail-security scanners (Safe Links, Proofpoint,
    etc.) and hit twice by React StrictMode's double effect-invoke in dev —
    both would 400 on a second, legitimate click if the token were burned
    after one use. The token still expires naturally after
    VERIFICATION_TOKEN_TTL_HOURS, and re-verifying just re-confirms a
    boolean rather than granting any access, so replay risk is low."""
    token_hash = _hash_token(payload.token)
    user = db.query(models.User).filter(models.User.verification_token_hash == token_hash).first()
    if not user or not user.verification_token_expires or user.verification_token_expires < datetime.utcnow():
        raise HTTPException(status_code=400, detail="This verification link is invalid or has expired.")
    user.is_verified = True
    db.commit()
    return {"detail": "Email verified successfully. You can now log in."}

@app.post("/resend-verification")
def resend_verification(payload: schemas.ResendVerificationRequest, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == payload.email).first()
    if not user:
        raise HTTPException(status_code=404, detail="No account found with that email.")
    if user.is_verified:
        return {"detail": "This account is already verified — you can log in."}
    _issue_verification_token(user, db)
    return {"detail": "Verification email sent. Check your inbox."}

@app.post("/forgot-password")
def forgot_password(payload: schemas.ForgotPasswordRequest, db: Session = Depends(get_db)):
    """Deliberately always returns the same generic message regardless of
    whether the email is registered — unlike /resend-verification (which
    404s on an unknown email), a password-reset request is exactly the
    kind of probe that shouldn't be able to enumerate real accounts."""
    user = db.query(models.User).filter(models.User.email == payload.email).first()
    if user:
        token = secrets.token_urlsafe(32)
        user.reset_token_hash = _hash_token(token)
        user.reset_token_expires = datetime.utcnow() + timedelta(hours=RESET_TOKEN_TTL_HOURS)
        db.commit()
        _send_reset_email(user.email, token)
    return {"detail": "If an account exists for that email, a password reset link has been sent."}

@app.post("/reset-password")
def reset_password(payload: schemas.ResetPasswordRequest, db: Session = Depends(get_db)):
    _validate_password_strength(payload.new_password)
    token_hash = _hash_token(payload.token)
    user = db.query(models.User).filter(models.User.reset_token_hash == token_hash).first()
    if not user or not user.reset_token_expires or user.reset_token_expires < datetime.utcnow():
        raise HTTPException(status_code=400, detail="This password reset link is invalid or has expired.")
    user.hashed_password = auth.hash_password(payload.new_password)
    # Burn the token immediately on success — unlike /verify-email (kept
    # deliberately idempotent since re-verifying just re-confirms a
    # boolean), a reset token grants an actual account takeover if reused,
    # so it must not survive being hit a second time.
    user.reset_token_hash = None
    user.reset_token_expires = None
    db.commit()
    return {"detail": "Password reset successfully. You can now log in with your new password."}

@app.post("/me/change-password")
def change_password(payload: schemas.ChangePasswordRequest, db: Session = Depends(get_db),
                     current_user: models.User = Depends(auth.get_current_user)):
    """Real, working password change — verifies the current password
    before accepting a new one, same hashing path as signup/login. Note:
    existing JWTs stay valid until they naturally expire (7 days) since
    they carry no password-version claim — a leaked-and-still-valid old
    token isn't invalidated by this alone. Out of scope for now; would
    need a token-revocation mechanism to fully close that gap."""
    if not auth.verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if len(payload.new_password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"New password must be at least {MIN_PASSWORD_LENGTH} characters.",
        )
    if auth.verify_password(payload.new_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="New password must be different from your current password.")
    current_user.hashed_password = auth.hash_password(payload.new_password)
    db.commit()
    return {"detail": "Password updated successfully."}

@app.post("/check-duplicate", response_model=schemas.DuplicateCheckResponse)
def check_duplicate(payload: schemas.DuplicateCheckRequest, db: Session = Depends(get_db),
                     current_user: models.User = Depends(auth.get_current_user)):
    """The active, upload-time half of duplicate-file detection — the
    historical version in /me/stats just flags hash collisions already in
    the DB after the fact; this one lets the frontend ask *before* paying
    for real model inference, which is the actually-expensive part on this
    CPU-only setup. The client hashes the file locally (Web Crypto, same
    raw-byte SHA-256 as sha256_of_file below) and sends just the hash, not
    the file, so this check costs nothing beyond one indexed-ish query.
    Scoped per-user (someone else uploading the same stock photo isn't a
    duplicate from this user's perspective) and per detection_type (the
    same video checked for deepfake vs. ai_generated are legitimately two
    different analyses, not a redundant repeat)."""
    existing = (
        db.query(models.Upload)
        .filter(
            models.Upload.user_id == current_user.id,
            models.Upload.file_hash == payload.file_hash,
            models.Upload.media_type == payload.media_type,
            models.Upload.detection_type == payload.detection_type,
        )
        .order_by(models.Upload.uploaded_at.desc())
        .first()
    )
    if existing is None:
        return schemas.DuplicateCheckResponse(is_duplicate=False)
    return schemas.DuplicateCheckResponse(
        is_duplicate=True,
        existing_upload_id=existing.id,
        existing_verdict=existing.verdict,
        existing_uploaded_at=existing.uploaded_at,
    )

@app.post("/fact-check", response_model=schemas.FactCheckOut)
@gating.requires_feature("fact_check")
@billing.charges("fact_check")
def fact_check_endpoint(
    claim: str = Form(...), upload_id: int = Form(None), file: UploadFile = File(None),
    db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user),
):
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    today_count = db.query(models.FactCheck).filter(
        models.FactCheck.user_id == current_user.id, models.FactCheck.created_at >= today_start,
    ).count()
    if today_count >= FACT_CHECK_DAILY_LIMIT:
        raise HTTPException(
            status_code=429,
            detail="You're sending fact-checks unusually fast. Please try again later.",
        )

    media_path = None
    saved_media_path = None  # only set (and persisted) for a fresh standalone upload
    temp_frame_path = None  # only set for a video upload_id reuse; cleaned up after use below
    if upload_id is not None:
        upload = db.query(models.Upload).filter(
            models.Upload.id == upload_id, models.Upload.user_id == current_user.id,
        ).first()
        if not upload:
            raise HTTPException(status_code=404, detail="Upload not found")
        if upload.media_type == "video":
            # upload.file_path is the user's persisted original video — unlike
            # the fresh-upload branch below, it must NOT be touched or deleted
            # here (other features, e.g. re-viewing that upload, still need it).
            # Extract a throwaway frame into a separate temp file instead.
            try:
                frames = extract_frames_from_video(upload.file_path, max_frames=10)
            except Exception:
                frames = []
            if frames:
                mid_frame = frames[len(frames) // 2][0]
                temp_frame_path = os.path.join(UPLOAD_DIR, f"factcheck_frame_upload{upload.id}.jpg")
                mid_frame.convert("RGB").save(temp_frame_path, quality=90)
                media_path = temp_frame_path
            else:
                media_path = None  # degrade gracefully rather than 500
        elif upload.media_type == "audio":
            media_path = None  # no visual media to send; claim-only text path still works
        else:
            media_path = upload.file_path
    elif file is not None:
        stored_name = _stored_name(file)
        file_path = os.path.join(UPLOAD_DIR, stored_name)
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        try:
            if file.content_type and file.content_type.startswith("video"):
                frames = extract_frames_from_video(file_path, max_frames=10)
                if not frames:
                    raise ValueError("no frames")
                mid_frame = frames[len(frames) // 2][0]
                media_path = os.path.join(UPLOAD_DIR, f"factcheck_frame_{stored_name}.jpg")
                mid_frame.convert("RGB").save(media_path, quality=90)
                os.remove(file_path)  # original video is fully superseded by the extracted frame
            else:
                pil_image = Image.open(file_path)
                pil_image.verify()
                media_path = file_path
        except Exception:
            os.remove(file_path)
            raise HTTPException(
                status_code=400,
                detail="This doesn't look like a valid image or video file.",
            )
        saved_media_path = media_path

    result = fact_check.run_fact_check(claim, image_path=media_path)

    if temp_frame_path:
        try:
            os.remove(temp_frame_path)
        except Exception:
            pass  # best-effort cleanup; never mask the real response over this

    record = models.FactCheck(
        user_id=current_user.id, upload_id=upload_id, claim=claim,
        verdict=result["verdict"], explanation=result["explanation"],
        sources=result["sources"], media_path=saved_media_path,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


@app.get("/fact-checks/recent", response_model=list[schemas.FactCheckOut])
def recent_fact_checks(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    """Feeds the standalone Fact Check page's "your recent checks" list —
    standalone checks only (upload_id is null); a check attached to a
    specific upload already shows up on that upload's own result/history
    instead, so it's not duplicated here."""
    return (
        db.query(models.FactCheck)
        .filter(models.FactCheck.user_id == current_user.id, models.FactCheck.upload_id.is_(None))
        .order_by(models.FactCheck.created_at.desc())
        .limit(10)
        .all()
    )


@app.post("/analyze/image", response_model=schemas.UploadOut)
@billing.charges("image")
def analyze_image_endpoint(file: UploadFile = File(...), db: Session = Depends(get_db),
                            current_user: models.User = Depends(auth.get_current_user)):
    started_at = time.monotonic()
    stored_name = _stored_name(file)
    file_path = os.path.join(UPLOAD_DIR, stored_name)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    try:
        pil_image = Image.open(file_path)
        pil_image.verify()
        pil_image = Image.open(file_path)  # reopen: verify() consumes the file object
        compression_info = assess_image_compression(pil_image)  # before .convert() drops the JPEG quant table
        pil_image = pil_image.convert("RGB")
    except (UnidentifiedImageError, OSError):
        os.remove(file_path)
        raise HTTPException(
            status_code=400,
            detail="This doesn't look like a valid image file. Please upload a JPG, PNG, or WEBP image.",
        )

    if image_model is None:
        raise HTTPException(status_code=503, detail="The image detection model is not available on this server.")

    verdict, confidence, class_scores, raw_verdict, quality_issue = predict_image(image_model, pil_image)

    if quality_issue:
        heatmap_path = None
        heatmap_info = None
    else:
        predicted_class_index = 0 if raw_verdict == "FAKE" else 1
        heatmap_filename = f"heatmap_{stored_name}.jpg"
        heatmap_path = os.path.join(UPLOAD_DIR, heatmap_filename)
        heatmap_info = generate_heatmap(image_model, pil_image, predicted_class_index, heatmap_path)
    explanation = build_explanation(verdict, heatmap_info, quality_issue)
    file_hash = sha256_of_file(file_path)
    file_metadata = extract_image_metadata(file_path)
    provenance = extract_c2pa_provenance(file_path)
    review_status = compute_review_status(verdict)
    analysis_meta = {
        "model_version": IMAGE_MODEL_VERSION,
        "duration_seconds": round(time.monotonic() - started_at, 2),
        "file_size_bytes": os.path.getsize(file_path),
        "compression": compression_info,
    }

    record = models.Upload(user_id=current_user.id, file_path=file_path, media_type="image",
                            detection_type="ai_generated", verdict=verdict, confidence=confidence,
                            class_scores=class_scores,
                            heatmap_path=heatmap_path, explanation=explanation, file_hash=file_hash,
                            file_metadata=file_metadata, provenance=provenance, review_status=review_status,
                            analysis_meta=analysis_meta)
    db.add(record)
    db.commit()
    db.refresh(record)
    return _upload_out(db, current_user, record)

VIDEO_DETECTION_TYPES = {"deepfake", "ai_generated"}

@app.post("/analyze/video", response_model=schemas.UploadOut)
@billing.charges("video")
def analyze_video_endpoint(file: UploadFile = File(...), detection_type: str = Form(...),
                            db: Session = Depends(get_db),
                            current_user: models.User = Depends(auth.get_current_user)):
    started_at = time.monotonic()
    if detection_type not in VIDEO_DETECTION_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid detection_type '{detection_type}'. Must be one of: {', '.join(VIDEO_DETECTION_TYPES)}.",
        )

    stored_name = _stored_name(file)
    file_path = os.path.join(UPLOAD_DIR, stored_name)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    if not is_valid_video_file(file_path):
        os.remove(file_path)
        raise HTTPException(
            status_code=400,
            detail="This doesn't look like a valid video file, or no frames could be read from it. "
                   "Please upload an MP4, MOV, AVI, or WEBM video.",
        )

    whole_frame_ready = not (manipulation_model is None or manipulation_feature_extractor is None or temporal_gru is None)
    per_person_ready = face_model is not None and face_detector is not None
    if detection_type == "deepfake" and not (whole_frame_ready or per_person_ready):
        raise HTTPException(status_code=503, detail="The deepfake/face-swap detection model is not available on this server.")
    if detection_type == "ai_generated" and synthetic_model is None:
        raise HTTPException(status_code=503, detail="The AI-generated-video detection model is not available on this server.")

    frames = extract_frames_from_video(file_path)
    if not frames:
        os.remove(file_path)
        raise HTTPException(status_code=400, detail="Could not extract frames from video")

    if detection_type == "deepfake":
        results = analyze_deepfake(frames, stored_name)
    else:
        results = analyze_ai_generated_video(frames, stored_name)

    file_hash = sha256_of_file(file_path)
    video_metadata = extract_video_metadata(file_path)
    creation_metadata = extract_video_creation_metadata(file_path)
    if creation_metadata:
        video_metadata = {**(video_metadata or {}), **creation_metadata}
    provenance = extract_c2pa_provenance(file_path)
    review_status = compute_review_status(results["verdict"])
    per_person = results.get("people") is not None
    if detection_type != "deepfake":
        model_version = SYNTHETIC_MODEL_VERSION
    else:
        model_version = FACE_MODEL_VERSION if per_person else MANIPULATION_MODEL_VERSION
    analysis_meta = {
        "model_version": model_version,
        "duration_seconds": round(time.monotonic() - started_at, 2),
        "file_size_bytes": os.path.getsize(file_path),
        "face_count": results.get("face_count"),  # only set for the deepfake/face-swap check
        "compression": assess_video_compression(file_path, video_metadata),
    }
    if per_person:
        analysis_meta["people"] = results["people"]  # per-person verdicts, deepfake check only

    record = models.Upload(
        user_id=current_user.id, file_path=file_path, media_type="video",
        detection_type=detection_type,
        verdict=results["verdict"], confidence=results["confidence"],
        class_scores=results["class_scores"],
        heatmap_path=results["heatmap_path"], explanation=results["explanation"],
        file_hash=file_hash, timeline=results.get("timeline"), review_status=review_status,
        file_metadata=video_metadata, provenance=provenance, analysis_meta=analysis_meta,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return _upload_out(db, current_user, record)

@app.post("/analyze/audio", response_model=schemas.UploadOut)
@billing.charges("audio")
def analyze_audio_endpoint(file: UploadFile = File(...), db: Session = Depends(get_db),
                            current_user: models.User = Depends(auth.get_current_user)):
    started_at = time.monotonic()
    stored_name = _stored_name(file)
    file_path = os.path.join(UPLOAD_DIR, stored_name)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    if audio_model is None or AUDIO_NORM_MEAN is None:
        raise HTTPException(status_code=503, detail="The audio/voice-spoof detection model is not available on this server.")

    try:
        file_path = ensure_soundfile_readable(file_path)
        extract_audio_features(file_path)
    except Exception:
        if os.path.exists(file_path):
            os.remove(file_path)
        raise HTTPException(
            status_code=400,
            detail="This doesn't look like a valid audio file. Please upload a WAV, FLAC, MP3, M4A, or OGG file.",
        )

    verdict, confidence, class_scores, quality_issue = predict_audio(audio_model, file_path)
    explanation = build_audio_explanation(verdict, quality_issue)
    file_hash = sha256_of_file(file_path)
    review_status = compute_review_status(verdict)
    analysis_meta = {
        "model_version": AUDIO_MODEL_VERSION,
        "duration_seconds": round(time.monotonic() - started_at, 2),
        "file_size_bytes": os.path.getsize(file_path),
    }

    record = models.Upload(user_id=current_user.id, file_path=file_path, media_type="audio",
                            detection_type=None, verdict=verdict, confidence=confidence,
                            class_scores=class_scores, explanation=explanation, file_hash=file_hash,
                            review_status=review_status, analysis_meta=analysis_meta)
    db.add(record)
    db.commit()
    db.refresh(record)
    return _upload_out(db, current_user, record)

@app.post("/geolocate", response_model=schemas.GeolocationCheckOut)
@gating.requires_feature("geolocation")
@billing.charges("geolocate")
def geolocate_endpoint(file: UploadFile = File(...), db: Session = Depends(get_db),
                        current_user: models.User = Depends(auth.get_current_user)):
    """Persists every check (unlike the first cut of this feature, which
    was deliberately stateless) so the user has real history and so
    /geolocate/{id}/verify can look the file back up by id instead of
    requiring a second upload of the same image."""
    stored_name = _stored_name(file)
    file_path = os.path.join(UPLOAD_DIR, stored_name)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    try:
        pil_image = Image.open(file_path)
        pil_image.verify()
    except (UnidentifiedImageError, OSError):
        os.remove(file_path)
        raise HTTPException(
            status_code=400,
            detail="This doesn't look like a valid image file. Please upload a JPG, PNG, or WEBP image.",
        )

    exif_metadata = extract_image_metadata(file_path)
    result = geolocation.analyze_geolocation(file_path, exif_gps=exif_metadata)

    exif = result["exif"] or {}
    record = models.GeolocationCheck(
        user_id=current_user.id, file_path=file_path,
        exif_latitude=exif.get("latitude"), exif_longitude=exif.get("longitude"),
        exif_place_name=exif.get("place_name"),
        visual_candidates=result["visual_candidates"],
        mismatch=result["mismatch"], mismatch_distance_km=result["mismatch_distance_km"],
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record

@app.post("/geolocate/{geolocation_id}/verify", response_model=schemas.GeolocationCheckOut)
@gating.requires_feature("street_view")
@billing.charges("streetview_verify")
def verify_geolocation_endpoint(geolocation_id: int, db: Session = Depends(get_db),
                                 current_user: models.User = Depends(auth.get_current_user)):
    """The paid, explicitly-triggered second step: fetches real Street
    View/satellite imagery at this check's own visual candidates and asks
    Claude's vision to compare them against the originally uploaded photo.
    Costs credits (billing.py) like every metered call; also subject to
    the STREETVIEW_VERIFY_DAILY_LIMIT safety ceiling."""
    record = db.query(models.GeolocationCheck).filter(
        models.GeolocationCheck.id == geolocation_id, models.GeolocationCheck.user_id == current_user.id,
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="Geolocation check not found")

    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    today_count = db.query(models.GeolocationCheck).filter(
        models.GeolocationCheck.user_id == current_user.id,
        models.GeolocationCheck.verified_at.isnot(None),
        models.GeolocationCheck.verified_at >= today_start,
    ).count()
    if today_count >= STREETVIEW_VERIFY_DAILY_LIMIT:
        raise HTTPException(
            status_code=429,
            detail="You're sending Street View verifications unusually fast. Please try again later.",
        )

    if not record.visual_candidates:
        raise HTTPException(status_code=400, detail="This check has no visual candidates to verify against.")

    result = geolocation.verify_candidates_with_claude(record.file_path, record.visual_candidates)
    record.verification_verdict = result["verdict"]
    record.verification_matched_index = result["matched_candidate_index"]
    record.verification_explanation = result["explanation"]
    record.verification_comparisons = result["comparisons"]
    record.verified_at = datetime.utcnow()
    db.commit()
    db.refresh(record)
    return record

@app.get("/geolocations/recent", response_model=list[schemas.GeolocationCheckOut])
def recent_geolocations(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    """Feeds the Geolocation page's "Your recent checks" list, same
    pattern as /fact-checks/recent."""
    return (
        db.query(models.GeolocationCheck)
        .filter(models.GeolocationCheck.user_id == current_user.id)
        .order_by(models.GeolocationCheck.created_at.desc())
        .all()
    )

@app.get("/my-uploads", response_model=list[schemas.UploadOut])
def get_my_uploads(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    rows = db.query(models.Upload).filter(models.Upload.user_id == current_user.id).order_by(models.Upload.uploaded_at.desc()).all()
    unlocked = gating.has_feature(db, current_user, "details")
    return [_upload_out(db, current_user, row, unlocked) for row in rows]

def _upload_out(db, user, record, unlocked=None):
    """UploadOut for `user`, with the supporting evidence removed unless
    their plan includes it (gating.py)."""
    if unlocked is None:
        unlocked = gating.has_feature(db, user, "details")
    return gating.shape_upload(schemas.UploadOut.model_validate(record).model_dump(), unlocked)

@app.get("/files/{name}")
def get_signed_file(name: str, exp: str = "", sig: str = ""):
    """Serves a heatmap/thumbnail from the upload folder, but only to
    someone holding a link the server itself signed (and only until it
    expires). Replaces the old public /uploads folder."""
    if not gating.verify_file_signature(name, exp, sig):
        raise HTTPException(status_code=403, detail="This link is invalid or has expired.")
    root = os.path.realpath(UPLOAD_DIR)
    path = os.path.realpath(os.path.join(root, name))
    if os.path.dirname(path) != root or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=300"})

@app.get("/billing/plans")
def get_billing_plans():
    """Public catalogue for the pricing page. Everything comes from
    plans.py, the same table checkout validates against."""
    return {
        "currency": plans.CURRENCY,
        "payments_enabled": payments.is_configured(),
        "plans": [
            {"id": pid, **p, "features": [plans.FEATURE_LABELS[f] for f in plans.features_for(pid)]}
            for pid, p in plans.PLANS.items()
        ],
        "packs": [{"id": pid, **p} for pid, p in plans.TOPUP_PACKS.items()],
    }

@app.post("/billing/checkout", response_model=schemas.CheckoutOut)
def billing_checkout(payload: schemas.CheckoutRequest, db: Session = Depends(get_db),
                      current_user: models.User = Depends(auth.get_current_user)):
    return subscriptions.create_checkout(
        db, current_user, payload.kind, plan=payload.plan, interval=payload.interval, pack=payload.pack,
    )

@app.post("/billing/webhook")
async def billing_webhook(request: Request, db: Session = Depends(get_db)):
    """Stripe calls this; there is no user session, so the Stripe signature
    is the only authentication. Anything unverifiable is rejected before it
    can touch credits."""
    payload = await request.body()
    signature = request.headers.get("stripe-signature", "")
    try:
        event = payments.construct_event(payload, signature)
    except payments.WebhookSignatureError:
        raise HTTPException(status_code=400, detail="Invalid webhook signature.")
    return {"status": subscriptions.handle_event(db, event)}

@app.get("/me/billing")
def get_my_billing(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    return subscriptions.billing_summary(db, current_user)

@app.get("/me/credits", response_model=schemas.CreditsOut)
def get_my_credits(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    plan = gating.current_plan(db, current_user)
    # A workspace member spends (and sees) the shared pool, not their own.
    payer = teams.pool_owner(db, current_user)
    balances = billing.get_balances(db, payer or current_user)
    membership = teams.membership_of(db, current_user) if payer else None
    if membership:
        # Members never see the shared pool or its buckets: only their own
        # allowance (None = no personal limit, shown as "Team credits").
        mine = teams.allowance(db, current_user)
        spendable = mine["remaining"]
        team = {
            "name": teams._org(db, membership.org_id).name, "role": membership.role,
            "monthly_limit": mine["monthly_limit"], "used_this_month": mine["used_this_month"],
            "remaining": mine["remaining"], "resets_on": mine["resets_on"],
        }
        return {
            "free": 0, "plan_credits": 0, "topup": 0, "total": spendable or 0, "costs": billing.COSTS,
            "plan": plan, "features": list(plans.features_for(plan)), "team": team, "spendable": spendable,
        }
    team, spendable = None, balances["total"]
    return {
        "free": balances["free"], "plan_credits": balances["plan"], "topup": balances["topup"],
        "total": balances["total"], "costs": billing.COSTS,
        "plan": plan, "features": list(plans.features_for(plan)), "team": team,
        "spendable": spendable,
    }

@app.get("/team")
def get_team(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    return teams.summary(db, current_user)

@app.post("/team")
def create_team(payload: schemas.TeamCreate, db: Session = Depends(get_db),
                current_user: models.User = Depends(auth.get_current_user)):
    teams.create_team(db, current_user, payload.name)
    return teams.summary(db, current_user)

@app.post("/team/invitations")
def invite_to_team(payload: schemas.TeamInvite, db: Session = Depends(get_db),
                   current_user: models.User = Depends(auth.get_current_user)):
    invitation, token = teams.create_invitation(db, current_user, payload.email)
    team_name = teams._org(db, invitation.org_id).name
    _send_team_invite_email(invitation.email, team_name, current_user.username or current_user.email, token)
    return teams.summary(db, current_user)

@app.delete("/team/invitations/{invitation_id}")
def revoke_team_invitation(invitation_id: int, db: Session = Depends(get_db),
                           current_user: models.User = Depends(auth.get_current_user)):
    teams.revoke_invitation(db, current_user, invitation_id)
    return teams.summary(db, current_user)

@app.get("/team/invitations/preview")
def preview_team_invitation(token: str, db: Session = Depends(get_db)):
    """Public: lets the accept page say which workspace and which email the
    invitation is for before the person logs in. Reveals nothing for an
    invalid or expired token."""
    return teams.invitation_preview(db, token)

@app.post("/team/invitations/accept")
def accept_team_invitation(payload: schemas.TeamAccept, db: Session = Depends(get_db),
                           current_user: models.User = Depends(auth.get_current_user)):
    teams.accept_invitation(db, current_user, payload.token)
    return teams.summary(db, current_user)

@app.patch("/team/members/{user_id}")
def update_team_member(user_id: int, payload: schemas.TeamMemberUpdate, db: Session = Depends(get_db),
                       current_user: models.User = Depends(auth.get_current_user)):
    teams.set_member_limit(db, current_user, user_id, payload.monthly_cap)
    return teams.summary(db, current_user)

@app.delete("/team/members/{user_id}")
def remove_team_member(user_id: int, db: Session = Depends(get_db),
                       current_user: models.User = Depends(auth.get_current_user)):
    teams.remove_member(db, current_user, user_id)
    return teams.summary(db, current_user)

@app.post("/team/leave")
def leave_team(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    teams.leave(db, current_user)
    return teams.summary(db, current_user)

@app.get("/team/uploads")
def get_team_uploads(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    """Admins: every workspace member's checks, with the same plan-based
    shaping as /my-uploads."""
    unlocked = gating.has_feature(db, current_user, "details")
    out = []
    for upload, owner in teams.team_uploads(db, current_user):
        item = _upload_out(db, current_user, upload, unlocked)
        item["owner_username"] = owner.username
        item["owner_email"] = owner.email
        out.append(item)
    return out

@app.get("/me/credits/history")
def get_my_credit_history(limit: int = 50, db: Session = Depends(get_db),
                          current_user: models.User = Depends(auth.get_current_user)):
    """The user's own ledger, newest first: what was granted and spent."""
    limit = max(1, min(limit, 200))
    rows = (
        db.query(models.CreditTransaction)
        .filter(models.CreditTransaction.user_id == current_user.id)
        .order_by(models.CreditTransaction.created_at.desc(), models.CreditTransaction.id.desc())
        .limit(limit).all()
    )
    return [{"id": r.id, "bucket": r.bucket, "amount": r.amount, "reason": r.reason,
             "created_at": r.created_at} for r in rows]

@app.post("/billing/cancel")
def billing_cancel(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    return subscriptions.set_cancel_at_period_end(db, current_user, True)

@app.post("/billing/resume")
def billing_resume(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    return subscriptions.set_cancel_at_period_end(db, current_user, False)

@app.delete("/billing/pending-change")
def billing_cancel_pending_change(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    return subscriptions.cancel_pending_change(db, current_user)

@app.post("/billing/change-plan")
def billing_change_plan(payload: schemas.ChangePlanRequest, db: Session = Depends(get_db),
                        current_user: models.User = Depends(auth.get_current_user)):
    return subscriptions.change_plan(db, current_user, payload.plan, payload.interval)

@app.get("/me/payment-method")
def get_my_payment_method(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    return subscriptions.payment_method(db, current_user)

@app.post("/billing/portal", response_model=schemas.CheckoutOut)
def billing_portal(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    return subscriptions.portal_url(db, current_user)

@app.get("/me/stats", response_model=schemas.UserStatsOut)
def get_my_stats(db: Session = Depends(get_db), current_user: models.User = Depends(auth.get_current_user)):
    uploads = db.query(models.Upload).filter(models.Upload.user_id == current_user.id).all()
    fact_checks = db.query(models.FactCheck).filter(models.FactCheck.user_id == current_user.id).all()
    geolocations = db.query(models.GeolocationCheck).filter(models.GeolocationCheck.user_id == current_user.id).all()
    return compute_user_stats(current_user, uploads, fact_checks, geolocations)

@app.get("/my-uploads/{upload_id}/report")
@gating.requires_feature("report")
def download_report(upload_id: int, db: Session = Depends(get_db),
                     current_user: models.User = Depends(auth.get_current_user)):
    """Packages an existing analysis (verdict, confidence, class_scores,
    explanation, heatmap) into a downloadable PDF — no new inference, just
    presentation of data that's already real."""
    record = db.query(models.Upload).filter(
        models.Upload.id == upload_id, models.Upload.user_id == current_user.id
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="Upload not found")

    # Reassign the whole dict rather than mutate record.analysis_meta in
    # place — SQLAlchemy doesn't track in-place JSON mutations by default,
    # so an in-place update here would silently never get committed.
    meta = dict(record.analysis_meta or {})
    meta["report_download_count"] = meta.get("report_download_count", 0) + 1
    record.analysis_meta = meta
    db.commit()

    pdf_bytes = generate_report_pdf(record)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="deepguard_report_{upload_id}.pdf"'},
    )

@app.get("/model-transparency")
def get_model_transparency():
    """Public (no auth) — serves curated, real eval numbers for the honesty
    page: current in-distribution accuracy plus the DF26 cross-generator
    results, including the near-chance ones. Not derived per-request; just
    exposes the same numbers already in MODEL_CARD.md so the frontend can
    display them without duplicating them by hand."""
    path = os.path.join(os.path.dirname(__file__), "data", "model_transparency.json")
    if not os.path.exists(path):
        raise HTTPException(status_code=503, detail="Model transparency data is not available on this server.")
    with open(path) as f:
        return json.load(f)

@app.get("/verify/{case_id}", response_model=schemas.PublicVerificationOut)
def verify_report(case_id: str, db: Session = Depends(get_db)):
    """Public (no auth) — what a QR code printed on a downloaded report
    (report.py's generate_report_pdf) links to. Lets anyone who received a
    printed or forwarded report confirm it matches a real DeepGuard
    analysis, without trusting the copy itself. Deliberately returns only
    schemas.PublicVerificationOut's lean field set, not the full upload —
    see that schema's docstring for what's excluded and why."""
    upload_id = _upload_id_from_case_id(case_id.strip().upper())
    record = db.query(models.Upload).filter(models.Upload.id == upload_id).first() if upload_id else None
    if record is None:
        raise HTTPException(status_code=404, detail="No report found for this case ID.")
    return schemas.PublicVerificationOut(
        case_id=_case_id_for(record.id),
        media_type=record.media_type,
        detection_type=record.detection_type,
        verdict=record.verdict,
        confidence=record.confidence,
        uploaded_at=record.uploaded_at,
        file_hash=record.file_hash,
        review_status=record.review_status,
        model_version=(record.analysis_meta or {}).get("model_version"),
    )

@app.post("/feedback/{upload_id}")
def submit_feedback(upload_id: int, feedback: str, db: Session = Depends(get_db),
                     current_user: models.User = Depends(auth.get_current_user)):
    record = db.query(models.Upload).filter(models.Upload.id == upload_id, models.Upload.user_id == current_user.id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Upload not found")
    record.user_feedback = feedback
    db.commit()
    return {"status": "ok"}

@app.post("/my-uploads/{upload_id}/confirm", response_model=schemas.UploadOut)
def confirm_verdict(upload_id: int, payload: schemas.ConfirmVerdictRequest,
                     db: Session = Depends(get_db),
                     current_user: models.User = Depends(auth.get_current_user)):
    """Lets the uploader resolve their own UNCERTAIN result by picking which
    it actually is — no admin in the loop. Only usable on that user's own
    upload, only while it's still pending, and only with one of the options
    that check's model actually predicts."""
    record = db.query(models.Upload).filter(
        models.Upload.id == upload_id, models.Upload.user_id == current_user.id
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="Upload not found")
    if record.review_status != "needs_confirmation":
        raise HTTPException(status_code=400, detail="This analysis isn't awaiting confirmation.")

    valid_options = verdict_options_for(record.media_type, record.detection_type)
    if payload.verdict not in valid_options:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid verdict '{payload.verdict}'. Must be one of: {', '.join(valid_options)}.",
        )

    record.original_verdict = record.verdict
    record.verdict = payload.verdict
    record.review_status = "confirmed"
    record.confirmed_at = datetime.utcnow()
    db.commit()
    db.refresh(record)
    return _upload_out(db, current_user, record)