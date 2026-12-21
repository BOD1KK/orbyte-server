import os
import platform
import time
import cv2
import threading
from loguru import logger

class CameraWorker:

    def __init__(self, source: int | str = 0):
        self.source = source
        self._running = False
        self._thread = None
        
        self._lock = threading.Lock()
        self._current_frame = None
        self._previous_frame = None
        
        self._is_online = False
        self._status_msg = "INIT"

    def _open_capture(self) -> cv2.VideoCapture:
        """Открывает камеру с оптимальными настройками под тип источника и ОС."""
        if isinstance(self.source, int) or (isinstance(self.source, str) and self.source.isdigit()):
            cam_idx = int(self.source)
            logger.info(f"Подключение к локальной/USB камере #{cam_idx}...")

            if platform.system() == "Windows":
                cap = cv2.VideoCapture(cam_idx, cv2.CAP_DSHOW)
            else:
                cap = cv2.VideoCapture(cam_idx, cv2.CAP_V4L2)

            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            return cap

        if isinstance(self.source, str) and self.source.startswith("/dev/video"):
            logger.info(f"Подключение к V4L2 устройству {self.source}...")
            cap = cv2.VideoCapture(self.source, cv2.CAP_V4L2)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            return cap

        logger.info(f"Подключение к сетевому потоку: {self.source}")
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
        cap = cv2.VideoCapture(str(self.source), cv2.CAP_FFMPEG)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def start(self):
        if not self._running:
            self._running = True
            self._thread = threading.Thread(target=self._update_loop, daemon=True)
            self._thread.start()

    def stop(self):
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _set_status(self, is_online: bool, msg: str):
        with self._lock:
            self._is_online = is_online
            self._status_msg = msg


    def _update_loop(self):
        cap = None
        while self._running:
            if cap is None or not cap.isOpened():
                self._set_status(False, "ПОДКЛЮЧЕНИЕ К КАМЕРЕ...")
                cap = self._open_capture()

                if not cap.isOpened():
                    logger.warning(f"Не удалось открыть камеру ({self.source}). Повтор через 3 сек...")
                    self._set_status(False, "КАМЕРА НЕДОСТУПНА")
                    cap.release()
                    cap = None
                    time.sleep(3)
                    continue

                logger.success(f"Видеопоток запущен ({self.source})")
                self._set_status(True, "КАМЕРА: LIVE")

            try:
                ret, frame = cap.read()
            except Exception as e:
                logger.error(f"Исключение при чтении кадра OpenCV: {e}")
                ret, frame = False, None

            if not ret or frame is None:
                logger.warning("Потерян сигнал с камеры. Переподключение...")
                self._set_status(False, "ПОТЕРЯ СИГНАЛА...")
                cap.release()
                cap = None
                time.sleep(1)
                continue

            with self._lock:
                self._previous_frame = self._current_frame
                self._current_frame = frame

        if cap is not None:
            cap.release()


    def get_latest_frame(self):
        with self._lock:
            if self._current_frame is not None:
                return True, self._current_frame.copy()
            return False, None

    def get_both_frames(self):
        with self._lock:
            curr = self._current_frame.copy() if self._current_frame is not None else None
            prev = self._previous_frame.copy() if self._previous_frame is not None else None
            return curr, prev

    def get_status(self):
        with self._lock:
            return self._is_online, self._status_msg