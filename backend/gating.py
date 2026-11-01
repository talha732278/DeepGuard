"""
Plan-based feature gating.

Free accounts get the verdict, confidence and short explanation of every
check. The supporting evidence (heatmaps, frame timeline, EXIF/video
metadata, C2PA, file fingerprint), the PDF report and the extra tools are
paid features. Locked data is REMOVED on the server before the response is
built, so the browser never has it -- the blurred panels in the UI are
placeholders, not a CSS mask over real data.

Access follows the account's CURRENT plan, checked each time a result is
read: upgrading unlocks results from before the upgrade, and cancelling
locks them again. Buying credits alone does not unlock anything.
"""
import copy
import functools
import hashlib
import hmac
import os
import time
from urllib.parse import quote

from fastapi import HTTPException

import auth
import models
import plans
import teams

# Statuses that still count as a paid plan. past_due keeps access while
# Stripe retries the card, instead of locking someone out over a failed
# payment the same day it happens.
ENTITLED_STATUSES = plans.ENTITLED_STATUSES

# Which parts of a result are locked, by KIND of check -- never by what the
# file happens to contain, so a free user can't tell from the wall whether
# their file has EXIF or C2PA data.
_ALL_DETAIL_SECTIONS = ["visual_evidence", "metadata", "provenance", "fingerprint"]
LOCKED_BY_MEDIA = {
    "image": _ALL_DETAIL_SECTIONS,
    "video": _ALL_DETAIL_SECTIONS,
    "audio": ["metadata", "fingerprint"],
}

FILE_URL_TTL_SECONDS = 2 * 60 * 60


def current_plan(db, user):
    # Members of a workspace with an active Team plan get Team's features.
    if teams.has_active_team(db, user):
        return "team"
    sub = db.query(models.Subscription).filter(models.Subscription.user_id == user.id).first()
    if sub and sub.status in ENTITLED_STATUSES and sub.plan in plans.PLANS:
        return sub.plan
    return "free"


def has_feature(db, user, feature):
    return feature in plans.features_for(current_plan(db, user))


def upgrade_message(feature):
    minimum = plans.MIN_PLAN_FOR.get(feature, "starter")
    label = plans.FEATURE_LABELS.get(feature, feature)
    return f"{label} is available on the {plans.PLANS[minimum]['name']} plan and above. Upgrade to continue."


def requires_feature(feature):
    """Endpoint decorator: refuse with 403 unless the account's plan
    includes `feature`. Apply ABOVE @billing.charges so a locked request is
    refused before any credit is touched."""
    def decorator(func_):
        @functools.wraps(func_)
        def wrapper(*args, **kwargs):
            if not has_feature(kwargs["db"], kwargs["current_user"], feature):
                raise HTTPException(status_code=403, detail=upgrade_message(feature))
            return func_(*args, **kwargs)
        return wrapper
    return decorator


# ---------- signed image URLs ----------
# Heatmaps and thumbnails used to sit in a public static folder at guessable
# addresses, which would let anyone skip the paywall by typing the URL.
# They are now served only through short-lived signed links that the server
# hands out to accounts that are allowed to see them.

def _sign(message):
    return hmac.new(auth.SECRET_KEY.encode(), message.encode(), hashlib.sha256).hexdigest()[:40]


def sign_file_url(path, ttl_seconds=FILE_URL_TTL_SECONDS, now=None):
    name = os.path.basename(str(path).replace("\\", "/"))
    expires = (int(time.time()) if now is None else now) + ttl_seconds
    return f"/files/{quote(name)}?exp={expires}&sig={_sign(f'{name}:{expires}')}"


def verify_file_signature(name, expires, signature):
    try:
        expires_at = int(expires)
    except (TypeError, ValueError):
        return False
    if expires_at < time.time():
        return False
    return hmac.compare_digest(_sign(f"{name}:{expires_at}"), str(signature))


# ---------- result shaping ----------

def _sign_people(meta, now):
    for person in meta.get("people") or []:
        if person.get("thumbnail_path"):
            person["thumbnail_path"] = sign_file_url(person["thumbnail_path"], now=now)


def _unlocked(data):
    # One timestamp for the whole response, so the main heatmap and its twin
    # in the timeline come out as the identical URL (the UI compares them to
    # decide which keyframe is the active one).
    now = int(time.time())
    if data.get("heatmap_path"):
        data["heatmap_path"] = sign_file_url(data["heatmap_path"], now=now)
    for entry in data.get("timeline") or []:
        if entry.get("heatmap_path"):
            entry["heatmap_path"] = sign_file_url(entry["heatmap_path"], now=now)
    if data.get("analysis_meta"):
        _sign_people(data["analysis_meta"], now)
    data["locked_sections"] = []
    return data


def _locked(data):
    sections = LOCKED_BY_MEDIA.get(data.get("media_type"), _ALL_DETAIL_SECTIONS)
    for field in ("heatmap_path", "timeline", "file_metadata", "provenance", "file_hash"):
        data[field] = None
    # Keep only what the basic view still needs: the model name, whether the
    # file looks heavily compressed (it drives a warning that affects how
    # much to trust the verdict) and each person's verdict, minus thumbnails.
    meta = data.get("analysis_meta") or {}
    kept = {}
    if "model_version" in meta:
        kept["model_version"] = meta["model_version"]
    if (meta.get("compression") or {}).get("heavily_compressed") is not None:
        kept["compression"] = {"heavily_compressed": meta["compression"]["heavily_compressed"]}
    if meta.get("people"):
        kept["people"] = [
            {k: v for k, v in person.items() if k != "thumbnail_path"} for person in meta["people"]
        ]
    data["analysis_meta"] = kept or None
    data["locked_sections"] = list(sections)
    return data


def shape_upload(data, unlocked):
    """Return a copy of an UploadOut dict, complete (with signed image
    URLs) for paid accounts and stripped to the basic result for free ones."""
    data = copy.deepcopy(data)
    return _unlocked(data) if unlocked else _locked(data)
