import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from loguru import logger

BASE_DIR = Path(__file__).parent

class Settings(BaseSettings):
    # Server config
    service_host: str = "127.0.0.1"
    service_port: int = 6011
    auth_token: str = "API_KEY"
    logs_path: str = str(BASE_DIR / "service.log")
    logs_size: str = "100 mb"
    logs_compression: str = "zip"
    main_server_url: str = "http://127.0.0.1:5000"
    sync_interval_seconds: int = 600
    
    
    antispoof_model_path: str = str(BASE_DIR / "models/4_0_0_80x80_MiniFASNetV1SE.onnx")
    face_detect_model_path: str = str(BASE_DIR / "models/face_detection_yunet.onnx")
    embedder_model_path: str = str(BASE_DIR / "models/w600k_mbf.onnx")

    recognition_threshold: float = 0.4
    liveness_threshold: float = 0.5 
    top_k: int = 50
    score_threshold: float = 0.70
    nms_threshold: float = 0.3
    

    
    face_detect_model_confidence: float = 0.6
    ONNX_threads: int = 4

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="APP_",
        extra="ignore"
    )

try:
    config = Settings()
    logger.success("Config successfully loaded via Pydantic!")
except Exception as e:
    logger.error(f"Error loading configuration: {e}")
    raise