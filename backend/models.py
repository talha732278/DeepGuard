from sqlalchemy import JSON, Boolean, Column, Integer, String, Float, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime
from database import Base

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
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
    uploaded_at = Column(DateTime, default=datetime.utcnow)
    user_feedback = Column(String, nullable=True)
    review_status = Column(String, default="auto_approved")
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_note = Column(String, nullable=True)
    owner = relationship("User", back_populates="uploads")