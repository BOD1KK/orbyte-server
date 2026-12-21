from pydantic_settings import BaseSettings, SettingsConfigDict
from loguru import logger
from pathlib import Path
BASE_DIR = Path(__file__).parent

class Settings(BaseSettings):
    # Server config
    host_addr: str = "0.0.0.0"
    host_port: int = 5000
    auth_token: str = "API_KEY"
    base_directory: str = "." # base work directory, defoult - .
    database_path: str = "main.db"
    logs_path: str = "logs/server.log"
    logs_size: str = "100 mb"
    logs_compression: str = "zip"

    # GTK
    gtk_bin_path: str = "custom_libs/bin"

    # ai service config
    ai_service_addr: str = "http://127.0.0.1:6011"
    ai_service_key: str = "API_KEY"
    ai_service_timeout: float = 2.0

    # hub configuration
    hub_addr: str = "192.168.0.82"
    hub_port: int = 8888
    hub_key: bytes = bytes([0xAB, 0xCD, 0xEF, 0x12])
    hub_polling_ms: float = 0.6
    hub_timeout_ms: int = 4000
    hub_ping_cmd: int = 0x01
    hub_rs485_cmd: int = 0x02
    hub_state_cmd: int = 0x03

    turn_face_trig: int = 0x01
    turn_open: int = 0x02
    turn_block: int = 0x03
    turn_id: int = 0x01
    turn_pass_success: int = 0x04
    turn_pass_not_complete: int = 0x05
    turn_poll: int = 0x00
    
    video_source: str = "rtsp://192.168.1.13:8554/live"

    

    # Настройки поведения Pydantic
    model_config = SettingsConfigDict(
        env_file=".env",          
        env_file_encoding="utf-8",
        env_prefix="APP_",# Префикс для переменных окружения тип APP_PORT=8080
        extra="ignore" # игнорир лишние поля окружене/файл
    )

# Создаем глобальный инстанс конфигурации
try:
    config = Settings()
    logger.success("Config successfully loaded via Pydantic!")
except Exception as e:
    logger.error(f"Error loading configuration: {e}")
    raise