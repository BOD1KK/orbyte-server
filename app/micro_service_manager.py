import requests
import numpy as np
from typing import Union, Tuple, Dict, Any
from config_manager import config
from loguru import logger

class AiServiceClient:
    def __init__(self, base_url: str = config.ai_service_addr, api_key: str = config.ai_service_key):
        self.base_url = base_url.rstrip('/')
        self.session = requests.Session()
        self.session.headers.update({"API-KEY": api_key})

    def _post_image(self, endpoint: str, image_data: Union[str, bytes]) -> requests.Response:
        """Внутренний метод для отправки запросов без дублирования кода."""
        url = f"{self.base_url}/{endpoint}"
        
        if isinstance(image_data, str):
            with open(image_data, "rb") as f:
                return self.session.post(url, files={"file": f}, timeout=5)
        
        return self.session.post(
            url, 
            files={"file": ("photo.jpg", image_data, "image/jpeg")}, 
            timeout=5
        )

    def extract_embedding(self, image_data: Union[str, bytes]) -> Tuple[bool, Union[np.ndarray, str]]:
        try:
            resp = self._post_image("api/extract-embedding", image_data)
            resp.raise_for_status()
            data = resp.json()
            
            if data.get("status") is True:
                return True, np.array(data["embedding"], dtype=np.float32)
            
            return False, data.get("message", "Неизвестная ошибка ИИ")

        except requests.RequestException as e:
            return False, f"Ошибка сети/ИИ: {str(e)}"

    def analyze_frame(self, image_bytes: bytes) -> Tuple[bool, Dict[str, Any]]:
        try:
            resp = self._post_image("api/analyze", image_bytes)
            resp.raise_for_status()
            data = resp.json()
            
            if data.get("status") is "True" or data.get("status") is True:
                return True, data
            return False, data

        except requests.RequestException as e:
            return False, {"message": f"Ошибка сети: {str(e)}"}
    def upd_service_db(self):
        requests.post(f"{config.ai_service_addr}/api/force-update", headers={"API-KEY": config.ai_service_key}, timeout=config.ai_service_timeout)
        return  

ai_client = AiServiceClient()