from pydantic import BaseModel
from datetime import datetime
from typing import Optional, Dict, List

class UserCreate(BaseModel):
    email: str
    password: str

class UserOut(BaseModel):
    id: int
    email: str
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
    provenance: Optional[Dict] = None
    uploaded_at: datetime
    user_feedback: Optional[str] = None
    review_status: Optional[str] = None
    original_verdict: Optional[str] = None
    confirmed_at: Optional[datetime] = None
    class Config:
        from_attributes = True

class ConfirmVerdictRequest(BaseModel):
    verdict: str
