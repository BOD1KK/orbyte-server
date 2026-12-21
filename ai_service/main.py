import asyncio
import numpy as np
import cv2
import httpx
from fastapi import FastAPI, UploadFile, File, Request
from fastapi.responses import JSONResponse
from loguru import logger
from contextlib import asynccontextmanager
from PIL import Image, ImageOps
import io

from config_manager import config
from cv_pipeline import FastFacePipeline
from schemas import AnalyzeResponse, ExtractResponse

logger.add(config.logs_path, rotation=config.logs_size, compression=config.logs_compression)

pipeline = FastFacePipeline()
CURRENT_CACHE_TOKEN = "none"
http_client: httpx.AsyncClient | None = None


async def fetch_database():
    global CURRENT_CACHE_TOKEN
    if http_client is None:
        return

    logger.info("Запрашиваем актуальный слепок БД у главного сервера...")
    try:
        resp = await http_client.get(
            f"{config.main_server_url}/api/get-cache",
            headers={"API-KEY": config.auth_token}
        )
        if resp.status_code == 200:
            data = resp.json()
            users_list = data.get("u_data", [])
            qrs_list = data.get("qrs", [])
            new_token = str(data.get("token", "none"))

            await asyncio.to_thread(pipeline.update_database, users_list, qrs_list)
            CURRENT_CACHE_TOKEN = new_token

            logger.success(
                f"База обновлена в ОЗУ! Лиц: {len(users_list)}, QR-кодов: {len(qrs_list)}. Токен: {CURRENT_CACHE_TOKEN}"
            )
        else:
            logger.error(f"Главный сервер вернул HTTP {resp.status_code}")
    except Exception as e:
        logger.error(f"Ошибка синхронизации БД: {e}")


async def background_sync_worker():
    #Фоновый воркер сверки токена кэша с главным сервером
    while True:
        await asyncio.sleep(config.sync_interval_seconds)
        if http_client is None:
            continue
        try:
            resp = await http_client.post(
                f"{config.main_server_url}/api/get-cache-token",
                headers={"API-KEY": config.auth_token}
            )
            if resp.status_code == 200:
                remote_token = str(resp.json())
                if remote_token != CURRENT_CACHE_TOKEN:
                    logger.info("Обнаружено обновление БД на главном сервере. Синхронизация...")
                    await fetch_database()
        except Exception as e:
            logger.warning(f"Фоновая проверка токена не удалась: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global http_client
    http_client = httpx.AsyncClient(timeout=10.0)
    await fetch_database()
    sync_task = asyncio.create_task(background_sync_worker())
    yield
    sync_task.cancel()
    await http_client.aclose()


app = FastAPI(title="Orbyte Face AI Microservice", lifespan=lifespan)


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    if request.url.path == "/health":
        return await call_next(request)
    if request.headers.get("API-KEY") != config.auth_token:
        return JSONResponse(status_code=403, content={"detail": "Unauthorized"})
    return await call_next(request)


@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "users_loaded": len(pipeline.users_info),
        "qrs_loaded": len(pipeline.known_qrs),
        "cache_token": CURRENT_CACHE_TOKEN
    }


def _decode_image(file_bytes: bytes) -> np.ndarray | None:
    if not file_bytes:
        return None
    try:
        img = Image.open(io.BytesIO(file_bytes))
        
        img = ImageOps.exif_transpose(img)
        
        #Сжимаем фото (ограничиваем до 1024px по большей стороне)
        #спасет YuNet от тормозов и нормализует оценку размытия
        max_size = 1024
        if img.width > max_size or img.height > max_size:
            img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            
        # Конвертируем RGB-массив от Pillow в BGR-формат для OpenCV
        frame_bgr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        return frame_bgr
        
    except Exception as e:
        logger.error(f"Ошибка декодирования загруженного фото: {e}")
        return None


@app.post("/api/analyze", response_model=AnalyzeResponse)
async def analyze_face_endpoint(file: UploadFile = File(...)):
    file_bytes = await file.read()
    frame = await asyncio.to_thread(_decode_image, file_bytes)
    result = await asyncio.to_thread(pipeline.analyze_face, frame)
    return result


@app.post("/api/extract-embedding", response_model=ExtractResponse)
async def extract_embedding_endpoint(file: UploadFile = File(...)):
    file_bytes = await file.read()
    frame = await asyncio.to_thread(_decode_image, file_bytes)
    result = await asyncio.to_thread(pipeline.extract_embedding, frame)
    return result


@app.post("/api/force-update")
async def force_update():
    asyncio.create_task(fetch_database())
    return {"status": "updating_in_background"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=config.service_host, port=config.service_port)