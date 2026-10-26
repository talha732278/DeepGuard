import os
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
        return os.path.basename(self.file_path) if self.file_path else None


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
