# Complete Setup Guide — AI Guidance Bot (Workshop 2)

This guide walks through setting up, running, and verifying **every component** of the **AI Guidance Bot** project from scratch — written for **supervisors, reviewers, and new developers**.

For a high-level overview of the codebase and API endpoints, see [`README.md`](README.md).
For dedicated role-based guides, see [`docs/PROJECT_OVERVIEW.md`](docs/PROJECT_OVERVIEW.md), [`docs/INSTALL_GUIDE.md`](docs/INSTALL_GUIDE.md), [`docs/USER_APP_GUIDE.md`](docs/USER_APP_GUIDE.md), [`docs/ADMIN_APP_GUIDE.md`](docs/ADMIN_APP_GUIDE.md), and [`docs/TESTING_AND_TROUBLESHOOTING.md`](docs/TESTING_AND_TROUBLESHOOTING.md).

---

## 1. System Overview

| Component | Folder | Technology | Role |
|---|---|---|---|
| **Android User App** | `app/` (`user` flavor) | Kotlin, `minSdk = 23`, `compileSdk = 35`, WebView | Runs on the robot tablet: AI chat, voice STT, 3D floor map, hand-gesture summon, QR share dialog |
| **Android Admin App** | `app/` (`admin` flavor) | Kotlin, `minSdk = 23`, `compileSdk = 35` | Runs on operator phone/tablet: live camera stream, 2D mini-map, patrol recording, E-stop |
| **FastAPI Backend** | `module_1_back_end/` | Python 3.10+, FastAPI, Uvicorn, Pydantic | Query/chat API, Whisper STT, Dijkstra campus routing, robot control bridge |
| **AI / NLP Engine** | `AI/` | Ollama (`llama3.2:3b`), `CampusNLP` | Intent detection, slang/typo repair, campus recommendations |
| **Public 3D Web Map** | `app/src/main/assets/ftmk_map.html` | HTML/CSS/JS + embedded GeoJSON | Standalone 3D map deployed to **GitHub Pages** for 30-minute expiring QR links |
| **Robot Simulator** | `scripts/mock_daman_bridge.py` | Python | Local 2D simulator & mock LiDAR bridge for testing without physical robot hardware |
| **Verification Suite** | `tests/`, `scripts/verify_*.js`, `app/src/test/` | `pytest`, `unittest`, Node.js, JUnit 4 | Automated checks for backend, routing, 3D map, Android 6 compatibility, and QR expiry |

---

## 2. Prerequisites

Install the following before starting:

1. **Python 3.10+** — [python.org](https://www.python.org/downloads/)
2. **Git** — [git-scm.com](https://git-scm.com/)
3. **Node.js 18+** — [nodejs.org](https://nodejs.org/) *(required for the 3D map & QR expiry verification scripts)*
4. **Ollama** — [ollama.com](https://ollama.com/) *(local LLM runtime)*
5. **Android Studio** (Ladybug or newer) with:
   - **JDK 17–21** (e.g., Android Studio bundled `jbr-21`)
   - **Android SDK Platform 35** (`compileSdk = 35`, `targetSdk = 35`, `minSdk = 23`)
6. **Optional:**
   - **Docker Desktop** *(easiest way to run the backend without manual Python setup)*
   - **ngrok** *(to expose the backend over mobile data)*
   - **NVIDIA GPU + CUDA 12** *(for GPU-accelerated `faster-whisper` STT)*

---

## 3. Clone the Repository & Python Setup

```powershell
git clone https://github.com/Asfailman/Workshop-2.git
cd Workshop-2

# Create and activate virtual environment
python -m venv venv

# Windows PowerShell
.\venv\Scripts\Activate.ps1
# (If PowerShell blocks scripts, run: Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass)
# Windows Command Prompt
# .\venv\Scripts\activate.bat
# macOS / Linux
# source venv/bin/activate

# Install all required Python dependencies
pip install --upgrade pip
pip install -r requirements.txt
```

> **Optional heavy packages:** `opencv-python`, `ultralytics`, `openai-whisper`, and `vosk` are commented out in [`requirements.txt`](requirements.txt) to keep installation fast. Uncomment them only if you need webcam streaming, YOLOv8, or PyTorch Whisper fallback.

---

## 4. Set Up Ollama (Local LLM)

Install Ollama, ensure it is running in the background, and pull the default model:

```powershell
ollama pull llama3.2:3b
```

*(You can override the model using the `OLLAMA_MODEL` environment variable.)*

Quick check:
```powershell
python -m AI.main
```

---

## 5. Download Whisper Speech-to-Text Models

Model binaries are excluded from Git (see [`.gitignore`](.gitignore)) due to GitHub's 100 MB file limit.

```powershell
# Download the default fast CPU fallback model (models/ggml-base.bin, ~148 MB)
python scripts/setup/download_models.py

# Optional: download all supported whisper.cpp models (includes turbo model ~574 MB)
python scripts/setup/download_models.py --all
```

*(Optional GPU acceleration)* Pre-cache `faster-whisper` `small`:
```powershell
python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu')"
```

---

## 6. Start the FastAPI Backend

Choose **one** of the following methods:

### Option A — Python Runner (Recommended for Local Dev)
```powershell
python scripts/run_backend.py
```

### Option B — Windows Batch Launchers
- [`scripts/run_backend.bat`](scripts/run_backend.bat) — starts backend on port `8000`
- [`scripts/run_all.bat`](scripts/run_all.bat) — starts backend + ngrok tunnel
- [`scripts/status_check.bat`](scripts/status_check.bat) / [`scripts/stop_all.bat`](scripts/stop_all.bat) — check or stop services

### Option C — Manual Uvicorn
```powershell
cd module_1_back_end
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

### Option D — Docker Compose
```powershell
docker compose up --build -d
docker compose logs -f backend
```
To stop:
```powershell
docker compose down
```

### Verify Backend Is Running
- **Health check:** `http://127.0.0.1:8000/api/v1/health`
- **Swagger UI:** `http://127.0.0.1:8000/docs`

---

## 7. Configure & Build the Android Apps (`user` & `admin`)

1. Open the repository root folder in **Android Studio** and let Gradle sync.
2. Edit [`gradle.properties`](gradle.properties) with your environment values:

```properties
# FastAPI Backend URL (your PC's LAN IPv4 address, emulator 10.0.2.2, or ngrok HTTPS URL)
workshopBackendUrl=http://192.168.0.25:8000

# Public 3D Map URL (GitHub Pages) used by the 30-minute expiring QR code feature
publicMapUrl=https://asfailman.github.io/Workshop-2/

# Physical Reeman Bigman robot HTTP API (port 80):
robotBridgeUrl=http://192.168.0.238
robotSimulationMode=false

# For Android Emulator + PC Mock Robot Simulator instead:
# workshopBackendUrl=http://10.0.2.2:8000
# robotBridgeUrl=http://10.0.2.2:8088
# robotSimulationMode=true
```

3. Build and run unit tests via CLI (or select `userDebug` / `adminDebug` in Android Studio):

```powershell
# Adjust JAVA_HOME & ANDROID_HOME to match your machine
$env:JAVA_HOME = "C:\Users\user\.jdks\jbr-21.0.11"
$env:ANDROID_HOME = "C:\Users\user\AppData\Local\Android\Sdk"

.\gradlew.bat :app:testUserDebugUnitTest assembleUserDebug assembleAdminDebug
```

Generated APKs:
- **User APK (Robot tablet):** `app/build/outputs/apk/user/debug/app-user-debug.apk`
- **Admin APK (Operator phone/tablet):** `app/build/outputs/apk/admin/debug/app-admin-debug.apk`

For step-by-step robot deployment instructions, see [`RUN_ON_ROBOT.md`](RUN_ON_ROBOT.md).

---

## 8. Public 3D Map & 30-Minute QR Code Setup (GitHub Pages)

Visitors can scan the **QR** button (next to **Open 3D Map** on direction replies or inside the 3D map screen) to view the route on any phone, tablet, or laptop over mobile data. Links automatically expire after **30 minutes**.

1. In GitHub, open **Settings → Pages → Build and deployment → Source** and choose **GitHub Actions**.
2. Push changes touching `app/src/main/assets/ftmk_map.html` or `ftmk_map.geojson` to `main`.
   - The workflow [`.github/workflows/deploy-map-pages.yml`](.github/workflows/deploy-map-pages.yml) automatically publishes `ftmk_map.html` (as `index.html`) and `ftmk_map.geojson`.
3. Set `publicMapUrl` in [`gradle.properties`](gradle.properties) to your live GitHub Pages URL (e.g. `https://<username>.github.io/<repo>/`) and rebuild the Android APK.

> **Note:** No ngrok tunnel or backend PC is required for visitors to open the 3D map from the QR code.

---

## 9. Robot Hardware vs. Simulation Mode

| Mode | Command / Config | Ports |
|---|---|---|
| **Simulation (no robot needed)** | Run `python scripts/mock_daman_bridge.py` (or `scripts/run_mock_robot.bat`) and set `robotSimulationMode=true`, `robotBridgeUrl=http://10.0.2.2:8088` | Backend `:8000`, Mock Bridge `:8088` |
| **Physical Reeman Bigman** | Set `robotSimulationMode=false`, `robotBridgeUrl=http://192.168.0.238` | Backend `:8000`, Robot SLAM `:80`, Tablet Camera `:8090` |

See [`docs/ROBOT_INTEGRATION_GUIDE.md`](docs/ROBOT_INTEGRATION_GUIDE.md) and [`docs/REEMAN_ROBOT_API_REFERENCE.md`](docs/REEMAN_ROBOT_API_REFERENCE.md) for full protocol details.

---

## 10. Running All Verification Tests

```powershell
# 1. Python backend, routing, chatbot & simulation tests
python -m pytest tests/test_daman_simulation.py tests/test_admin_route_recording.py tests/test_vision_obstacle_avoidance.py tests/test_obstacle_avoidance.py tests/test_handoff_docs_and_deps.py tests/test_map_robot_simulation.py tests/test_daman_ngrok_config.py -v
python -m pytest tests/test_chatbot_full.py tests/test_stt_sensitivity.py tests/test_ui_features.py -v
python -m unittest tests/test_all_locations_directions.py tests/test_nearest_toilet.py tests/test_stairs_priority.py tests/test_map_chat_parity.py

# 2. 3D Map, Android 6 compatibility, GeoJSON parity & 30-min QR expiry checks
node scripts/verify_qr_share_expiry.js
node scripts/verify_ftmk_map_android6.js
node scripts/verify_geojson_parity.js
node scripts/verify_stair_priority.js
node scripts/verify_stair_visibility.js

# 3. Android JVM unit tests (includes MapShareQrHelperTest)
.\gradlew.bat :app:testUserDebugUnitTest
```

---

## 11. Common Issues & Troubleshooting

| Issue | Fix |
|---|---|
| `SDK location not found` in Gradle | Set `ANDROID_HOME` or create `local.properties` with `sdk.dir=C\:\\Users\\<you>\\AppData\\Local\\Android\\Sdk`. |
| `JAVA_HOME is not set` in Gradle | Point `JAVA_HOME` to JDK 17–21 (e.g., Android Studio's `jbr-21`). |
| Ollama connection refused | Start Ollama and verify `ollama pull llama3.2:3b` completed. |
| Port `8000` already in use | Run `scripts/stop_all.bat` or stop the previous Uvicorn process. |
| Android app shows Offline | Ensure PC and tablet are on the same Wi-Fi, Windows Firewall allows port `8000`, and `workshopBackendUrl` matches your PC's IPv4 address (or use ngrok). |
| Phone browser shows old 3D map UI | Wait ~1 min for GitHub Actions to finish deploying, then hard-refresh the page. |

---

## 12. Checklist Before Sending Source Code to Supervisor

All build caches, APKs, logs, `.venv/`, `local.properties`, secrets, and large model weights are excluded by [`.gitignore`](.gitignore). Before zipping or pushing:

1. Check `git status` to make sure no secrets (`.env`, `.jks`, API keys) or debug `.wav` files are staged.
2. Confirm `requirements.txt`, `README.md`, and `SETUP_GUIDE.md` are included.
3. Share the GitHub repository link **plus** the live 3D map demo URL (`https://asfailman.github.io/Workshop-2/`).
