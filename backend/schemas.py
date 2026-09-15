from pydantic import BaseModel
from datetime import datetime
from typing import Optional, Dict, List

class UserCreate(BaseModel):
    email: str
    password: str

class UserOut(BaseModel):
    id: int
    email: str
    is_admin: bool = False
    class Config:
        from_attributes = True

class Token(BaseModel):
    access_token: str
    token_type: str

class UploadOut(BaseModel):
    id: int
    media_type: str
    detection_type: Optional[str] = None
    verdict: str
    confidence: float
    class_scores: Optional[Dict[str, float]] = None
    heatmap_path: Optional[str] = None
    explanation: Optional[str] = None
    file_hash: Optional[str] = None
    timeline: Optional[List[Dict]] = None
    file_metadata: Optional[Dict] = None
    uploaded_at: datetime
    user_feedback: Optional[str] = None
    review_status: Optional[str] = None
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    review_note: Optional[str] = None
    class Config:
        from_attributes = True

class AdminUploadOut(UploadOut):
    uploader_email: str

class ReviewDecisionRequest(BaseModel):
    decision: str  # "approved" or "rejected"
    note: Optional[str] = None

class ReviewDecisionOut(BaseModel):
    id: int
    review_status: str
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    review_note: Optional[str] = None
