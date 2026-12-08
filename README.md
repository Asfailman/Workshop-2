# AI Guidance Bot (Workshop 2)

An intelligent conversational guidance and campus navigation system for **FTMK / FAIX, Universiti Teknikal Malaysia Melaka (UTeM)** combining a **Kotlin Android mobile client**, an **Ollama + Whisper Speech-to-Text AI pipeline**, and a **FastAPI backend microservice** designed for **humanoid robot integration**.

---

## 📌 Architecture Overview

```text
┌───────────────────────┐
│   Android Mobile App  │ (Kotlin, MVVM, OkHttp, Material Design, 3D WebView Map)
│        (app/)         │   └─ RobotNavigationBridge.kt (JS -> Robot Telemetry)
└──────────┬────────────┘
           │ HTTP POST / Multipart Audio (JSON)
           ▼
┌───────────────────────┐
│    FastAPI Backend    │ (FastAPI, Uvicorn, Pydantic, Whisper STT, Dijkstra)
│  (module_1_back_end/) │   └─ Returns `handoff` + `route_info` for robot dispatch
└──────────┬────────────┘
           │ Python Bridge
           ▼
┌───────────────────────┐
│   AI / NLP Module     │ (Ollama llama3.2:3b, CampusNLP, RecommendationEngine)
│        (AI/)          │
└───────────────────────┘
```

### Directory Overview
1. **[`app/`](app/build.gradle.kts)** — Android app (**Campus Bot**, `compileSdk = 35`, `minSdk = 23`, `targetSdk = 35`, Java 11). Includes [`ApiService.kt`](app/src/main/java/com/example/aiguidance_bot/data/ApiService.kt) (configured via `workshopBackendUrl` in [`gradle.properties`](gradle.properties)), Whisper push-to-talk voice capture, Appearance & Accessibility settings (Bright/Dark theme and 14sp/16sp/20sp font sizing for robot screens), Clear Chat confirmation, interactive 3D floor map [`ftmk_map.html`](app/src/main/assets/ftmk_map.html), and [`RobotNavigationBridge.kt`](app/src/main/java/com/example/aiguidance_bot/telemetry/RobotNavigationBridge.kt).
2. **[`module_1_back_end/`](module_1_back_end/readme.md)** — FastAPI server exposing query, voice STT, routing, destination lookup, and recommendation endpoints.
3. **[`AI/`](AI/README.md)** — `NLPModule` (Ollama `llama3.2:3b`), `CampusNLP` (STT phonetic repair + entity extraction), and `RecommendationEngine`.
4. **[`models/`](models/README.md)** — Local Whisper.cpp `.bin` model weights (downloaded via script, excluded from Git).
5. **[`scripts/`](scripts/run_backend.py)** — Windows `.bat` launchers, Python runner, and `setup/download_models.py`.
6. **[`docs/`](docs/ROBOT_INTEGRATION_GUIDE.md)** — Humanoid robot integration guide and [`docs/legacy_daman_starter/`](docs/legacy_daman_starter/README_FOR_STUDENTS.txt) hardware starter files.
7. **[`tests/`](tests/test_map_robot_simulation.py)** — Voice STT, map simulation, chat parity, and routing unit tests.

---

## 🛠️ Prerequisites

Install these tools on the setup machine before running the project:

1. **Python 3.10+**
2. **Ollama** — download from [ollama.com](https://ollama.com), then pull the LLM model:
   ```powershell
   ollama pull llama3.2:3b
   ```
   *(Keep Ollama running in the background while using the AI CLI or FastAPI backend. You can override the model name via the `OLLAMA_MODEL` environment variable.)*
3. **Node.js 18+** — required to run the JavaScript map-parity and robot simulation tests (`tests/test_map_robot_simulation.py`, `tests/test_map_chat_parity.py`).
4. **Android Studio** (Ladybug or newer recommended) with **JDK 17** as the Gradle JDK and **Android SDK Platform 35** (`minSdk = 23` for DAMAN tablet compatibility). See [`RUN_ON_ROBOT.md`](RUN_ON_ROBOT.md) for tablet setup steps.
5. *(Optional for mobile testing over mobile data)* **ngrok** — download from [ngrok.com](https://ngrok.com).
6. *(Optional for GPU-accelerated STT)* **NVIDIA GPU + CUDA 12 runtime** (auto-detected by [`stt_service.py`](module_1_back_end/backend/services/stt_service.py)).

---

## 🚀 Step-by-Step Setup Guide

### 1. Set Up Python Virtual Environment & Dependencies
From the repository root (`Workshop-2/`):

```powershell
# Create virtual environment
python -m venv venv

# Activate it:
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# Windows (Command Prompt — use this if PowerShell blocks .ps1 scripts):
.\venv\Scripts\activate.bat
# macOS / Linux:
source venv/bin/activate

# Install required packages
pip install -r requirements.txt
```

> **Windows PowerShell tip:** If PowerShell blocks `Activate.ps1` with a script-execution error, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first, or use Command Prompt (`.\venv\Scripts\activate.bat`).

### 2. Download & Configure Speech-to-Text (Whisper) Models
Model binaries are excluded from Git due to GitHub's 100 MB limit.

#### Recommended STT Model (Best Voice Detection & Fastest Speed)
| Engine / Model | Hardware | Measured Speed (5.4s audio) | Notes |
|---|---|---|---|
| **`faster-whisper` (`small`, `float16`)** *(Recommended)* | NVIDIA CUDA GPU (RTX 5060) | **~0.10–0.19s** (warm) | Best accuracy for soft voices, Malaysian English & Malay campus terms; uses Silero VAD + RMS auto-gain |
| `pywhispercpp` (`models/ggml-base.bin`, ~148 MB) | CPU fallback | **~0.32s** | Fast automatic fallback when no CUDA GPU is available |
| `pywhispercpp` (`models/ggml-large-v3-turbo-q5_0.bin`, ~574 MB) | CPU (`WHISPER_MODEL=turbo`) | **~12.8s** | High-accuracy CPU fallback (too slow for live chat without CUDA) |

1. **Download the CPU fallback model (`models/ggml-base.bin`):**
   ```powershell
   python scripts/setup/download_models.py
   ```
2. **Pre-cache the Recommended GPU model (`faster-whisper` `small`):**
   ```powershell
   python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu')"
   ```
   *(When an NVIDIA GPU + CUDA 12 runtime is present, [`stt_service.py`](module_1_back_end/backend/services/stt_service.py) automatically loads `faster-whisper` `small` on CUDA GPU.)*
3. *(Optional)* Download both `ggml-base.bin` and `ggml-large-v3-turbo-q5_0.bin` (~574 MB):
   ```powershell
   python scripts/setup/download_models.py --all
   ```
See [`models/README.md`](models/README.md) for Ollama and `faster-whisper` GPU cache details.

### 3. Verify AI & NLP Engine (Standalone CLI)
Make sure Ollama is running (`ollama run llama3.2:3b`), then test the conversational engine from the root directory:

```powershell
python -m AI.main
```

### 4. Start the FastAPI Backend Server
Start the backend on port `8000` using any of these options:

- **Option A (Python runner from repo root):**
  ```powershell
  python scripts/run_backend.py
  ```
- **Option B (Windows batch launcher):**
  Run [`scripts/run_backend.bat`](scripts/run_backend.bat), or [`scripts/run_all.bat`](scripts/run_all.bat) to start both the backend and ngrok tunnel. Helper scripts [`scripts/status_check.bat`](scripts/status_check.bat) and [`scripts/stop_all.bat`](scripts/stop_all.bat) check/stop running processes.
- **Option C (Manual Uvicorn):**
  ```powershell
  cd module_1_back_end
  python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
  ```

Interactive API docs will open at:
- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **ReDoc:** `http://127.0.0.1:8000/redoc`

Quick Swagger test on `POST /api/v1/assistant/query`:
```json
{
  "session_id": "test_session",
  "message": "Bring me to AI Lab 1",
  "current_location_id": "MAIN_ENTRANCE"
}
```

---

## 📱 Connecting & Building the Android App

1. Open the `Workshop-2` root folder in **Android Studio** and let Gradle sync (uses [`app/build.gradle.kts`](app/build.gradle.kts)).
2. **Important:** [`ApiService.kt`](app/src/main/java/com/example/aiguidance_bot/data/ApiService.kt) reads `BuildConfig.WORKSHOP_BACKEND_URL` from `workshopBackendUrl` in [`gradle.properties`](gradle.properties). **Update `workshopBackendUrl` before building** to point to your own backend:
   - **Same Wi-Fi / LAN:**
     ```properties
     workshopBackendUrl=http://<YOUR_PC_LOCAL_IP>:8000
     ```
     *(Find your IP with `ipconfig` on Windows.)*
   - **Public URL via ngrok:**
     Run `ngrok http 8000` (or update [`scripts/run_ngrok.bat`](scripts/run_ngrok.bat) with your ngrok domain) and set:
     ```properties
     workshopBackendUrl=https://<your-ngrok-domain>
     ```
   - *(Optional)* Set `speechLocale` in [`gradle.properties`](gradle.properties) (defaults to `en-US`).
3. Build & install on an Android device, DAMAN tablet, or emulator (API 23+). See [`RUN_ON_ROBOT.md`](RUN_ON_ROBOT.md) for DAMAN tablet instructions.

---

## 🤖 Humanoid Robot Integration

To integrate this codebase with your humanoid robot platform, see the dedicated **[`docs/ROBOT_INTEGRATION_GUIDE.md`](docs/ROBOT_INTEGRATION_GUIDE.md)**, which documents:
- **Robot IP/Port config:** [`module_1_back_end/backend/core/config.py`](module_1_back_end/backend/core/config.py) (`ROBOT_IP`, `ROBOT_PORT`)
- **Backend navigation handoff:** `handoff` and `route_info` returned by `/api/v1/assistant/query`, `/api/v1/assistant/chat/voice`, and `POST /api/v1/route/`
- **Android 3D map telemetry bridge:** [`RobotNavigationBridge.kt`](app/src/main/java/com/example/aiguidance_bot/telemetry/RobotNavigationBridge.kt) (`onRouteCalculated` JSON with `robot_waypoints`)
- **Hardware base-motion starter:** [`docs/legacy_daman_starter/`](docs/legacy_daman_starter/README_FOR_STUDENTS.txt) (`DamanRobotController.kt`, `robot_control.py`)

---

## 📡 Key API Endpoints

Full request/response JSON schemas are documented in [`module_1_back_end/docs/api_contract.md`](module_1_back_end/docs/api_contract.md).

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/v1/health` | Service health status check |
| `POST` | `/api/v1/assistant/query` | Text query → AI reply, intent, `handoff`, and `route_info` |
| `POST` | `/api/v1/assistant/chat/voice` | Multipart audio upload → Whisper STT + AI guidance/route |
| `POST` | `/api/v1/assistant/stt` | Standalone Speech-to-Text audio transcription |
| `POST` | `/api/v1/assistant/reset` | Reset dialogue context for a specific `session_id` |
| `GET` | `/api/v1/destinations/` | List or search campus destinations (`?query=...`) |
| `GET` | `/api/v1/destinations/{destination_id}` | Retrieve specific destination details |
| `POST` | `/api/v1/route/` | Compute shortest indoor route (`start_id`, `destination_id`) |
| `POST` / `GET` | `/api/v1/recommend/` | Ranked campus destination recommendations |

---

## 🧪 Running Tests & Verification

From the repository root (`Workshop-2/`):

```powershell
# Recommendation engine unit tests
python -m AI.recommendation.tests.test_recommendation

# Backend routing & assistant verification tests
python -m unittest tests/test_all_locations_directions.py
python -m unittest tests/test_nearest_toilet.py
python -m unittest tests/test_stairs_priority.py

# Map / robot simulation & chat parity tests (requires Node.js 18+)
python -m unittest tests/test_map_robot_simulation.py
python -m unittest tests/test_map_chat_parity.py

# Voice STT benchmark (requires models/ggml-base.bin)
python tests/test_voice_stt.py
```

---

## ⚠️ Common Issues & Troubleshooting

* **`ConnectionRefusedError` or Ollama unavailable:** Ensure Ollama is running and `ollama pull llama3.2:3b` completed.
* **First voice request is slow or STT falls back:** Run `python scripts/setup/download_models.py` so `models/ggml-base.bin` exists locally.
* **Port `8000` already in use:** Run [`scripts/stop_all.bat`](scripts/stop_all.bat) or pass `--port 8080` to `uvicorn` and update `ApiService.kt`.
* **Android cannot reach backend:** Verify Windows Firewall allows port `8000` on Private networks, or use ngrok.
