"""Geolocation: GeoCLIP (CLIP-style image->GPS model, MIT license) for a
visual location estimate, combined with EXIF GPS (already extracted by
main.py's extract_image_metadata) for the standalone Geolocation page.
geopy + Nominatim turn raw lat/lon into a human-readable place name — no
API key, but its 1 req/sec rate limit must be respected.

GeoCLIP always runs, even when EXIF GPS is already present — that's what
lets a mismatch between the claimed and visual location be detected at
all; an EXIF-only shortcut would never notice a swapped/faked EXIF tag.

Street View verification (verify_candidates_with_claude) is a separate,
explicitly-triggered, paid second step: real Street View/satellite photos
at GeoCLIP's own top candidates, visually compared against the uploaded
photo by Claude's vision, rather than trusting GeoCLIP's blind nearest-
neighbor guess alone. Real Google Maps Platform pricing (verified against
developers.google.com/maps/billing-and-pricing/pricing, not guessed):
Street View Static images $7/1,000 after a 10,000/month free quota,
satellite (Maps Static) images $2/1,000 after the same free quota, and the
Street View metadata/coverage check is free and unlimited — checked first
so a location with no Street View coverage falls back to satellite instead
of silently paying for a blank/placeholder image.
"""
import base64
import io
import json
import os
from urllib import request as urllib_request, parse as urllib_parse

from PIL import Image
from geopy.distance import geodesic
from geopy.extra.rate_limiter import RateLimiter
from geopy.geocoders import Nominatim

GEOCLIP_TOP_K = 5
# Beyond this, "EXIF says X but the photo visually looks like Y" is worth
# flagging to the user — chosen well above GeoCLIP's own city-level (25km)
# uncertainty so ordinary model imprecision doesn't trigger false mismatches.
MISMATCH_THRESHOLD_KM = 200


def _load_geoclip_model():
    try:
        from geoclip import GeoCLIP
        return GeoCLIP()
    except Exception as e:
        print(f"WARNING: GeoCLIP model could not be loaded — geolocation will be unavailable. ({e})")
        return None


geoclip_model = _load_geoclip_model()

_geolocator = Nominatim(user_agent="deepguard-fyp")
_rate_limited_reverse = RateLimiter(_geolocator.reverse, min_delay_seconds=1)


def reverse_geocode(lat: float, lon: float) -> str | None:
    """Turns raw coordinates into a human-readable place name via
    Nominatim (OpenStreetMap's free reverse-geocoding service). Best-effort:
    any network/parsing failure degrades to None rather than raising, since
    the raw coordinates are still useful on their own."""
    try:
        location = _rate_limited_reverse(f"{lat}, {lon}", language="en", exactly_one=True, timeout=10)
    except Exception as e:
        print(f"WARNING: reverse geocoding failed: {e}")
        return None
    return location.address if location else None


def analyze_geolocation(image_path: str, exif_gps: dict | None = None) -> dict:
    """Combines EXIF GPS (if present) with GeoCLIP's top-k visual GPS
    estimate, flagging a mismatch when both exist and disagree by more
    than MISMATCH_THRESHOLD_KM. Never raises: a missing/unavailable
    GeoCLIP model or a reverse-geocoding failure degrades to an honest
    partial result rather than a 500."""
    exif_result = None
    if exif_gps and exif_gps.get("gps_latitude") is not None and exif_gps.get("gps_longitude") is not None:
        lat, lon = exif_gps["gps_latitude"], exif_gps["gps_longitude"]
        exif_result = {"latitude": lat, "longitude": lon, "place_name": reverse_geocode(lat, lon)}

    visual_candidates = []
    if geoclip_model is not None:
        try:
            top_pred_gps, top_pred_prob = geoclip_model.predict(image_path, top_k=GEOCLIP_TOP_K)
        except Exception as e:
            print(f"WARNING: GeoCLIP inference failed: {e}")
            top_pred_gps, top_pred_prob = None, None
        if top_pred_gps is not None:
            for (lat, lon), prob in zip(top_pred_gps.tolist(), top_pred_prob.tolist()):
                visual_candidates.append({
                    "latitude": round(lat, 6),
                    "longitude": round(lon, 6),
                    "probability": round(prob, 4),
                    "place_name": reverse_geocode(lat, lon),
                })

    mismatch = False
    mismatch_distance_km = None
    if exif_result and visual_candidates:
        top_visual = visual_candidates[0]
        distance_km = geodesic(
            (exif_result["latitude"], exif_result["longitude"]),
            (top_visual["latitude"], top_visual["longitude"]),
        ).km
        mismatch_distance_km = round(distance_km, 1)
        mismatch = distance_km > MISMATCH_THRESHOLD_KM

    return {
        "exif": exif_result,
        "visual_candidates": visual_candidates,
        "mismatch": mismatch,
        "mismatch_distance_km": mismatch_distance_km,
    }


GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

STREETVIEW_METADATA_URL = "https://maps.googleapis.com/maps/api/streetview/metadata"
STREETVIEW_IMAGE_URL = "https://maps.googleapis.com/maps/api/streetview"
STATICMAP_URL = "https://maps.googleapis.com/maps/api/staticmap"
MAX_VERIFY_CANDIDATES = 3  # cost control — see the module docstring for the real per-image pricing


def _street_view_covers(lat: float, lon: float) -> bool:
    """Free, unlimited metadata check — confirms a real Street View
    panorama exists near this point before anything pays to fetch the
    actual image. Degrades to False (falls back to satellite) on any
    failure rather than raising."""
    query = urllib_parse.urlencode({"location": f"{lat},{lon}", "key": GOOGLE_MAPS_API_KEY})
    try:
        with urllib_request.urlopen(f"{STREETVIEW_METADATA_URL}?{query}", timeout=10) as resp:
            data = json.loads(resp.read())
    except (OSError, ValueError) as e:
        print(f"WARNING: Street View metadata check failed: {e}")
        return False
    return data.get("status") == "OK"


def _fetch_image(url: str, params: dict) -> bytes | None:
    """Shared GET-and-return-raw-bytes helper for the two paid Google Maps
    image endpoints. Never raises: any failure (including a non-image
    error response) degrades to None, so one bad fetch just drops that
    candidate from the comparison instead of failing the whole request."""
    query = urllib_parse.urlencode(params)
    try:
        with urllib_request.urlopen(f"{url}?{query}", timeout=10) as resp:
            return resp.read()
    except OSError as e:
        print(f"WARNING: image fetch from {url} failed: {e}")
        return None


def _fetch_street_view_image(lat: float, lon: float) -> bytes | None:
    return _fetch_image(STREETVIEW_IMAGE_URL, {
        "size": "640x400", "location": f"{lat},{lon}", "key": GOOGLE_MAPS_API_KEY,
    })


def _fetch_satellite_image(lat: float, lon: float) -> bytes | None:
    return _fetch_image(STATICMAP_URL, {
        "center": f"{lat},{lon}", "zoom": "18", "size": "640x400",
        "maptype": "satellite", "key": GOOGLE_MAPS_API_KEY,
    })


def _image_bytes_to_b64_jpeg(raw: bytes) -> str:
    """Normalizes through PIL so the declared media_type always matches
    the actual bytes, same reasoning as fact_check.py's image handling."""
    with Image.open(io.BytesIO(raw)) as img:
        img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return base64.standard_b64encode(buf.getvalue()).decode("utf-8")


def _get_anthropic_client():
    """Thin, monkeypatchable seam — mirrors fact_check.py's own seam so
    tests replace this instead of the whole anthropic module."""
    import anthropic
    return anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


CLAUDE_MODEL = "claude-haiku-4-5"

VERIFY_LOCATION_TOOL = {
    "name": "report_location_verification",
    "description": (
        "Report whether any of the provided comparison images (real Street View or satellite "
        "photos at candidate coordinates) visually match the originally uploaded photo. Apply "
        "real geolocation-verification standards, not a casual visual impression: MATCH requires "
        "at least two independent, specific, corroborating details (e.g. a building's distinctive "
        "shape AND a legible sign, not 'similar architecture'); a single generic resemblance is "
        "never enough. Many places share generic features — common chain-store architecture, "
        "similar vegetation, typical road markings, repeated building styles — that can look alike "
        "without being the same location ('urban twins'); a confident wrong MATCH is worse than an "
        "honest UNCERTAIN."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "verdict": {"type": "string", "enum": ["MATCH", "NO_MATCH", "UNCERTAIN"]},
            "matched_candidate_index": {
                "type": "integer",
                "description": "0-based index into the candidates list of the one that matches, or -1 if verdict is not MATCH.",
            },
            "explanation": {
                "type": "string",
                "description": (
                    "One or two sentences. For MATCH, name the at least two specific corroborating "
                    "details that align (never a single generic resemblance). For NO_MATCH or "
                    "UNCERTAIN, say what's missing, inconsistent, or why the evidence is too thin/"
                    "generic to be confident."
                ),
            },
        },
        "required": ["verdict", "matched_candidate_index", "explanation"],
        "additionalProperties": False,
    },
    "strict": True,
}

_VERIFY_UNAVAILABLE_FALLBACK = {"verdict": "UNCERTAIN", "matched_candidate_index": None, "explanation": None}


def verify_candidates_with_claude(original_image_path: str, candidates: list[dict]) -> dict:
    """Fetches real Street View/satellite imagery at up to the top
    MAX_VERIFY_CANDIDATES GeoCLIP candidates and asks Claude's vision to
    visually compare them against the originally uploaded photo. Never
    raises: a missing API key or any request/model failure degrades to an
    honest UNCERTAIN with an explanation, matching fact_check.py's
    established degrade-gracefully pattern for this app's other external-
    API feature."""
    if not GOOGLE_MAPS_API_KEY or not ANTHROPIC_API_KEY:
        missing = "GOOGLE_MAPS_API_KEY/ANTHROPIC_API_KEY"
        print(f"DEV MODE: {missing} not set — would have verified {len(candidates)} candidate(s) via Street View.")
        return {**_VERIFY_UNAVAILABLE_FALLBACK, "explanation": "DEV MODE: Street View verification is not configured.", "comparisons": []}

    comparisons = []
    for i, candidate in enumerate(candidates[:MAX_VERIFY_CANDIDATES]):
        lat, lon = candidate["latitude"], candidate["longitude"]
        if _street_view_covers(lat, lon):
            image_source, raw = "street_view", _fetch_street_view_image(lat, lon)
        else:
            image_source, raw = "satellite", _fetch_satellite_image(lat, lon)
        if raw is None:
            comparisons.append({"candidate_index": i, "image_source": "unavailable", "image_base64": None})
        else:
            comparisons.append({"candidate_index": i, "image_source": image_source, "image_base64": _image_bytes_to_b64_jpeg(raw)})

    content = []
    try:
        with Image.open(original_image_path) as img:
            img = img.convert("RGB")
            if max(img.size) > 1568:
                img.thumbnail((1568, 1568))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85)
            original_b64 = base64.standard_b64encode(buf.getvalue()).decode("utf-8")
        content.append({"type": "text", "text": "Original uploaded photo:"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": original_b64}})
    except Exception as e:
        print(f"WARNING: could not load the original image for verification: {e}")
        return {**_VERIFY_UNAVAILABLE_FALLBACK, "explanation": "The original photo could not be re-read for verification.", "comparisons": comparisons}

    for c in comparisons:
        label = f"Candidate {c['candidate_index']}: "
        if c["image_base64"] is None:
            content.append({"type": "text", "text": label + "no imagery available at this location."})
        else:
            content.append({"type": "text", "text": label + ("a real Street View photo" if c["image_source"] == "street_view" else "a real satellite photo")})
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": c["image_base64"]}})

    content.append({
        "type": "text",
        "text": (
            "Compare the original photo against each candidate carefully, looking for specific, "
            "independent details — not an overall impression of similarity. Only report MATCH when "
            "at least two such details corroborate each other (e.g. a building's shape AND a "
            "legible sign, not just \"similar architecture\"). Watch for 'urban twins': generic "
            "chain-store fronts, common building styles, typical vegetation, or standard road "
            "markings can make unrelated places look alike. When the evidence is thin, generic, or "
            "based on a single feature, report UNCERTAIN rather than MATCH. Based only on these "
            "images, call report_location_verification with your verdict."
        ),
    })

    try:
        client = _get_anthropic_client()
        response = client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=512,
            tools=[VERIFY_LOCATION_TOOL],
            tool_choice={"type": "tool", "name": "report_location_verification"},
            messages=[{"role": "user", "content": content}],
        )
    except Exception as e:
        print(f"WARNING: Street View verification Claude call failed: {e}")
        return {**_VERIFY_UNAVAILABLE_FALLBACK, "explanation": "The verification could not be completed. Please try again.", "comparisons": comparisons}

    for block in response.content:
        if block.type == "tool_use":
            verdict = block.input["verdict"]
            matched_index = block.input["matched_candidate_index"]
            return {
                "verdict": verdict,
                "matched_candidate_index": matched_index if verdict == "MATCH" and matched_index is not None and matched_index >= 0 else None,
                "explanation": block.input["explanation"],
                "comparisons": comparisons,
            }
    return {**_VERIFY_UNAVAILABLE_FALLBACK, "explanation": "The verification could not be completed. Please try again.", "comparisons": comparisons}
