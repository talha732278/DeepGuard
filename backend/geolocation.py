"""Geolocation: GeoCLIP (CLIP-style image->GPS model, MIT license) for a
visual location estimate, combined with EXIF GPS (already extracted by
main.py's extract_image_metadata) for the standalone Geolocation page.
geopy + Nominatim turn raw lat/lon into a human-readable place name — no
API key, but its 1 req/sec rate limit must be respected.

GeoCLIP always runs, even when EXIF GPS is already present — that's what
lets a mismatch between the claimed and visual location be detected at
all; an EXIF-only shortcut would never notice a swapped/faked EXIF tag.
"""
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
