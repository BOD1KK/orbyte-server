from pydantic import BaseModel, Field
from typing import Optional, List
from enum import Enum

class RecognitionStatus(str, Enum):
    SUCCESS = "success"
    SUCCESS_QR = "success_qr"
    NO_FACE = "no_face"
    MULTIPLE_FACES = "multiple_faces"
    FACE_TOO_SMALL = "face_too_small"
    BLURRY_FACE = "blurry_face"
    SPOOF_DETECTED = "spoof_detected"
    UNKNOWN_PERSON = "unknown_person"
    EMPTY_DATABASE = "empty_database"
    INVALID_QR = "invalid_qr_token"
    INVALID_IMAGE = "invalid_image"

class UserProfile(BaseModel):
    id: int
    name: str
    role: str
    group: Optional[str] = None
    course: Optional[str] = None
    note: Optional[str] = None

class AnalyzeResponse(BaseModel):
    status: bool
    message: RecognitionStatus
    user: Optional[UserProfile] = None
    liveness_score: Optional[float] = None
    distance: Optional[float] = None
    confidence: Optional[float] = None
    timing_ms: float

class ExtractResponse(BaseModel):
    status: bool
    message: RecognitionStatus
    embedding: Optional[List[float]] = None
    quality_score: Optional[float] = None
    timing_ms: float