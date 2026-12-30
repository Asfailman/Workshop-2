# AI Guidance Bot (Workshop 2)

An intelligent conversational guidance and campus navigation system for **FTMK / FAIX, Universiti Teknikal Malaysia Melaka (UTeM)** combining a **Kotlin Android mobile client**, an **Ollama + Whisper Speech-to-Text AI pipeline**, and a **FastAPI backend microservice** designed for **humanoid robot integration**.

> **New here or reviewing the project?** Browse our complete guides:
> - **[`docs/PROJECT_OVERVIEW.md`](docs/PROJECT_OVERVIEW.md)** — Full architecture, tech stack & feature catalog
> - **[`docs/INSTALL_GUIDE.md`](docs/INSTALL_GUIDE.md)** — Step-by-step installation (Backend, AI, Docker, Android, Pages)
> - **[`docs/USER_APP_GUIDE.md`](docs/USER_APP_GUIDE.md)** — Chest tablet (`user` APK) & all 6 full-screen robot states
> - **[`docs/ADMIN_APP_GUIDE.md`](docs/ADMIN_APP_GUIDE.md)** — Admin app (`admin` APK), SLAM editor, speed, tours & charging
> - **[`docs/TESTING_AND_TROUBLESHOOTING.md`](docs/TESTING_AND_TROUBLESHOOTING.md)** — Verification commands & troubleshooting
> - **[`SETUP_GUIDE.md`](SETUP_GUIDE.md)** & **[`RUN_ON_ROBOT.md`](RUN_ON_ROBOT.md)** — Quick setup & physical robot checklist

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
1. **[`app/`](app/build.gradle.kts)** — Android app (**Campus Bot**, `compileSdk = 35`, `minSdk = 23` for DAMAN Android 6.0+, `targetSdk = 35`, Java 11, AGP `8.7.3`, Kotlin `2.0.21`, Gradle `8.9`) with two build flavors:
   - **`user` flavor (`assembleUserDebug`)**: Runs on the DAMAN robot's chest tablet (`MainActivity` auto-starts `TabletCameraStreamer` MJPEG stream on `:8090/video_feed` and `HandGestureDetector` open-palm summon up to 6m, `SpeechSanitizer` clean TTS, `AUTO`/`EN`/`BM` bilingual toggle, `● Online`/`● Offline` health indicator with `LocalFallbackResponder`, Whisper push-to-talk, `ObstacleFrameAnalyzer`, 3D floor map [`ftmk_map.html`](app/src/main/assets/ftmk_map.html), and [`DamanRobotController.kt`](app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt)).
   - **`admin` flavor (`assembleAdminDebug`)**: Runs on the operator's phone/tablet ([`RobotCameraActivity.kt`](app/src/main/java/com/example/aiguidance_bot/ui/RobotCameraActivity.kt)) with auto-reconnecting live robot camera view, toggleable **2D Mini-Map** ([`MiniMapView.kt`](app/src/main/java/com/example/aiguidance_bot/ui/MiniMapView.kt)) showing live pose/scale/distance/`A` start marker, **Closed-Loop Patrol Recording (`A → B → C → D → A`)** & point-to-point route recording, **`▶ Patrol` / `■ Stop`**, **`E-STOP`**, press-and-hold driving, and 3 runtime-adjustable URLs (Camera, Bridge, FastAPI Backend).
2. **[`module_1_back_end/`](module_1_back_end/readme.md)** — FastAPI server exposing query, voice STT, routing, destination lookup, recommendation, patrol loop, and obstacle-avoidance endpoints.
3. **[`AI/`](AI/README.md)** — `NLPModule` (Ollama `llama3.2:3b`), `CampusNLP` (STT phonetic repair + entity extraction), and `RecommendationEngine`.
4. **[`models/`](models/README.md)** — Local Whisper.cpp `.bin` model weights (downloaded via script, excluded from Git).
5. **[`scripts/`](scripts/run_backend.py)** — Windows `.bat` launchers, Python runner, `mock_daman_bridge.py` (2D simulator + 270° LiDAR sensor simulation on `:8088`), and `setup/download_models.py`.
6. **[`docs/`](docs/ROBOT_INTEGRATION_GUIDE.md)** — Humanoid robot integration guide, [`REEMAN_ROBOT_API_REFERENCE.md`](docs/REEMAN_ROBOT_API_REFERENCE.md), and [`docs/legacy_daman_starter/`](docs/legacy_daman_starter/README_FOR_STUDENTS.txt) hardware starter files (including `ros_obstacle_bridge.py` for 270° LiDAR/ultrasonic).
7. **[`tests/`](tests/test_map_robot_simulation.py)** — Voice STT, obstacle avoidance, DAMAN simulator, map simulation, chat parity, and routing tests (`pytest` / `unittest`).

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
4. **Android Studio** (Ladybug or newer recommended) with **JDK 17–21** as the Gradle JDK and **Android SDK Platform 35** (`minSdk = 23` for DAMAN Android 6.0+ tablet compatibility). See [`RUN_ON_ROBOT.md`](RUN_ON_ROBOT.md) for dual-APK (`user` / `admin`) setup steps.
5. *(Optional for containerized backend)* **Docker Desktop** (or Docker Engine + Docker Compose) — easiest way to share and run the FastAPI + AI backend without manual Python setup.
6. *(Optional for mobile testing over mobile data)* **ngrok** — download from [ngrok.com](https://ngrok.com).
7. *(Optional for GPU-accelerated STT)* **NVIDIA GPU + CUDA 12 runtime** (auto-detected by [`stt_service.py`](module_1_back_end/backend/services/stt_service.py)).

---

## 🐳 Quick Start with Docker (Recommended for Sharing Backend + AI)

Use [`Dockerfile`](Dockerfile) and [`docker-compose.yml`](docker-compose.yml) to run the FastAPI backend and AI module without installing Python dependencies locally.

> **Note:** The Android app (`app/`) still needs to be built/installed as an `.apk` on the Android device/robot. The `models/` directory is mounted as a Docker volume so large Whisper weights aren't baked into the image.

### 1. Make sure Ollama & Whisper models are ready
1. Start **Ollama** on your host machine and pull the model (if not already pulled):
   ```powershell
   ollama pull llama3.2:3b
   ```
2. *(Optional, for CPU Whisper fallback)* Download `models/ggml-base.bin` into `./models/`:
   ```powershell
   python scripts/setup/download_models.py
   ```
   *(You can skip this if you only need text chat or if someone already shared the `models/` folder with you.)*

### 2. Build & Start the Backend Container
From the repository root (`Workshop-2/`):

```powershell
docker compose up --build -d
```

- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **Health Check:** `http://127.0.0.1:8000/api/v1/health`
- **View logs:** `docker compose logs -f backend`
- **Stop container:** `docker compose down`

### 3. (Optional) Override Robot IP / Simulation Mode or Run Ollama in Docker
- **Simulation mode** (no physical robot):
  ```powershell
  $env:ROBOT_MODE="simulation"; $env:ROBOT_PROTOCOL="daman"; $env:ROBOT_IP="host.docker.internal"; $env:ROBOT_PORT="8088"; docker compose up -d
  ```
- **Run Ollama inside Docker too** (if Ollama is not installed on the host):
  ```powershell
  $env:OLLAMA_HOST="http://ollama:11434"; docker compose --profile with-ollama up -d
  docker exec -it workshop2-ollama ollama pull llama3.2:3b
  ```
- **Connect Android app on the robot:** Ensure Windows Firewall allows port `8000` on Private networks so the robot tablet can reach `http://<YOUR_PC_LOCAL_IP>:8000`.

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

## 📱 Connecting & Building the Dual-APK Android Apps (`user` & `admin`)

1. Open the `Workshop-2` root folder in **Android Studio** and let Gradle sync (uses [`app/build.gradle.kts`](app/build.gradle.kts) with AGP `8.7.3` / Kotlin `2.0.21` / Gradle `8.9`).
2. **Configure [`gradle.properties`](gradle.properties) before building**:
   - **Backend URL (`workshopBackendUrl`)**:
     ```properties
     workshopBackendUrl=http://<YOUR_PC_LOCAL_IP>:8000
     # Or public ngrok URL:
     # workshopBackendUrl=https://<your-ngrok-domain>
     ```
   - **Robot Bridge URL (`robotBridgeUrl`) & Mode (`robotSimulationMode`)**:
     ```properties
     # Physical Reeman Bigman robot (default port 80 SLAM HTTP API: 192.168.0.238):
     robotBridgeUrl=http://192.168.0.238
     robotSimulationMode=false
     # Or Android Emulator -> PC mock DAMAN BridgeServer simulator:
     # robotBridgeUrl=http://10.0.2.2:8088
     # robotSimulationMode=true
     ```
   - *(Optional)* Set `robotCameraUrl=` (defaults to runtime **URL** dialog in the Admin app pointing to `http://<TABLET_IP>:8090/video_feed`) and `speechLocale=en-US`.
   - **Public 3D Map URL (`publicMapUrl`) for QR Code Sharing** (30-minute expiring web link):
     1. In GitHub, open **Settings → Pages → Build and deployment → Source** and choose **GitHub Actions**. (The workflow [`.github/workflows/deploy-map-pages.yml`](.github/workflows/deploy-map-pages.yml) publishes [`app/src/main/assets/ftmk_map.html`](app/src/main/assets/ftmk_map.html) and `ftmk_map.geojson` automatically on push to `main`.)
     2. Set your GitHub Pages URL in `gradle.properties`:
        ```properties
        publicMapUrl=https://<username>.github.io/<repo>/
        ```
3. **Build & Test from Command Line** (or select `userDebug` / `adminDebug` in Android Studio Build Variants):
   ```powershell
   $env:JAVA_HOME = "C:\Users\user\.jdks\jbr-21.0.11"
   .\gradlew.bat testUserDebugUnitTest assembleUserDebug assembleAdminDebug
   ```
   - Install **`user` APK** (`app/build/outputs/apk/user/debug/`) on the **DAMAN chest tablet**.
   - Install **`admin` APK** (`app/build/outputs/apk/admin/debug/`) on your **Admin phone/tablet**.
   - See [`RUN_ON_ROBOT.md`](RUN_ON_ROBOT.md) for step-by-step robot & simulator usage.

---

## 🤖 Humanoid Robot Integration & Ports

| Service / Component | Default Port | Purpose |
|---|---|---|
| **FastAPI Backend** (`scripts/run_backend.py`) | `8000` | AI chat, Whisper STT, routing, patrol loop, `/api/v1/robot/obstacle` |
| **Robot SLAM / BridgeServer** (physical Reeman `192.168.0.238:80` or `scripts/mock_daman_bridge.py` on `:8088`) | `80` / `8088` | Base wheel control, SLAM navigation, E-stop, `/sensors/obstacle` |
| **Tablet Camera MJPEG Streamer** (`TabletCameraStreamer.kt` in `user` APK) | `8090` | Streams chest tablet front camera at `http://<TABLET_IP>:8090/video_feed` |

For full protocol details, ROS 270° LiDAR bridge (`ros_obstacle_bridge.py`), and simulator walkthrough, see **[`docs/ROBOT_INTEGRATION_GUIDE.md`](docs/ROBOT_INTEGRATION_GUIDE.md)**.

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
| `GET` | `/api/v1/robot/status` | Probe BridgeServer (`:8088`) reachability and mode |
| `POST` | `/api/v1/robot/plan` / `dispatch` / `stop` | Plan, execute, or emergency-stop DAMAN base commands |
| `POST` | `/api/v1/robot/patrol/start` / `stop` | Start/stop recorded closed-loop patrol with obstacle avoidance |
| `POST` | `/api/v1/robot/obstacle` | Report front obstacle from tablet camera or external sensor |
| `POST` | `/api/v1/robot/summon` / `return` | Summon robot to user and return to saved patrol path |

---

## 🧪 Running Tests & Verification

From the repository root (`Workshop-2/`):

```powershell
# Full pytest suite for robot simulation, obstacle avoidance, route recording, and handoff docs
python -m pytest tests/test_daman_simulation.py tests/test_admin_route_recording.py tests/test_vision_obstacle_avoidance.py tests/test_obstacle_avoidance.py tests/test_handoff_docs_and_deps.py tests/test_map_robot_simulation.py tests/test_daman_ngrok_config.py -v

# Recommendation engine unit tests
python -m AI.recommendation.tests.test_recommendation

# Backend routing, chatbot, STT, & map verification tests
python -m unittest tests/test_all_locations_directions.py
python -m unittest tests/test_nearest_toilet.py
python -m unittest tests/test_stairs_priority.py
python -m unittest tests/test_map_chat_parity.py
python -m pytest tests/test_chatbot_full.py tests/test_stt_sensitivity.py tests/test_ui_features.py -v

# Node.js 3D map & Android 6 compatibility verification scripts
node scripts/verify_ftmk_map_android6.js
node scripts/verify_geojson_parity.js
node scripts/verify_stair_priority.js
node scripts/verify_stair_visibility.js

# Voice STT benchmark (requires models/ggml-base.bin)
python tests/test_voice_stt.py

# Android unit tests & dual-APK builds
$env:JAVA_HOME = "C:\Users\user\.jdks\jbr-21.0.11"
.\gradlew.bat testUserDebugUnitTest testAdminDebugUnitTest assembleUserDebug assembleAdminDebug
```

---

## ⚠️ Common Issues & Troubleshooting

* **`ConnectionRefusedError` or Ollama unavailable:** Ensure Ollama is running and `ollama pull llama3.2:3b` completed.
* **First voice request is slow or STT falls back:** Run `python scripts/setup/download_models.py` so `models/ggml-base.bin` exists locally.
* **Port `8000` already in use:** Run [`scripts/stop_all.bat`](scripts/stop_all.bat) or pass `--port 8080` to `uvicorn` and update `ApiService.kt`.
* **Android cannot reach backend:** Verify Windows Firewall allows port `8000` on Private networks, or use ngrok.
