import os, re
from sqlalchemy import JSON, Column, Integer, String, Float, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime
from database import Base

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    username = Column(String, unique=True, index=True, nullable=True)
    hashed_password = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)
    is_verified = Column(Boolean, default=False)
    verification_token_hash = Column(String, nullable=True)
    verification_token_expires = Column(DateTime, nullable=True)
    reset_token_hash = Column(String, nullable=True)
    reset_token_expires = Column(DateTime, nullable=True)
    stripe_customer_id = Column(String, nullable=True, index=True)
    uploads = relationship("Upload", back_populates="owner")

class Upload(Base):
    __tablename__ = "uploads"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    file_path = Column(String)
    media_type = Column(String)
    detection_type = Column(String, nullable=True)
    verdict = Column(String)
    confidence = Column(Float)
    class_scores = Column(JSON, nullable=True)
    heatmap_path = Column(String, nullable=True)
    explanation = Column(String, nullable=True)
    file_hash = Column(String, nullable=True)
    timeline = Column(JSON, nullable=True)
    file_metadata = Column(JSON, nullable=True)
    provenance = Column(JSON, nullable=True)
    # Properties of the ANALYSIS PROCESS itself (model_version, duration,
    # face_count, report_download_count) — deliberately kept separate from
    # file_metadata, which is properties of the uploaded FILE (EXIF/codec/
    # etc). One JSON column shared across all of these rather than four
    # separate ALTER TABLEs, matching this schema's existing convention.
    analysis_meta = Column(JSON, nullable=True)
    # Secondary voice-spoof signal from a video's extracted audio track
    # (None when the video has no audio track, or audio detection is
    # unavailable) — populated only for media_type == "video". Standalone
    # audio uploads (media_type == "audio") use verdict/confidence/
    # class_scores directly instead, same as image/video.
    audio_analysis = Column(JSON, nullable=True)
    uploaded_at = Column(DateTime, default=datetime.utcnow)
    user_feedback = Column(String, nullable=True)
    review_status = Column(String, default="auto_approved")
    original_verdict = Column(String, nullable=True)
    confirmed_at = Column(DateTime, nullable=True)
    owner = relationship("User", back_populates="uploads")

    @property
    def filename(self):
        """Derived from file_path, not a stored column — the original
        filename was always implicitly present (file_path = UPLOAD_DIR +
        file.filename), just never split out for the API to return."""
        if not self.file_path:
            return None
        # uploads are stored as u<12 hex>_<original name> (main._stored_name)
        return re.sub(r"^u[0-9a-f]{12}_", "", os.path.basename(self.file_path))


class FactCheck(Base):
    __tablename__ = "fact_checks"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    upload_id = Column(Integer, ForeignKey("uploads.id"), nullable=True)
    claim = Column(String)
    verdict = Column(String)
    explanation = Column(String, nullable=True)
    sources = Column(JSON, nullable=True)
    media_path = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class CreditTransaction(Base):
    """Append-only credit ledger — a user's balance is always the sum of
    their rows, never a mutable counter, so every credit ever granted or
    spent stays auditable (this is also what the Usage tab will list).
    `bucket` is "free" (signup grant), "plan" (subscription allotment) or
    "topup" (one-time packs); `group_id` ties a charge to its refund."""
    __tablename__ = "credit_transactions"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    bucket = Column(String)
    amount = Column(Integer)  # positive = grant/refund, negative = spend
    reason = Column(String)
    group_id = Column(String, nullable=True, index=True)
    # Who triggered a charge. Differs from user_id (whose balance paid) when
    # a team member spends from the workspace owner's pool.
    actor_user_id = Column(Integer, nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Subscription(Base):
    """One row per user (a user has at most one subscription), kept in sync
    from Stripe webhooks — Stripe is the source of truth, this is a local
    mirror so the app never has to call Stripe to render a page or check
    a balance."""
    __tablename__ = "subscriptions"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, index=True)
    plan = Column(String)               # key in plans.PLANS
    interval = Column(String)           # "month" | "year"
    status = Column(String)             # incomplete | active | past_due | canceled
    stripe_subscription_id = Column(String, unique=True, index=True, nullable=True)
    current_period_start = Column(DateTime, nullable=True)
    current_period_end = Column(DateTime, nullable=True)
    cancel_at_period_end = Column(Boolean, default=False)
    # Annual plans are paid once a year but credits arrive monthly: this is
    # when the next monthly allotment is due (None for monthly plans, which
    # get theirs from each month's paid invoice).
    next_credit_grant_at = Column(DateTime, nullable=True)
    # A downgrade is scheduled for the end of the paid period instead of
    # applied at once: the target plan waits here (and in a Stripe
    # subscription schedule) until the renewal invoice is paid.
    pending_plan = Column(String, nullable=True)
    pending_interval = Column(String, nullable=True)
    schedule_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class StripeEvent(Base):
    """Every Stripe webhook event id we've handled. Stripe retries and can
    deliver an event more than once, so the unique id is what makes
    handling idempotent (no double credit grants)."""
    __tablename__ = "stripe_events"
    id = Column(String, primary_key=True)
    event_type = Column(String)
    processed_at = Column(DateTime, default=datetime.utcnow)


class Payment(Base):
    """A successful charge, for the user's billing history. Only ever
    written from verified webhooks, never from client input."""
    __tablename__ = "payments"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    kind = Column(String)                # "subscription" | "topup"
    description = Column(String)
    amount_cents = Column(Integer)
    currency = Column(String, default="usd")
    stripe_ref = Column(String, unique=True, index=True)  # invoice id or checkout session id
    receipt_url = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class GeolocationCheck(Base):
    __tablename__ = "geolocation_checks"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    file_path = Column(String)
    exif_latitude = Column(Float, nullable=True)
    exif_longitude = Column(Float, nullable=True)
    exif_place_name = Column(String, nullable=True)
    visual_candidates = Column(JSON, nullable=True)
    mismatch = Column(Boolean, default=False)
    mismatch_distance_km = Column(Float, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    # Street View verification is a separate, explicitly-triggered, paid
    # second step (Google Maps Platform + one Claude vision call) — these
    # stay null until/unless the user clicks "Verify with Street View".
    verification_verdict = Column(String, nullable=True)
    verification_matched_index = Column(Integer, nullable=True)
    verification_explanation = Column(String, nullable=True)
    verification_comparisons = Column(JSON, nullable=True)
    verified_at = Column(DateTime, nullable=True)

    @property
    def exif(self):
        """Derived from the three flat exif_* columns, not stored directly
        — lets GeolocationCheckOut expose a nested {latitude, longitude,
        place_name} object (matching the /geolocate response shape) via
        plain from_attributes mapping, same trick as Upload.filename."""
        if self.exif_latitude is None or self.exif_longitude is None:
            return None
        return {
            "latitude": self.exif_latitude,
            "longitude": self.exif_longitude,
            "place_name": self.exif_place_name,
        }


class Organization(Base):
    """A Team workspace. Its credit pool is the owner's ledger."""
    __tablename__ = "organizations"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String)
    owner_id = Column(Integer, ForeignKey("users.id"), unique=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Membership(Base):
    """A person in a workspace. user_id is unique: one workspace per person."""
    __tablename__ = "memberships"
    id = Column(Integer, primary_key=True, index=True)
    org_id = Column(Integer, ForeignKey("organizations.id"), index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, index=True)
    role = Column(String, default="member")      # "admin" | "member"
    monthly_cap = Column(Integer, nullable=True)  # None = no limit
    created_at = Column(DateTime, default=datetime.utcnow)


class Invitation(Base):
    """Pending invite. Only a hash of the emailed token is stored."""
    __tablename__ = "invitations"
    id = Column(Integer, primary_key=True, index=True)
    org_id = Column(Integer, ForeignKey("organizations.id"), index=True)
    email = Column(String, index=True)
    role = Column(String, default="member")
    token_hash = Column(String, unique=True, index=True)
    invited_by = Column(Integer, ForeignKey("users.id"))
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime)
    accepted_at = Column(DateTime, nullable=True)
    revoked = Column(Boolean, default=False)
