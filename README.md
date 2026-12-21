<div align="center">

<!-- Language Switcher -->
<p align="right">
  <strong>English</strong> | <a href="README.ru.md">Русский</a>
</p>

<img src="docs/assets/banner.png" alt="Orbyte System Banner" width="100%" />

# ORBYTE SERVER

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Flask](https://img.shields.io/badge/Core_Web-Flask_%2B_SocketIO-000000?style=for-the-badge&logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![ONNX Runtime](https://img.shields.io/badge/Inference-ONNX_Runtime-005CED?style=for-the-badge&logo=onnx&logoColor=white)](https://onnxruntime.ai/)

[Architecture](#-system-architecture) • [AI Pipeline](#-computer-vision--anti-spoofing-pipeline) • [Quick Start](#-quick-start) • [Ecosystem](#orbyte-ecosystem) • [License](#-license--neural-network-weights)

</div>

---

> **Orbyte Server** is a central, self-hosted server that forms the core of the system and includes a face recognition microservice. It combines face recognition, API request processing from clients and the web management panel, and hardware gateway orchestration.

### Admin UI Overview

---

<div align="center">
  <sub><em>This GIF file is large (~16MB). Please wait for it to load.</em></sub>
  <img src="docs/assets/demo.gif" alt="web interface overview" width="90%" />
  <br />
</div>

### Student UI Overview
---

<p align="center">
  <img src="docs/assets/mobile-web-app5.png" width="30%" alt="Mobile UI 1" style="display: inline-block; margin: 0 1%; border-radius: 8px;" />
  <img src="docs/assets/mobile-web-app4.png" width="30%" alt="Mobile UI 2" style="display: inline-block; margin: 0 1%; border-radius: 8px;" />
  <img src="docs/assets/mobile-web-app3.png" width="30%" alt="Mobile UI 3" style="display: inline-block; margin: 0 1%; border-radius: 8px;" />
</p>
<p align="center">
  <em>Overview of the student web portal mobile interface.</em>
</p>

--- 

## 🏗 System Architecture

Orbyte separates **web orchestration** and **neural network inference**, ensuring that video stream processing does not slow down the operator's interface, analytics, or turnstile commands transmission.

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
        API["API (Flask + SocketIO)"] 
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

### Server Architecture

```mermaid
flowchart TD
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

    CACHE <--> DB_M
    DB_M <--> DB

    API --> MC_SRV
    API --> AN_ENG
    API --> HC
    API --> CACHE
    API --> DB_M

    AN_ENG --> CACHE
    AN_ENG --> DB_M
    PDF --> AN_ENG
    PDF --> DB_M

    VW --> HC
```

### Microservice Architecture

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

## 🔬 Computer Vision & Anti-Spoofing Pipeline

Each incoming frame undergoes a rigorous multi-stage check in `ai_service/cv_pipeline.py`:

| Stage | Model / Method | Purpose |
| :--- | :--- | :--- |
| **1. Fast QR Check** | OpenCV `QRCodeDetector` | Instantly checks the QR pass against the token cache in RAM without launching neural networks. |
| **2. Face Detection** | `YuNet` (ONNX) | Detects faces and 5 key points (landmarks); automatically selects the closest person in the frame. |
| **3. Quality Control** | ROI size (`≥ 60×60 px`) + Laplacian variance (`≥ 45.0`) | Filters out faces that are too small or blurred in motion before running heavy models. |
| **4. Anti-Spoofing** | `MiniFASNetV1SE` (ONNX, `80×80`, crop `2.7×`) | Evaluates the probability of a "live" face via Softmax, blocking photos and screens. |
| **5. Face Alignment** | 5-point ArcFace affine transformation (`112×112`) | Compensates for head tilt and geometry for stable recognition accuracy. |
| **6. Identification** | `MobileFaceNet` (`w600k_mbf.onnx`) + cosine distance | Extracts a 512-dimensional vector and instantly matches it against the user matrix in RAM. |

---

## Face Recognition Service Benchmark
<div align="center">
  <img src="docs/assets/service-test-0.png" width="90%" />
  <br />
  <sub><em>T2 total response time, T1 total recognition pipeline time.</em></sub>
</div>

## 📁 Repository Structure

```text
orbyte-server-app/
├── ai_service/                 # Isolated FastAPI AI microservice
│   ├── main.py                 # Endpoints, database background sync, auth middleware
│   ├── cv_pipeline.py          # YuNet, MiniFASNet, MobileFaceNet, and QR pipeline
│   ├── schemas.py              # Strictly typed Pydantic response and status schemas
│   └── config_manager.py       # Configuration via Pydantic Settings (.env)
├── app/                        # Main server, web interface, and hardware controller
│   ├── main.py                 # Flask + SocketIO entry point
│   ├── db_manager.py           # SQLite main database management and QR generation
│   ├── cache_script.py         # Cache snapshots and validity control (sync tokens)
│   ├── micro_service_manager.py# HTTP client for AI microservice communication
│   ├── video_worker.py         # Video stream processing worker from cameras
│   ├── hub_controller.py       # Turnstile and hardware gateway control bridge
│   ├── analytic_engine.py      # Attendance statistics engine by groups and profiles
│   ├── pdf_generator_service.py# Printable PDF report generation (WeasyPrint)
│   └── templates/              # Web interface (dashboard, groups, schedules, profiles, reports)
├── models/                     # Pre-trained ONNX / TFLite model weights
└── utils/                      # Database initialization and multi-year demo history generators
    ├── init_db.py
    ├── full_init_gene.py
    └── history_gen.py
```

---

## 🚀 Quick Start

### 1. Requirements
* **Python 3.10+**
* **Git**
* *(Optional for PDF export)* GTK / Pango system libraries for [WeasyPrint](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html).

### 2. Cloning and Dependency Installation

```bash
git clone https://github.com/<your-org>/orbyte-server-app.git
cd orbyte-server-app

python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate

pip install fastapi uvicorn httpx pydantic-settings loguru numpy opencv-python onnxruntime \
            flask flask-socketio werkzeug requests segno weasyprint
```

### 3. Database Initialization (Demo Data Generation)

To instantly deploy a demonstration environment with groups, schedules, users, and multi-year access history:

```bash
python utils/full_init_gene.py
```

### 4. Environment Variables Configuration

---

### 1. Main Server (`app/config_manager.py`)

All environment variables must have the `APP_` prefix (uppercase, as Pydantic's `BaseSettings` is case-insensitive by default when reading env).

| Variable in `.env` | Field in `Settings` | Default Value | Description |
| :--- | :--- | :--- | :--- |
| `APP_HOST_ADDR` | `host_addr` | `"0.0.0.0"` | Main server listening address |
| `APP_HOST_PORT` | `host_port` | `5000` | Main server port |
| `APP_AUTH_TOKEN` | `auth_token` | `"API_KEY"` | API authorization token |
| `APP_BASE_DIRECTORY` | `base_directory` | `"."` | Working directory |
| `APP_DATABASE_PATH` | `database_path` | `"main.db"` | Path to database file |
| `APP_LOGS_PATH` | `logs_path` | `"logs/server.log"` | Path to server log file |
| `APP_LOGS_SIZE` | `logs_size` | `"100 mb"` | Max log file size before rotation |
| `APP_LOGS_COMPRESSION` | `logs_compression` | `"zip"` | Log archive compression format |
| `APP_GTK_BIN_PATH` | `gtk_bin_path` | `"custom_libs/bin"` | Path to GTK binaries |
| `APP_AI_SERVICE_ADDR` | `ai_service_addr` | `"[http://127.0.0.1:6011](http://127.0.0.1:6011)"` | AI microservice URL |
| `APP_AI_SERVICE_KEY` | `ai_service_key` | `"API_KEY"` | AI microservice access key |
| `APP_AI_SERVICE_TIMEOUT` | `ai_service_timeout` | `2.0` | AI service request timeout (sec) |
| `APP_HUB_ADDR` | `hub_addr` | `"192.168.0.82"` | Controller/hub IP address |
| `APP_HUB_PORT` | `hub_port` | `8888` | Hub port |
| `APP_HUB_KEY` | `hub_key` | `bytes([0xAB, 0xCD, 0xEF, 0x12])` | Hub protocol key |
| `APP_HUB_POLLING_MS` | `hub_polling_ms` | `0.6` | Hub polling interval |
| `APP_HUB_TIMEOUT_MS` | `hub_timeout_ms` | `4000` | Hub response timeout (ms) |
| `APP_HUB_PING_CMD` | `hub_ping_cmd` | `0x01` (number `1` in env) | Hub ping command |
| `APP_HUB_RS485_CMD` | `hub_rs485_cmd` | `0x02` (number `2` in env) | RS485 command |
| `APP_HUB_STATE_CMD` | `hub_state_cmd` | `0x03` (number `3` in env) | Status request command |
| `APP_TURN_FACE_TRIG` | `turn_face_trig` | `0x01` (number `1` in env) | Face recognition trigger code |
| `APP_TURN_OPEN` | `turn_open` | `0x02` (number `2` in env) | Turnstile open command |
| `APP_TURN_BLOCK` | `turn_block` | `0x03` (number `3` in env) | Turnstile block command |
| `APP_TURN_ID` | `turn_id` | `0x01` (number `1` in env) | Turnstile identifier |
| `APP_TURN_PASS_SUCCESS` | `turn_pass_success` | `0x04` (number `4` in env) | Successful pass code |
| `APP_TURN_PASS_NOT_COMPLETE` | `turn_pass_not_complete` | `0x05` (number `5` in env) | Incomplete pass code |
| `APP_TURN_POLL` | `turn_poll` | `0x00` (number `0` in env) | Turnstile poll code |
| `APP_VIDEO_SOURCE` | `video_source` | `"rtsp://192.168.1.13:8554/live"` | Video stream source (RTSP/camera) |

#### Example `app/.env` for the Main Server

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

### 2. AI Microservice (`ai_service/config_manager.py`)

The `APP_` prefix is used here as well. Note that frame quality thresholds (`60×60` and Laplacian `45.0`) from the documentation are handled inside `cv_pipeline.py`.

| Variable in `.env` | Field in `Settings` | Default Value | Description |
| :--- | :--- | :--- | :--- |
| `APP_SERVICE_HOST` | `service_host` | `"127.0.0.1"` | AI microservice host |
| `APP_SERVICE_PORT` | `service_port` | `6011` | AI microservice port |
| `APP_AUTH_TOKEN` | `auth_token` | `"API_KEY"` | Service authorization token |
| `APP_LOGS_PATH` | `logs_path` | `<ai_service>/service.log` | Microservice log file path |
| `APP_LOGS_SIZE` | `logs_size` | `"100 mb"` | Max log file size |
| `APP_LOGS_COMPRESSION` | `logs_compression` | `"zip"` | Log archive compression |
| `APP_MAIN_SERVER_URL` | `main_server_url` | `"[http://127.0.0.1:5000](http://127.0.0.1:5000)"` | Main server URL |
| `APP_SYNC_INTERVAL_SECONDS` | `sync_interval_seconds` | `600` | Synchronization interval (sec) |
| `APP_ANTISPOOF_MODEL_PATH` | `antispoof_model_path` | `/models/4_0_0_80x80_MiniFASNetV1SE.onnx` | Anti-spoofing model path |
| `APP_FACE_DETECT_MODEL_PATH` | `face_detect_model_path` | `/models/face_detection_yunet.onnx` | Face detection model path (`YuNet`) |
| `APP_EMBEDDER_MODEL_PATH` | `embedder_model_path` | `/models/w600k_mbf.onnx` | Embedding model path (`MobileFaceNet`) |
| `APP_RECOGNITION_THRESHOLD` | `recognition_threshold` | `0.4` | Face recognition similarity threshold |
| `APP_LIVENESS_THRESHOLD` | `liveness_threshold` | `0.5` | Liveness threshold (anti-spoofing) |
| `APP_TOP_K` | `top_k` | `50` | Detection candidate limit (`top_k`) |
| `APP_SCORE_THRESHOLD` | `score_threshold` | `0.70` | Detection confidence threshold |
| `APP_NMS_THRESHOLD` | `nms_threshold` | `0.3` | Non-Maximum Suppression threshold |
| `APP_FACE_DETECT_MODEL_CONFIDENCE` | `face_detect_model_confidence` | `0.6` | Additional detector confidence threshold |
| `APP_ONNX_THREADS` | `ONNX_threads` | `4` | Number of ONNX Runtime threads |

#### Example `ai_service/.env` for the AI Microservice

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

### 5. Running the Services

Open two terminals with the activated virtual environment:

```bash
# Terminal 1 — Main server (web panel, DB, gateway control)
cd app && python main.py

# Terminal 2 — AI microservice (face recognition, anti-spoofing, QR)
cd ai_service && python main.py
```

Once running, the following are available:
* **Web Management Panel:** `[http://127.0.0.1:5000](http://127.0.0.1:5000)`
* **AI Microservice Documentation (Swagger):** `[http://127.0.0.1:6011/docs](http://127.0.0.1:6011/docs)`

---

## Orbyte Ecosystem

| Component | Stack | Description | Repository |
| :--- | :--- | :--- | :--- |
| **Orbyte System** | — | Main overview repository and general documentation | [`orbyte-project`](https://github.com/BOD1KK/orbyte-project) |
| **Orbyte Server** *(current)* | Python, FastAPI, Flask, SQLite, ONNX, OpenCV | Central server, CV service, API, web portal, analytics, and device orchestration | [`orbyte-server`](https://github.com/BOD1KK/orbyte-server) |
| **Orbyte Gateway** | Bare-metal STM32, C/C++, UDP/IP, RS-485 | Transparent `RAW UDP/IP ↔ RAW RS-485` communication gateway with telemetry | [`orbyte-gateway`](https://github.com/BOD1KK/orbyte-gateway) |
| **Orbyte Turnstile** | RTOS ESP32-C6, C/C++, RS-485 | Turnstile demo-stand firmware (with built-in RFID reader) | [`orbyte-turnstile`](https://github.com/BOD1KK/orbyte-turnslite) |
| **Orbyte Client** | Python, PyQt6, REST, WebSocket | Security guard post workstation (ARM*) | [`orbyte-client`](https://github.com/BOD1KK/orbyte-client) |

*\* ARM — Automated Workstation (Автоматизированное рабочее место).*

---

## 📜 License & Neural Network Weights

### Source Code License
The **Orbyte Server** source code is distributed under the **[MIT License](LICENSE)** — you are free to use, study, modify, and integrate it into open-source and commercial projects.

### Pre-trained Model Weights Disclaimer
Please note that the MIT License applies **exclusively to the Orbyte source code**. Pre-trained neural network weights in the `models/` directory are regulated by their respective copyright holders' licenses:

* **`face_detection_yunet.onnx`** (OpenCV Zoo) — **MIT License**
* **`4_0_0_80x80_MiniFASNetV1SE.onnx`** (Silent-Face-Anti-Spoofing) — **Apache 2.0 License**
* **`blaze_face_short_range.tflite`** (MediaPipe) — **Apache 2.0 License**
* **`w600k_mbf.onnx`** (InsightFace / WebFace600K) — **For non-commercial and research use only**

> **For commercial deployments:** thanks to the modular ONNX pipeline (`ai_service/config_manager.py`), the `w600k_mbf.onnx` embedding model can be replaced with any commercially licensed ArcFace-compatible ONNX model via a single environment variable (`APP_EMBEDDER_MODEL_PATH`) without modifying code.

---

<div align="center">
  <sub>If the <strong>Orbyte</strong> project was useful, please support the repository with a star!</sub>
</div>
