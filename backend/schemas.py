from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, Dict, List

USERNAME_PATTERN = r'^[A-Za-z0-9_]{3,32}$'

class UserCreate(BaseModel):
    email: str
    username: str = Field(pattern=USERNAME_PATTERN)
    password: str

class UserOut(BaseModel):
    id: int
    email: str
    username: str
    class Config:
        from_attributes = True

class VerifyEmailRequest(BaseModel):
    token: str

class ResendVerificationRequest(BaseModel):
    email: str

class ForgotPasswordRequest(BaseModel):
    email: str

class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str

class Token(BaseModel):
    access_token: str
    token_type: str

class UploadOut(BaseModel):
    id: int
    media_type: str
    detection_type: Optional[str] = None
    verdict: str
    confidence: Optional[float] = None
    class_scores: Optional[Dict[str, float]] = None
    heatmap_path: Optional[str] = None
    explanation: Optional[str] = None
    file_hash: Optional[str] = None
    filename: Optional[str] = None
    timeline: Optional[List[Dict]] = None
    file_metadata: Optional[Dict] = None
    provenance: Optional[Dict] = None
    analysis_meta: Optional[Dict] = None
    audio_analysis: Optional[Dict] = None
    # Parts of the result withheld because the account's plan doesn't include
    # them (see gating.py); empty for paid accounts.
    locked_sections: List[str] = []
    uploaded_at: datetime
    user_feedback: Optional[str] = None
    review_status: Optional[str] = None
    original_verdict: Optional[str] = None
    confirmed_at: Optional[datetime] = None
    class Config:
        from_attributes = True


class FactCheckOut(BaseModel):
    id: int
    upload_id: Optional[int] = None
    claim: str
    verdict: str
    explanation: Optional[str] = None
    sources: Optional[List[Dict]] = None
    created_at: datetime
    class Config:
        from_attributes = True

class ConfirmVerdictRequest(BaseModel):
    verdict: str

class DuplicateCheckRequest(BaseModel):
    file_hash: str
    media_type: str
    detection_type: Optional[str] = None

class DuplicateCheckResponse(BaseModel):
    is_duplicate: bool
    existing_upload_id: Optional[int] = None
    existing_verdict: Optional[str] = None
    existing_uploaded_at: Optional[datetime] = None

class GeolocationPoint(BaseModel):
    latitude: float
    longitude: float
    place_name: Optional[str] = None

class GeolocationCandidate(GeolocationPoint):
    probability: float

class GeolocationComparison(BaseModel):
    candidate_index: int
    image_source: str  # "street_view" | "satellite" | "unavailable"
    image_base64: Optional[str] = None

class GeolocationCheckOut(BaseModel):
    id: int
    exif: Optional[GeolocationPoint] = None
    visual_candidates: List[GeolocationCandidate] = []
    mismatch: bool = False
    mismatch_distance_km: Optional[float] = None
    created_at: datetime
    verification_verdict: Optional[str] = None
    verification_matched_index: Optional[int] = None
    verification_explanation: Optional[str] = None
    verification_comparisons: Optional[List[GeolocationComparison]] = None
    verified_at: Optional[datetime] = None
    class Config:
        from_attributes = True

class PublicVerificationOut(BaseModel):
    """Deliberately lean — this is what an unauthenticated stranger who
    scanned a QR code on a printed/forwarded report sees. Confirms a real
    DeepGuard analysis exists and restates its verdict/hash, but excludes
    anything that identifies the uploader (no user_id/email/username) or
    could be sensitive about the content itself (no file_metadata, which
    may carry GPS coordinates the uploader never intended to republish
    publicly) — the full report stays behind login, same as it always has.
    """
    case_id: str
    media_type: str
    detection_type: Optional[str] = None
    verdict: str
    confidence: Optional[float] = None
    uploaded_at: datetime
    file_hash: Optional[str] = None
    review_status: Optional[str] = None
    model_version: Optional[str] = None

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

class DailyActivity(BaseModel):
    date: str
    count: int

class DuplicateFile(BaseModel):
    file_hash: str
    count: int

class CheckoutRequest(BaseModel):
    kind: str                       # "subscription" | "topup"
    plan: Optional[str] = None
    interval: Optional[str] = None  # "month" | "year"
    pack: Optional[str] = None


class TeamCreate(BaseModel):
    name: str


class TeamInvite(BaseModel):
    email: str


class TeamAccept(BaseModel):
    token: str


class TeamMemberUpdate(BaseModel):
    monthly_cap: Optional[int] = None   # null = no limit; 0 = may not spend


class ChangePlanRequest(BaseModel):
    plan: str
    interval: str


class CheckoutOut(BaseModel):
    url: str


class CreditsOut(BaseModel):
    free: int
    plan_credits: int
    topup: int
    total: int
    costs: dict[str, int]
    plan: str = "free"
    features: List[str] = []
    team: Optional[dict] = None
    # What this person can actually spend now: the shared pool, further
    # limited by their personal monthly allowance if the owner set one.
    spendable: Optional[int] = None


class UserStatsOut(BaseModel):
    email: str
    username: str
    member_since: datetime
    total_scans: int
    images_checked: int
    videos_checked: int
    video_checks_by_type: Dict[str, int]
    verdict_breakdown: Dict[str, Dict[str, int]]
    uploads_with_exif: int
    uploads_with_c2pa: int
    self_confirmed_count: int
    average_confidence: Optional[float] = None
    format_breakdown: Dict[str, int]
    most_common_format: Optional[str] = None
    scans_over_time: List[DailyActivity]
    duplicate_files: List[DuplicateFile]
    fact_checks_total: int
    geolocations_total: int
    geolocation_mismatches: int
