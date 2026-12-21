<div align="center">

<!-- Переключатель языка -->
<p align="right">
  <a href="README.md">English</a> | <strong>Русский</strong>
</p>


<img src="docs/assets/banner.png" alt="Баннер системы Orbyte" width="100%" />

# ORBYTE SERVER

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Flask](https://img.shields.io/badge/Core_Web-Flask_%2B_SocketIO-000000?style=for-the-badge&logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![ONNX Runtime](https://img.shields.io/badge/Inference-ONNX_Runtime-005CED?style=for-the-badge&logo=onnx&logoColor=white)](https://onnxruntime.ai/)

 [Архитектура](#-архитектура-системы) • [AI-конвейер](#-конвейер-компьютерного-зрения-и-антиспуфинга) • [Быстрый старт](#-быстрый-старт) • [Части проекта](#части-проекта) • [Лицензия](#-лицензия-и-веса-нейросетей)
 
</div>

---

> **Orbyte Server** — это центральный, самохостируемый сервер, который является ядром системы, а также включает в себя микросервис распознавания лиц. Он объединяет распознавание лиц, обработку запросов API от клиентов и веб-панели управления, а также оркестрацию аппаратных шлюзов.

### Обзор администратора UI

---

<div align="center">
  <sub><em>Этот гиф файл весит много (~16MB). Пожалуйства подождите его загрузки.</em></sub>
  <img src="docs/assets/demo.gif" alt="web interface overview" width="90%" />
  <br />
</div>

### Обзор UI ученика
---

<p align="center">
  <img src="docs/assets/mobile-web-app5.png" width="30%" alt="Mobile UI 1" style="display: inline-block; margin: 0 1%; border-radius: 8px;" />
  <img src="docs/assets/mobile-web-app4.png" width="30%" alt="Mobile UI 2" style="display: inline-block; margin: 0 1%; border-radius: 8px;" />
  <img src="docs/assets/mobile-web-app3.png" width="30%" alt="Mobile UI 3" style="display: inline-block; margin: 0 1%; border-radius: 8px;" />
</p>
<p align="center">
  <em>Обзор мобильного интерфейса веб-портала студента.</em>
</p>


--- 



## 🏗 Архитектура системы.

Orbyte разделяет **веб-оркестрацию** и **нейросетевой инференс**, благодаря чему обработка видеопотока не тормозит интерфейс оператора, аналитику и отправку команд на турникеты.

```mermaid
flowchart LR

    subgraph Clients
        US["Users (Web)"]
        USS["Security (Desktop App)"]
    end

    subgraph Hardware
        direction LR
        CAM["RTSP IP-cameras"]
        HUB["Gateway"]
        TURN["Turnstile"]
    end

    subgraph Server
        API["API(Flask + SocketIO)"] 
        MC["CV Microservice"]
    end

    US --> |"HTTP(S)"| API
    USS <--> |"WebSocket + REST HTTP"| API
    CAM --> |"RTSP"| USS
    CAM --> |"RTSP"| API
    API <--> |"Binary UDP/IP"| HUB
    HUB <--> |"Binary RS-485"| TURN
    API <--> |"HTTP(S)"| MC
```

### Архитектура сервера.

```mermaid
flowchart TD
    %% Направление сверху вниз для предотвращения горизонтальной каши
    direction TD

    subgraph Core ["Main Server (app/ :5000)"]
        API["API (Flask + SocketIO)"]

        subgraph CoreModules ["Internal Modules"]
            MC_SRV["Microservice Manager"]
            AN_ENG["Analytic Engine"]
            PDF["PDF Generator Service"]
            VW["Video Worker"]
            HC["Hub Controller"]
        end
        
        subgraph CoreDB ["Data Layer"]
            CACHE["Cache Engine"]
            DB_M["Database Manager"]
            DB[("Main Database / Logs")]
        end      
    end

    %% --- Потоки данных и связи ---

    %% Уровень базы данных
    CACHE <--> DB_M
    DB_M <--> DB

    %% Взаимодействие API с модулями
    API --> MC_SRV
    API --> AN_ENG
    API --> HC
    API --> CACHE
    API --> DB_M

    %% Связи внутри аналитики и отчетов
    AN_ENG --> CACHE
    AN_ENG --> DB_M
    PDF --> AN_ENG
    PDF --> DB_M

    %% Видеонаблюдение и контроллеры
    VW --> HC

```

### Архитектура микросервиса.

```mermaid
flowchart TD

  subgraph AI ["CV microservice (ai_service/ :6011)"]
      MC["API MicroService"]
      PIPE["CV-Pipeline (YuNet + MiniFASNet + MobileFaceNet)"]
      RAM[("Embedding matrix\n and other user info in ram")]
    end
    
    MC <--> PIPE
    MC --> RAM
    PIPE --> RAM
```


---

## 🔬 Конвейер компьютерного зрения и антиспуфинга

Каждый поступающий кадр проходит строгую многоступенчатую проверку в `ai_service/cv_pipeline.py`:

| Этап | Модель / Метод | Назначение |
| :--- | :--- | :--- |
| **1. Быстрая проверка QR** | OpenCV `QRCodeDetector` | Мгновенно проверяет QR-пропуск по кэшу токенов в ОЗУ без запуска нейросетей. |
| **2. Детекция лица** | `YuNet` (ONNX) | Находит лица и 5 ключевых точек (landmarks); автоматически выбирает ближайшего человека в кадре. |
| **3. Контроль качества** | Размер ROI (`≥ 60×60 px`) + дисперсия Лапласиана (`≥ 45.0`) | Отсеивает слишком мелкие или смазанные в движении лица до запуска тяжёлых моделей. |
| **4. Антиспуфинг** | `MiniFASNetV1SE` (ONNX, `80×80`, кроп `2.7×`) | Оценивает вероятность «живого» лица через Softmax, блокируя фото и экраны. |
| **5. Выравнивание лица** | Аффинное преобразование по 5 точкам ArcFace (`112×112`) | Компенсирует наклон головы и геометрию для стабильной точности распознавания. |
| **6. Идентификация** | `MobileFaceNet` (`w600k_mbf.onnx`) + косинусное расстояние | Извлекает 512-мерный вектор и мгновенно сопоставляет его с матрицей пользователей в ОЗУ. |

---


## Бенчмарк сервиса распознавания лиц.
<div align="center">
  <img src="docs/assets/service-test-0.png" width="90%" />
  <br />
  <sub><em>T2 полное время ответа, T1 полное время пайплайна распознавания.</em></sub>
</div>

## 📁 Структура репозитория

```text
orbyte-server-app/
├── ai_service/                 # Изолированный FastAPI AI-микросервис
│   ├── main.py                 # Эндпоинты, фоновая синхронизация БД, middleware авторизации
│   ├── cv_pipeline.py          # Конвейер YuNet, MiniFASNet, MobileFaceNet и QR
│   ├── schemas.py              # Строго типизированные Pydantic-схемы ответов и статусов
│   └── config_manager.py       # Конфигурация через Pydantic Settings (.env)
├── app/                        # Главный сервер, веб-интерфейс и контроллер железа
│   ├── main.py                 # Точка входа Flask + SocketIO
│   ├── db_manager.py           # Управление основной БД SQLite и генерация QR
│   ├── cache_script.py         # Слепки кэша и контроль актуальности (токены синхронизации)
│   ├── micro_service_manager.py# HTTP-клиент взаимодействия с AI-микросервисом
│   ├── video_worker.py         # Воркер обработки видеопотока с камер
│   ├── hub_controller.py       # Мост управления турникетами и аппаратным шлюзом
│   ├── analytic_engine.py      # Движок статистики посещаемости по группам и профилям
│   ├── pdf_generator_service.py# Генерация печатных PDF-отчётов (WeasyPrint)
│   └── templates/              # Веб-интерфейс (дашборд, группы, расписание, профили, отчёты)
├── models/                     # Предобученные веса моделей ONNX / TFLite
└── utils/                      # Инициализация БД и генераторы многолетней истории для демо
    ├── init_db.py
    ├── full_init_gene.py
    └── history_gen.py
```

---

## 🚀Быстрый старт

### 1. Требования
* **Python 3.10+**
* **Git**
* *(Опционально для экспорта PDF)* Системные библиотеки GTK / Pango для [WeasyPrint](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html).

### 2. Клонирование и установка зависимостей

```bash
git clone [https://github.com/](https://github.com/)<your-org>/orbyte-server-app.git
cd orbyte-server-app

python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate

pip install fastapi uvicorn httpx pydantic-settings loguru numpy opencv-python onnxruntime \
            flask flask-socketio werkzeug requests segno weasyprint
```

### 3. Инициализация БД (генерация демо-данных)

Чтобы мгновенно развернуть демонстрационную среду с группами, расписанием, пользователями и многолетней историей проходов:

```bash
python utils/full_init_gene.py
```

### 4. Настройка переменных окружения

---

### 1. Основной сервер (`app/config_manager.py`)

Все переменные окружения должны иметь префикс `APP_` (в верхнем регистре, так как Pydantic в `BaseSettings` по умолчанию нечувствителен к регистру при чтении env).

| Переменная в `.env` | Поле в `Settings` | Значение по умолчанию | Назначение |
| :--- | :--- | :--- | :--- |
| `APP_HOST_ADDR` | `host_addr` | `"0.0.0.0"` | Адрес прослушивания основного сервера |
| `APP_HOST_PORT` | `host_port` | `5000` | Порт основного сервера |
| `APP_AUTH_TOKEN` | `auth_token` | `"API_KEY"` | Токен авторизации API |
| `APP_BASE_DIRECTORY` | `base_directory` | `"."` | Рабочая директория |
| `APP_DATABASE_PATH` | `database_path` | `"main.db"` | Путь к файлу БД |
| `APP_LOGS_PATH` | `logs_path` | `"logs/server.log"` | Путь к файлу логов |
| `APP_LOGS_SIZE` | `logs_size` | `"100 mb"` | Максимальный размер лога до ротации |
| `APP_LOGS_COMPRESSION` | `logs_compression` | `"zip"` | Формат сжатия архивов логов |
| `APP_GTK_BIN_PATH` | `gtk_bin_path` | `"custom_libs/bin"` | Путь к бинарникам GTK |
| `APP_AI_SERVICE_ADDR` | `ai_service_addr` | `"[http://127.0.0.1:6011](http://127.0.0.1:6011)"` | URL микросервиса ИИ |
| `APP_AI_SERVICE_KEY` | `ai_service_key` | `"API_KEY"` | Ключ доступа к микросервису ИИ |
| `APP_AI_SERVICE_TIMEOUT` | `ai_service_timeout` | `2.0` | Таймаут запроса к ИИ-сервису (сек) |
| `APP_HUB_ADDR` | `hub_addr` | `"192.168.0.82"` | IP-адрес контроллера/хаба |
| `APP_HUB_PORT` | `hub_port` | `8888` | Порт хаба |
| `APP_HUB_KEY` | `hub_key` | `bytes([0xAB, 0xCD, 0xEF, 0x12])` | Ключ протокола хаба (в `.env` задаётся как строка/байты в зависимости от парсинга Pydantic) |
| `APP_HUB_POLLING_MS` | `hub_polling_ms` | `0.6` | Интервал опроса хаба |
| `APP_HUB_TIMEOUT_MS` | `hub_timeout_ms` | `4000` | Таймаут ответа хаба (мс) |
| `APP_HUB_PING_CMD` | `hub_ping_cmd` | `0x01` (число `1` в env) | Команда пинга хаба |
| `APP_HUB_RS485_CMD` | `hub_rs485_cmd` | `0x02` (число `2` в env) | Команда RS485 |
| `APP_HUB_STATE_CMD` | `hub_state_cmd` | `0x03` (число `3` в env) | Команда запроса состояния |
| `APP_TURN_FACE_TRIG` | `turn_face_trig` | `0x01` (число `1` в env) | Код триггера распознавания лица |
| `APP_TURN_OPEN` | `turn_open` | `0x02` (число `2` в env) | Команда открытия турникета |
| `APP_TURN_BLOCK` | `turn_block` | `0x03` (число `3` в env) | Команда блокировки турникета |
| `APP_TURN_ID` | `turn_id` | `0x01` (число `1` в env) | Идентификатор турникета |
| `APP_TURN_PASS_SUCCESS` | `turn_pass_success` | `0x04` (число `4` в env) | Код успешного прохода |
| `APP_TURN_PASS_NOT_COMPLETE` | `turn_pass_not_complete` | `0x05` (число `5` в env) | Код незавершённого прохода |
| `APP_TURN_POLL` | `turn_poll` | `0x00` (число `0` в env) | Код опроса турникета |
| `APP_VIDEO_SOURCE` | `video_source` | `"rtsp://192.168.1.13:8554/live"` | Источник видеопотока (RTSP/камера) |

#### Пример `app/.env` для основного сервера

```dotenv app/.env
# Server config
APP_HOST_ADDR=0.0.0.0
APP_HOST_PORT=5000
APP_AUTH_TOKEN=your_secret_api_token
APP_BASE_DIRECTORY=.
APP_DATABASE_PATH=main.db
APP_LOGS_PATH=logs/server.log
APP_LOGS_SIZE=100 mb
APP_LOGS_COMPRESSION=zip

# GTK
APP_GTK_BIN_PATH=custom_libs/bin

# AI service config
APP_AI_SERVICE_ADDR=http://127.0.0.1:6011
APP_AI_SERVICE_KEY=your_ai_service_key
APP_AI_SERVICE_TIMEOUT=2.0

# Hub & turnstile config
APP_HUB_KEY=abcdef12
APP_HUB_ADDR=192.168.0.82
APP_HUB_PORT=8888
APP_HUB_POLLING_MS=0.6
APP_HUB_TIMEOUT_MS=4000
APP_HUB_PING_CMD=1
APP_HUB_RS485_CMD=2
APP_HUB_STATE_CMD=3

APP_TURN_FACE_TRIG=1
APP_TURN_OPEN=2
APP_TURN_BLOCK=3
APP_TURN_ID=1
APP_TURN_PASS_SUCCESS=4
APP_TURN_PASS_NOT_COMPLETE=5
APP_TURN_POLL=0

# Video stream
APP_VIDEO_SOURCE=rtsp://192.168.1.13:8554/live
```
---

### 2. Микросервис ИИ (`ai_service/config_manager.py`)

Здесь тоже используется префикс `APP_`. Обрати внимание: пороги качества кадра (`60×60` и Лапласиан `45.0`) из `README.ru.md` в этот конфиг пока не вынесены — они задаются внутри кода `cv_pipeline.py`.

| Переменная в `.env` | Поле в `Settings` | Значение по умолчанию | Назначение |
| :--- | :--- | :--- | :--- |
| `APP_SERVICE_HOST` | `service_host` | `"127.0.0.1"` | Хост микросервиса ИИ |
| `APP_SERVICE_PORT` | `service_port` | `6011` | Порт микросервиса ИИ |
| `APP_AUTH_TOKEN` | `auth_token` | `"API_KEY"` | Токен авторизации сервиса |
| `APP_LOGS_PATH` | `logs_path` | `<ai_service>/service.log` | Путь к лог-файлу микросервиса |
| `APP_LOGS_SIZE` | `logs_size` | `"100 mb"` | Максимальный размер лога |
| `APP_LOGS_COMPRESSION` | `logs_compression` | `"zip"` | Сжатие архивов логов |
| `APP_MAIN_SERVER_URL` | `main_server_url` | `"[http://127.0.0.1:5000](http://127.0.0.1:5000)"` | URL основного сервера |
| `APP_SYNC_INTERVAL_SECONDS` | `sync_interval_seconds` | `600` | Интервал синхронизации (сек) |
| `APP_ANTISPOOF_MODEL_PATH` | `antispoof_model_path` | `/models/4_0_0_80x80_MiniFASNetV1SE.onnx` | Путь к модели антиспуфинга |
| `APP_FACE_DETECT_MODEL_PATH` | `face_detect_model_path` | `/models/face_detection_yunet.onnx` | Путь к модели детекции лиц (`YuNet`) |
| `APP_EMBEDDER_MODEL_PATH` | `embedder_model_path` | `/models/w600k_mbf.onnx` | Путь к модели эмбеддингов (`MobileFaceNet`) |
| `APP_RECOGNITION_THRESHOLD` | `recognition_threshold` | `0.4` | Порог совпадения при распознавании лица |
| `APP_LIVENESS_THRESHOLD` | `liveness_threshold` | `0.5` | Порог «живости» лица (антиспуфинг) |
| `APP_TOP_K` | `top_k` | `50` | Ограничение числа кандидатов детекции (`top_k`) |
| `APP_SCORE_THRESHOLD` | `score_threshold` | `0.70` | Порог уверенности детекции |
| `APP_NMS_THRESHOLD` | `nms_threshold` | `0.3` | Порог Non-Maximum Suppression |
| `APP_FACE_DETECT_MODEL_CONFIDENCE` | `face_detect_model_confidence` | `0.6` | Дополнительный порог уверенности детектора |
| `APP_ONNX_THREADS` | `ONNX_threads` | `4` | Число потоков ONNX Runtime |

#### Пример `ai_service/.env` для микросервиса ИИ

```dotenv ai_service/.env
# Service & server sync
APP_SERVICE_HOST=127.0.0.1
APP_SERVICE_PORT=6011
APP_AUTH_TOKEN=your_ai_service_key
APP_MAIN_SERVER_URL=http://127.0.0.1:5000
APP_SYNC_INTERVAL_SECONDS=600

# Logging
APP_LOGS_PATH=ai_service/service.log
APP_LOGS_SIZE=100 mb
APP_LOGS_COMPRESSION=zip

# ONNX models
APP_ANTISPOOF_MODEL_PATH=/models/4_0_0_80x80_MiniFASNetV1SE.onnx
APP_FACE_DETECT_MODEL_PATH=/models/face_detection_yunet.onnx
APP_EMBEDDER_MODEL_PATH=/models/w600k_mbf.onnx

# CV & recognition thresholds
APP_RECOGNITION_THRESHOLD=0.4
APP_LIVENESS_THRESHOLD=0.5
APP_TOP_K=50
APP_SCORE_THRESHOLD=0.70
APP_NMS_THRESHOLD=0.3
APP_FACE_DETECT_MODEL_CONFIDENCE=0.6
APP_ONNX_THREADS=4
```


### 5. Запуск сервисов

Откройте два терминала с активированным виртуальным окружением:

```bash
# Терминал 1 — Главный сервер (веб-панель, БД, управление шлюзом)
cd app && python main.py

# Терминал 2 — AI-микросервис (распознавание лиц, антиспуфинг, QR)
cd ai_service && python main.py
```

После запуска доступны:
* **Веб-панель управления:** `http://127.0.0.1:5000`
* **Документация AI-микросервиса (Swagger):** `http://127.0.0.1:6011/docs`

---

## Части проекта

| Компонент | Стек | Назначение | Репозиторий |
| :--- | :--- | :--- | :--- |
| **Orbyte System** | — | Главный обзорный репозиторий и общая документация | [`orbyte-project`](https://github.com/BOD1KK/orbyte-project) |
| **Orbyte Server** *(текущий)* | Python, FastAPI, Flask, SQLite, ONNX, OpenCV | Центральный сервер, CV-сервис, API, веб-портал, аналитика и оркестрация устройств | [`orbyte-server`](https://github.com/BOD1KK/orbyte-server) |
| **Orbyte Gateway** | Bare-metal STM32, C/C++, UDP/IP, RS-485 | Прозрачный шлюз связи `RAW UDP/IP ↔ RAW RS-485` с телеметрией | [`orbyte-gateway`](https://github.com/BOD1KK/orbyte-gateway) |
| **Orbyte Turnstile** | RTOS ESP32-C6, C/C++, RS-485 | Прошивка демо-стенда турникета (со встроенным RFID-считывателем) | [`orbyte-turnstile`](https://github.com/BOD1KK/orbyte-turnslite) |
| **Orbyte Client** | Python, PyQt6, REST, WebSocket | Кроссплатформенное АРМ* поста охраны | [`orbyte-client`](https://github.com/BOD1KK/orbyte-client) |

*\* АРМ — автоматизированное рабочее место.*

---

## 📜 Лицензия и веса нейросетей

### Лицензия на исходный код
Исходный код **Orbyte Server** распространяется под лицензией **[MIT License](LICENSE)** — вы можете свободно использовать, изучать, модифицировать и внедрять его в открытые и коммерческие проекты.

### Оговорка о предобученных весах моделей
Обратите внимание, что лицензия MIT распространяется **исключительно на исходный код Orbyte**. Предобученные веса нейросетей в директории `models/` регулируются лицензиями их правообладателей:

* **`face_detection_yunet.onnx`** (OpenCV Zoo) — **MIT License**
* **`4_0_0_80x80_MiniFASNetV1SE.onnx`** (Silent-Face-Anti-Spoofing) — **Apache 2.0 License**
* **`blaze_face_short_range.tflite`** (MediaPipe) — **Apache 2.0 License**
* **`w600k_mbf.onnx`** (InsightFace / WebFace600K) — **Только для некоммерческого и исследовательского использования**

> **Для коммерческих внедрений:** благодаря модульному ONNX-конвейеру (`ai_service/config_manager.py`), модель эмбеддингов `w600k_mbf.onnx` можно заменить на любую коммерчески лицензированную ArcFace-совместимую ONNX-модель через одну переменную окружения (`APP_EMBEDDER_MODEL_PATH`) без изменения кода.

---

<div align="center">
  <sub>Если проект <strong>Orbyte</strong> оказался полезным — поддержите репозиторий звездой!</sub>
</div>
