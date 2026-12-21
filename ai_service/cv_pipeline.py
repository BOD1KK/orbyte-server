import cv2
import numpy as np
import onnxruntime as ort
import threading
import time
from typing import Optional, Tuple, Dict, Any, List
from loguru import logger
from config_manager import config
from schemas import RecognitionStatus

# Эталонные 5 точек лица для ArcFace / MobileFaceNet (112x112)
ARCFACE_REF_LANDMARKS = np.array([
    [38.2946, 51.6963],  # Правый глаз
    [73.5318, 51.5014],  # Левый глаз
    [56.0252, 71.7366],  # Кончик носа
    [41.5493, 92.3655],  # Правый уголок рта
    [70.7299, 92.2041]   # Левый уголок рта
], dtype=np.float32)


class FastFacePipeline:
    def __init__(self):
        # детектор лиц YuNet (OpenCV Zoo)
        self.detector = cv2.FaceDetectorYN.create(
            model=config.face_detect_model_path,
            config="",
            input_size=(320, 320),
            score_threshold=config.score_threshold,
            nms_threshold=config.nms_threshold,
            top_k=config.top_k,
            backend_id=cv2.dnn.DNN_BACKEND_OPENCV,
            target_id=cv2.dnn.DNN_TARGET_CPU
        )
        # Отдельный локальный lock для YuNet, так как  мутирует состояние детектора
        self._detector_lock = threading.Lock()

        #Настройка ONNX Runtime (оптимизация графа и потоков CPU)
        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = config.ONNX_threads
        sess_opts.inter_op_num_threads = 1
        sess_opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        providers = ["CPUExecutionProvider"]

        self.antispoof_sess = ort.InferenceSession(
            config.antispoof_model_path, sess_opts, providers=providers
        )
        self.embedder_sess = ort.InferenceSession(
            config.embedder_model_path, sess_opts, providers=providers
        )

        self.antispoof_input = self.antispoof_sess.get_inputs()[0].name
        self.embedder_input = self.embedder_sess.get_inputs()[0].name

        self.qr_detector = cv2.QRCodeDetector()

        # Состояние базы в памяти
        self._db_lock = threading.Lock()
        self.users_info: List[Dict[str, Any]] = []
        self.known_matrix: Optional[np.ndarray] = None
        self.known_qrs: Dict[str, Dict[str, Any]] = {}

        # Прогрев нейросетей при старте
        self._warmup()

    def _warmup(self):
        dummy_spoof = np.zeros((1, 3, 80, 80), dtype=np.float32)
        dummy_emb = np.zeros((1, 3, 112, 112), dtype=np.float32)
        self.antispoof_sess.run(None, {self.antispoof_input: dummy_spoof})
        self.embedder_sess.run(None, {self.embedder_input: dummy_emb})
        logger.info("ONNX модели прогреты и готовы к работе.")

    def update_database(self, users_data: List[Dict[str, Any]], qrs_data: List[Dict[str, Any]]):
        raw_embeddings = []
        new_users_info = []

        for u in users_data:
            emb_raw = u.get("embedding")
            if not emb_raw or len(emb_raw) != 512:
                continue

            emb = np.asarray(emb_raw, dtype=np.float32)
            norm = np.linalg.norm(emb)
            if norm < 1e-6:
                continue

            raw_embeddings.append(emb / norm)
            user_meta = {k: v for k, v in u.items() if k != "embedding"}
            new_users_info.append(user_meta)

        if raw_embeddings:
            normalized_matrix = np.vstack(raw_embeddings).astype(np.float32)
        else:
            normalized_matrix = None

        new_qrs = {
            qr["token"]: {"id": qr["id"], "role": qr["role"]}
            for qr in qrs_data if "token" in qr
        }

        # Атомарная подмена ссылок
        with self._db_lock:
            self.known_matrix = normalized_matrix
            self.users_info = new_users_info
            self.known_qrs = new_qrs

    def _detect_faces(self, frame_bgr: np.ndarray) -> Optional[np.ndarray]:
        h, w = frame_bgr.shape[:2]
        with self._detector_lock:
            self.detector.setInputSize((w, h))
            _, faces = self.detector.detect(frame_bgr)
        return faces

    @staticmethod
    def _align_face(frame_bgr: np.ndarray, face_row: np.ndarray) -> np.ndarray:
        #Каноническое аффинное выравнивание лица по 5 ключевым точкам YuNet.
        landmarks = face_row[4:14].reshape((5, 2)).astype(np.float32)
        M, _ = cv2.estimateAffinePartial2D(
            landmarks, ARCFACE_REF_LANDMARKS, method=cv2.LMEDS
        )
        if M is None:
            # Fallback на обычный кроп, если матрица вырождена
            x, y, bw, bh = face_row[:4].astype(int)
            h, w = frame_bgr.shape[:2]
            crop = frame_bgr[max(0, y):min(h, y + bh), max(0, x):min(w, x + bw)]
            return cv2.resize(crop, (112, 112), interpolation=cv2.INTER_LINEAR)

        aligned = cv2.warpAffine(
            frame_bgr, M, (112, 112),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE
        )
        return aligned

    @staticmethod
    def _crop_for_antispoof(frame_bgr: np.ndarray, box: np.ndarray, scale: float = 2.7) -> np.ndarray:
        h, w = frame_bgr.shape[:2]
        x, y, bw, bh = box[:4]
        cx, cy = x + bw / 2.0, y + bh / 2.0

        side = max(bw, bh) * scale
        half = side / 2.0

        x1, y1 = int(round(cx - half)), int(round(cy - half))
        x2, y2 = int(round(cx + half)), int(round(cy + half))

        pad_left = max(0, -x1)
        pad_top = max(0, -y1)
        pad_right = max(0, x2 - w)
        pad_bottom = max(0, y2 - h)

        crop = frame_bgr[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
        if any((pad_left, pad_top, pad_right, pad_bottom)):
            crop = cv2.copyMakeBorder(
                crop, pad_top, pad_bottom, pad_left, pad_right, cv2.BORDER_REFLECT_101
            )

        return cv2.resize(crop, (80, 80), interpolation=cv2.INTER_LINEAR)

    @staticmethod
    def _check_quality(frame_bgr: np.ndarray, face_row: np.ndarray) -> Tuple[bool, RecognitionStatus, float]:
        #Быстрые проверки качества: размер бокса и резкость
        x, y, bw, bh = face_row[:4].astype(int)
        if bw < 60 or bh < 60:
            return False, RecognitionStatus.FACE_TOO_SMALL, 0.0

        h, w = frame_bgr.shape[:2]
        face_roi = frame_bgr[max(0, y):min(h, y + bh), max(0, x):min(w, x + bw)]
        if face_roi.size == 0:
            return False, RecognitionStatus.NO_FACE, 0.0

        gray = cv2.cvtColor(face_roi, cv2.COLOR_BGR2GRAY)
        blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())

        # Порог 45.0 отсекает сильный смаз в движении
        if blur_score < 45.0:
            return False, RecognitionStatus.BLURRY_FACE, blur_score

        return True, RecognitionStatus.SUCCESS, blur_score

    def _get_embedding_vector(self, aligned_bgr: np.ndarray) -> np.ndarray:
        face_rgb = cv2.cvtColor(aligned_bgr, cv2.COLOR_BGR2RGB)
        blob = ((face_rgb.astype(np.float32) - 127.5) / 128.0).transpose(2, 0, 1)[np.newaxis, ...]
        emb = self.embedder_sess.run(None, {self.embedder_input: blob})[0][0]
        return emb / (np.linalg.norm(emb) + 1e-10)

    def _check_liveness(self, frame_bgr: np.ndarray, box: np.ndarray) -> float:
        spoof_crop = self._crop_for_antispoof(frame_bgr, box, scale=2.7)
        spoof_blob = spoof_crop.transpose(2, 0, 1)[np.newaxis, ...].astype(np.float32)
        logits = self.antispoof_sess.run(None, {self.antispoof_input: spoof_blob})[0][0]
        
        exp_logits = np.exp(logits - np.max(logits))
        probs = exp_logits / np.sum(exp_logits)
        return float(probs[1])

    def analyze_face(self, frame_bgr: np.ndarray) -> Dict[str, Any]:
        t0 = time.perf_counter()
        if frame_bgr is None or frame_bgr.size == 0:
            return {"status": False, "message": RecognitionStatus.INVALID_IMAGE, "timing_ms": 0.0}

        # проверка qr для входа по qr
        qr_data, _, _ = self.qr_detector.detectAndDecode(frame_bgr)
        if qr_data:
            with self._db_lock:
                matched_qr = self.known_qrs.get(qr_data)
                user_profile = next(
                    (u for u in self.users_info if u["id"] == matched_qr["id"]), None
                ) if matched_qr else None

            ms = round((time.perf_counter() - t0) * 1000, 2)
            if matched_qr:
                if not user_profile:
                    user_profile = {"id": matched_qr["id"], "role": matched_qr["role"], "name": "Пропуск QR"}
                return {
                    "status": True,
                    "message": RecognitionStatus.SUCCESS_QR,
                    "user": user_profile,
                    "distance": 0.0,
                    "liveness_score": 1.0,
                    "confidence": 1.0,
                    "timing_ms": ms
                }
            return {"status": False, "message": RecognitionStatus.INVALID_QR, "timing_ms": ms}

        # детекция лиц
        faces = self._detect_faces(frame_bgr)
        if faces is None or len(faces) == 0:
            return {
                "status": False,
                "message": RecognitionStatus.NO_FACE,
                "timing_ms": round((time.perf_counter() - t0) * 1000, 2)
            }

        #аыбираем самое крупное (ближайшее к камере) лицо по площади бокса
        main_face = max(faces, key=lambda f: f[2] * f[3])

        #проверка качества кадра
        is_ok, q_msg, _ = self._check_quality(frame_bgr, main_face)
        if not is_ok:
            return {
                "status": False,
                "message": q_msg,
                "timing_ms": round((time.perf_counter() - t0) * 1000, 2)
            }

        #антиспуфинг
        liveness_score = self._check_liveness(frame_bgr, main_face[:4])
        if liveness_score < config.liveness_threshold:
            return {
                "status": False,
                "message": RecognitionStatus.SPOOF_DETECTED,
                "liveness_score": round(liveness_score, 4),
                "timing_ms": round((time.perf_counter() - t0) * 1000, 2)
            }

        # выравнивание и извлечение эмбеддинга
        aligned_face = self._align_face(frame_bgr, main_face)
        emb = self._get_embedding_vector(aligned_face)

        # векторный поиск в озу
        with self._db_lock:
            matrix = self.known_matrix
            users = self.users_info

        if matrix is None or len(users) == 0:
            return {
                "status": False,
                "message": RecognitionStatus.EMPTY_DATABASE,
                "timing_ms": round((time.perf_counter() - t0) * 1000, 2)
            }

        similarities = np.dot(matrix, emb)
        best_idx = int(np.argmax(similarities))
        best_sim = float(similarities[best_idx])
        best_dist = 1.0 - best_sim
        matched_user = users[best_idx]

        total_ms = round((time.perf_counter() - t0) * 1000, 2)

        if best_dist < config.recognition_threshold:
            return {
                "status": True,
                "message": RecognitionStatus.SUCCESS,
                "user": matched_user,
                "liveness_score": round(liveness_score, 4),
                "distance": round(best_dist, 4),
                "confidence": round(best_sim, 4),
                "timing_ms": total_ms
            }

        return {
            "status": False,
            "message": RecognitionStatus.UNKNOWN_PERSON,
            "liveness_score": round(liveness_score, 4),
            "distance": round(best_dist, 4),
            "confidence": round(best_sim, 4),
            "timing_ms": total_ms
        }

    def extract_embedding(self, frame_bgr: np.ndarray) -> Dict[str, Any]:
        t0 = time.perf_counter()
        if frame_bgr is None or frame_bgr.size == 0:
            return {"status": False, "message": RecognitionStatus.INVALID_IMAGE, "timing_ms": 0.0}

        faces = self._detect_faces(frame_bgr)
        if faces is None or len(faces) == 0:
            return {"status": False, "message": RecognitionStatus.NO_FACE, "timing_ms": round((time.perf_counter() - t0) * 1000, 2)}
        if len(faces) > 1:
            return {"status": False, "message": RecognitionStatus.MULTIPLE_FACES, "timing_ms": round((time.perf_counter() - t0) * 1000, 2)}

        face = faces[0]
        is_ok, q_msg, blur_score = self._check_quality(frame_bgr, face)
        if not is_ok:
            return {"status": False, "message": q_msg, "timing_ms": round((time.perf_counter() - t0) * 1000, 2)}

        aligned_face = self._align_face(frame_bgr, face)
        emb = self._get_embedding_vector(aligned_face)

        return {
            "status": True,
            "message": RecognitionStatus.SUCCESS,
            "embedding": emb.tolist(),
            "quality_score": round(blur_score, 2),
            "timing_ms": round((time.perf_counter() - t0) * 1000, 2)
        }