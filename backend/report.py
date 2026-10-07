"""
Generates the downloadable per-analysis PDF report. Packages data that
already exists (verdict, confidence, class_scores, explanation, heatmap
image) into a shareable document — no new computation, no new model
inference, just presentation.
"""
import io
import os
import textwrap

import qrcode
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdfcanvas
from PIL import Image

# Read fresh from the environment rather than imported from main — main.py
# already imports several pure functions FROM this module (the timeline
# helpers), so this module must not import main.py back or that becomes a
# circular import. Same default/pattern as main.py's own FRONTEND_URL.
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")

CASE_ID_PREFIX = "DG-"

def _case_id_for(upload_id):
    """A short, stable public identifier for an upload — just its real
    primary key, reformatted. Deliberately not a separate random/UUID
    column: the int id is already unique, stable, and never reused, so
    adding a second identifier would just be one more thing to keep in
    sync for no real benefit."""
    return f"{CASE_ID_PREFIX}{upload_id:05d}"

def _verdict_label(upload):
    """Audio's UNCERTAIN case is ~99% of genuine (non-spoofed) clips (see
    AUDIO_CONFIDENT_SPOOF_THRESHOLD in main.py) — relabeled for display so
    the report doesn't read as a failure/error state for the common case.
    Image/video UNCERTAIN is unaffected (that one really is a quality-gate
    failure, not the expected common outcome)."""
    if upload.media_type == "audio" and upload.verdict == "UNCERTAIN":
        return "INCONCLUSIVE"
    return upload.verdict

def _upload_id_from_case_id(case_id):
    """Parses a 'DG-00123'-style case ID back to its int upload id, or
    None if it isn't even validly formatted — the caller still has to
    check whether an upload with that id actually exists."""
    if not case_id or not case_id.startswith(CASE_ID_PREFIX):
        return None
    digits = case_id[len(CASE_ID_PREFIX):]
    if not digits.isdigit():
        return None
    return int(digits)

def _verify_url_for(case_id):
    return f"{FRONTEND_URL.rstrip('/')}/verify/{case_id}"

def _qr_image_reader(data):
    """Builds a QR code in memory (no temp file) and wraps it for
    reportlab's drawImage, same as how the heatmap image is drawn below —
    ImageReader accepts a file-like object just as happily as a path."""
    img = qrcode.make(data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return ImageReader(buf)

INK = HexColor("#1a1a1a")
DIM = HexColor("#555555")
LINE = HexColor("#cccccc")
TRACK = HexColor("#e8e8e8")

VERDICT_COLORS = {
    "REAL": HexColor("#1a7a4c"),
    "FAKE": HexColor("#b3261e"),
    "DEEPFAKE": HexColor("#b3261e"),
    "FACESWAP": HexColor("#b3261e"),
    "AI-GENERATED": HexColor("#a06a00"),
    "SPOOF": HexColor("#b3261e"),
    "UNCERTAIN": HexColor("#666666"),
}


def _class_score_color(key):
    if key in ("real", "bonafide"):
        return HexColor("#1a7a4c")
    if key == "ai_generated":
        return HexColor("#a06a00")
    return HexColor("#b3261e")  # fake, deepfake, faceswap, spoof


METADATA_LABELS = {
    "camera_make": "Camera Make",
    "camera_model": "Camera Model",
    "lens_model": "Lens",
    "software": "Software",
    "datetime_original": "Captured",
    "orientation": "Orientation",
    "image_width": "Width (px)",
    "image_height": "Height (px)",
    "gps_latitude": "GPS Latitude",
    "gps_longitude": "GPS Longitude",
    "codec": "Codec",
    "fps": "Frame Rate (FPS)",
    "resolution": "Resolution",
    "creation_date": "Created",
}


def _detection_label(media_type, detection_type):
    if media_type == "image":
        return "AI-Generated Image Check"
    if media_type == "audio":
        return "Voice Spoof Check"
    if detection_type == "ai_generated":
        return "AI-Generated Video Check"
    return "Deepfake / Face-Swap Check"


def _timeline_label(pct):
    if pct >= 60:
        return "likely AI"
    if pct >= 30:
        return "suspicious"
    return "likely real"


def _format_timestamp(seconds):
    total = round(seconds)
    return f"{total // 60:02d}:{total % 60:02d}"


def _build_timeline_segments(timeline):
    """Merges consecutive sampled frames sharing the same likely-real /
    suspicious / likely-AI bucket into labeled time ranges — mirrors the
    frontend's buildTimelineSegments() so the PDF and the dashboard read
    the same way, e.g. "00:00-00:04 likely real -> 00:05-00:11 suspicious"
    instead of a bare list of per-frame percentages."""
    if not timeline:
        return []
    segments = []
    current = {"start": timeline[0]["time"], "end": timeline[0]["time"], "label": _timeline_label(timeline[0]["fake_pct"])}
    for entry in timeline[1:]:
        label = _timeline_label(entry["fake_pct"])
        if label == current["label"]:
            current["end"] = entry["time"]
        else:
            segments.append(current)
            current = {"start": entry["time"], "end": entry["time"], "label": label}
    segments.append(current)
    return segments


def _format_timeline_summary(timeline):
    parts = []
    for seg in _build_timeline_segments(timeline):
        span = _format_timestamp(seg["start"])
        if seg["end"] != seg["start"]:
            span += f"–{_format_timestamp(seg['end'])}"
        parts.append(f"{span} {seg['label']}")
    return " → ".join(parts)


def generate_report_pdf(upload) -> bytes:
    buf = io.BytesIO()
    c = pdfcanvas.Canvas(buf, pagesize=A4)
    width, height = A4
    margin = 20 * mm
    y = height - margin

    # --- Header ---
    case_id = _case_id_for(upload.id)
    verify_url = _verify_url_for(case_id)

    c.setFont("Courier-Bold", 20)
    c.setFillColor(INK)
    c.drawString(margin, y, "DEEPGUARD")
    c.setFont("Courier", 8)
    c.setFillColor(DIM)
    c.drawRightString(width - margin, y, "AI CONTENT ANALYSIS REPORT")
    y -= 6 * mm
    c.setStrokeColor(INK)
    c.setLineWidth(1)
    c.line(margin, y, width - margin, y)
    y -= 10 * mm

    # --- QR verification (top-right) — scanning it lands on a public,
    # no-login page re-stating this exact verdict/case ID/hash, so a
    # printed or forwarded copy of this PDF can be checked against the
    # original without trusting the copy itself. ---
    qr_size = 24 * mm
    qr_top = y + 6 * mm
    c.drawImage(
        _qr_image_reader(verify_url), width - margin - qr_size, qr_top - qr_size,
        width=qr_size, height=qr_size,
    )
    c.setFont("Courier", 6.5)
    c.setFillColor(DIM)
    c.drawCentredString(width - margin - qr_size / 2, qr_top - qr_size - 4 * mm, "SCAN TO VERIFY")

    # --- Metadata ---
    c.setFont("Courier", 9)
    c.setFillColor(DIM)
    label = _detection_label(upload.media_type, upload.detection_type)
    c.drawString(margin, y, f"CHECK: {label.upper()}")
    y -= 5 * mm
    c.drawString(margin, y, f"ANALYZED: {upload.uploaded_at.strftime('%Y-%m-%d %H:%M UTC')}")
    y -= 5 * mm
    c.drawString(margin, y, f"CASE ID: {case_id}")
    y -= 5 * mm
    if upload.file_hash:
        c.drawString(margin, y, f"SHA-256: {upload.file_hash}")
        y -= 5 * mm
    y -= 7 * mm

    # --- Verdict ---
    verdict_color = VERDICT_COLORS.get(upload.verdict, INK)
    c.setFont("Courier-Bold", 28)
    c.setFillColor(verdict_color)
    c.drawString(margin, y, _verdict_label(upload))
    y -= 8 * mm
    if upload.confidence is not None:
        c.setFont("Courier", 11)
        c.setFillColor(INK)
        c.drawString(margin, y, f"Confidence: {upload.confidence:.1f}%")
        y -= 6 * mm

    if upload.review_status == "confirmed" and upload.original_verdict:
        original_label = "INCONCLUSIVE" if upload.media_type == "audio" and upload.original_verdict == "UNCERTAIN" else upload.original_verdict
        c.setFont("Courier-Oblique", 8)
        c.setFillColor(DIM)
        c.drawString(
            margin, y,
            f"The model was originally unsure ({original_label}) — the uploader confirmed this verdict.",
        )
        y -= 5 * mm

    y -= 6 * mm

    # --- Per-class signal breakdown (mirrors the web UI's signal bars) ---
    if upload.class_scores:
        c.setFont("Courier-Bold", 9)
        c.setFillColor(INK)
        c.drawString(margin, y, "SIGNAL BREAKDOWN")
        y -= 7 * mm
        bar_width = width - 2 * margin

        for key, pct in sorted(upload.class_scores.items(), key=lambda kv: -kv[1]):
            c.setFont("Courier", 9)
            c.setFillColor(INK)
            c.drawString(margin, y, key.replace("_", "-").upper())
            c.drawRightString(width - margin, y, f"{pct:.1f}%")
            y -= 3.5 * mm
            c.setFillColor(TRACK)
            c.rect(margin, y - 3 * mm, bar_width, 3 * mm, fill=1, stroke=0)
            c.setFillColor(_class_score_color(key))
            c.rect(margin, y - 3 * mm, bar_width * min(pct, 100) / 100, 3 * mm, fill=1, stroke=0)
            y -= 8 * mm
        y -= 4 * mm

    # --- Frame timeline (video only) ---
    if upload.timeline:
        c.setFont("Courier-Bold", 9)
        c.setFillColor(INK)
        c.drawString(margin, y, "FRAME TIMELINE")
        y -= 7 * mm
        c.setFont("Courier", 8.5)
        c.setFillColor(INK)
        summary = _format_timeline_summary(upload.timeline)
        for line in textwrap.wrap(summary, width=78):
            c.drawString(margin, y, line)
            y -= 4.5 * mm
        y -= 5.5 * mm

    # --- File metadata: EXIF for images, codec/FPS/resolution for video ---
    c.setFont("Courier-Bold", 9)
    c.setFillColor(INK)
    c.drawString(margin, y, "FILE METADATA")
    y -= 7 * mm
    c.setFont("Courier", 9)
    if upload.file_metadata:
        c.setFillColor(INK)
        for key, label in METADATA_LABELS.items():
            if key in upload.file_metadata:
                c.drawString(margin, y, f"{label.upper()}: {upload.file_metadata[key]}")
                y -= 4.5 * mm
    else:
        c.setFillColor(DIM)
        if upload.media_type == "image":
            c.drawString(margin, y, "No embedded metadata found in this file (common for AI-generated")
            y -= 4.2 * mm
            c.drawString(margin, y, "images and photos shared through apps that strip EXIF data).")
        else:
            c.drawString(margin, y, "No technical metadata could be read from this file.")
        y -= 4.5 * mm
    y -= 6 * mm

    # --- Content provenance (C2PA / Content Credentials) ---
    c.setFont("Courier-Bold", 9)
    c.setFillColor(INK)
    c.drawString(margin, y, "CONTENT PROVENANCE (C2PA)")
    y -= 7 * mm
    c.setFont("Courier", 9)
    if upload.provenance:
        p = upload.provenance
        c.setFillColor(INK)
        if p.get("claim_generator"):
            c.drawString(margin, y, f"CREATED WITH: {p['claim_generator']}")
            y -= 4.5 * mm
        if p.get("signer"):
            c.drawString(margin, y, f"SIGNED BY: {p['signer']}")
            y -= 4.5 * mm
        if p.get("digital_source_type"):
            c.drawString(margin, y, f"DECLARED SOURCE: {p['digital_source_type']}")
            y -= 4.5 * mm
        c.setFillColor(VERDICT_COLORS["REAL"] if p.get("validated") else HexColor("#a06a00"))
        status = "VERIFIED (trusted signer)" if p.get("validated") else f"PRESENT BUT NOT VERIFIED ({p.get('validation_state', 'unknown')})"
        c.drawString(margin, y, f"STATUS: {status}")
        y -= 4.5 * mm
    else:
        c.setFillColor(DIM)
        c.drawString(margin, y, "No Content Credentials (C2PA) found in this file — most images and")
        y -= 4.2 * mm
        c.drawString(margin, y, "videos today don't carry one; adoption is still early.")
        y -= 4.5 * mm
    y -= 6 * mm

    # --- Audio track analysis (video only — secondary voice-spoof signal
    # from the video's extracted audio track, same model as a standalone
    # audio upload). Only shown when it actually catches a spoofed voice:
    # UNCERTAIN is ~99% of genuine videos (see AUDIO_CONFIDENT_SPOOF_THRESHOLD
    # in main.py — REAL is never asserted automatically), so surfacing it
    # unconditionally would just be noise on almost every real video.
    if upload.audio_analysis and upload.audio_analysis["verdict"] == "SPOOF":
        a = upload.audio_analysis
        c.setFont("Courier-Bold", 9)
        c.setFillColor(INK)
        c.drawString(margin, y, "AUDIO TRACK ANALYSIS")
        y -= 7 * mm
        c.setFont("Courier", 9)
        c.setFillColor(VERDICT_COLORS.get(a["verdict"], INK))
        c.drawString(margin, y, f"{a['verdict']} ({a['confidence']:.1f}% confidence)")
        y -= 6 * mm
        bar_width = width - 2 * margin
        for key, pct in sorted((a.get("class_scores") or {}).items(), key=lambda kv: -kv[1]):
            c.setFont("Courier", 9)
            c.setFillColor(INK)
            c.drawString(margin, y, key.upper())
            c.drawRightString(width - margin, y, f"{pct:.1f}%")
            y -= 3.5 * mm
            c.setFillColor(TRACK)
            c.rect(margin, y - 3 * mm, bar_width, 3 * mm, fill=1, stroke=0)
            c.setFillColor(_class_score_color(key))
            c.rect(margin, y - 3 * mm, bar_width * min(pct, 100) / 100, 3 * mm, fill=1, stroke=0)
            y -= 8 * mm
        y -= 4 * mm

    # --- Explanation ---
    if upload.explanation:
        c.setFont("Courier-Bold", 9)
        c.setFillColor(INK)
        c.drawString(margin, y, "DETECTION REPORT")
        y -= 7 * mm
        c.setFont("Helvetica", 10)
        c.setFillColor(INK)
        line_height = 13
        for line in textwrap.wrap(upload.explanation, width=95):
            c.drawString(margin, y, line)
            y -= line_height
        y -= 6 * mm

    # --- Heatmap image ---
    if upload.heatmap_path and os.path.exists(upload.heatmap_path):
        with Image.open(upload.heatmap_path) as img:
            img_w_px, img_h_px = img.size
        display_w = width - 2 * margin
        display_h = display_w * img_h_px / img_w_px
        # Cap height so it never collides with the footer; shrink width to match.
        max_h = 80 * mm
        if display_h > max_h:
            display_h = max_h
            display_w = display_h * img_w_px / img_h_px

        if y - display_h < 30 * mm:
            c.showPage()
            y = height - margin

        c.setFont("Courier-Bold", 9)
        c.setFillColor(INK)
        c.drawString(margin, y, "GRAD-CAM HEATMAP")
        y -= 6 * mm
        c.drawImage(
            ImageReader(upload.heatmap_path), margin, y - display_h,
            width=display_w, height=display_h, preserveAspectRatio=True,
        )
        y -= display_h + 5 * mm
        c.setFont("Helvetica-Oblique", 8)
        c.setFillColor(DIM)
        c.drawString(margin, y, "Highlighted (warm-colored) regions show where the model focused most when making its decision.")

    # --- Footer ---
    c.setFont("Courier", 7)
    c.setFillColor(DIM)
    footer_lines = [
        "Generated by DeepGuard — verdict produced by a real trained model on this",
        "upload, not fabricated. Verify independently for high-stakes decisions.",
    ]
    c.drawString(margin, 18 * mm, footer_lines[0])
    c.drawString(margin, 15 * mm, footer_lines[1])

    c.showPage()
    c.save()
    return buf.getvalue()
