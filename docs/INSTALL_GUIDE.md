# Installation & Setup Guide

Step-by-step instructions to install and run the **AI Guidance Bot** backend, AI models, optional simulator, and dual Android apps (`user` and `admin`).

---

## 1. Prerequisites

| Tool | Version / Notes |
|---|---|
| **Python** | `3.10+` |
| **Git** | Latest |
| **Node.js** | `18+` (for 3D map & QR expiry verification scripts) |
| **Ollama** | Latest — [ollama.com](https://ollama.com) |
| **Android Studio** | Ladybug or newer, **JDK 17–21**, **Android SDK Platform 35** (`minSdk = 23`) |
| **Optional** | Docker Desktop, ngrok, NVIDIA CUDA 12 GPU (for fast `faster-whisper` STT & YOLO11-Pose) |

---

## 2. Clone & Install Backend Dependencies

```powershell
git clone https://github.com/Asfailman/Workshop-2.git
cd Workshop-2

python -m venv venv

# Windows PowerShell
.\venv\Scripts\Activate.ps1
# (If blocked: Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass)
# macOS / Linux:
# source venv/bin/activate

pip install --upgrade pip
pip install -r requirements.txt
```

### Optional: Long-Range YOLO11-Pose Gesture Environment (`venv-pose`)
If you have an NVIDIA GPU and want long-range wave/hand-raise detection on the backend:

```powershell
python -m venv venv-pose
.\venv-pose\Scripts\Activate.ps1
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124
pip install ultralytics>=8.3.0 opencv-python>=4.9.0 requests
```

---

## 3. Install LLM & Speech-to-Text Models

### Ollama LLM (`llama3.2:3b`)
```powershell
ollama pull llama3.2:3b
```
Test the AI module standalone:
```powershell
python -m AI.main
```

### Whisper STT Models
```powershell
# Default fast CPU fallback (models/ggml-base.bin, ~148 MB)
python scripts/setup/download_models.py

# Optional: also download turbo model (~574 MB)
python scripts/setup/download_models.py --all

# Optional: pre-cache faster-whisper `small` for CUDA GPUs
python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu')"
```

---

## 4. Run the FastAPI Backend

Choose **one** option:

### Option A — Python Runner (Recommended)
```powershell
python scripts/run_backend.py
```

### Option B — Windows Batch Scripts
- `scripts/run_backend.bat` — starts backend on `:8000`
- `scripts/run_all.bat` — starts backend + ngrok tunnel
- `scripts/status_check.bat` / `scripts/stop_all.bat` — check or stop processes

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

Verify the server:
- Health: `http://127.0.0.1:8000/api/v1/health`
- Swagger API Docs: `http://127.0.0.1:8000/docs`

> **Windows Firewall:** Allow inbound TCP port `8000` on Private networks so the robot tablet and admin phone can reach your PC over Wi-Fi.

---

## 5. Configure & Build Both Android APKs (`user` & `admin`)

Edit [`gradle.properties`](../gradle.properties) in the project root:

```properties
# PC FastAPI backend URL (use LAN IPv4 for real devices, 10.0.2.2 for emulator)
workshopBackendUrl=http://<YOUR_PC_LAN_IP>:8000

# GitHub Pages URL for 30-minute expiring 3D map QR links
publicMapUrl=https://<username>.github.io/<repo>/

# Physical Reeman Bigman robot HTTP API
robotBridgeUrl=http://192.168.0.238
robotSimulationMode=false

# For local mock simulator instead:
# robotBridgeUrl=http://10.0.2.2:8088
# robotSimulationMode=true
```

Build both APKs:
```powershell
$env:JAVA_HOME = "C:\Users\user\.jdks\jbr-21.0.11"
.\gradlew.bat :app:testUserDebugUnitTest assembleUserDebug assembleAdminDebug
```

Outputs:
- **User APK (Robot Chest Tablet):** `app/build/outputs/apk/user/debug/app-user-debug.apk`
- **Admin APK (Operator Device):** `app/build/outputs/apk/admin/debug/app-admin-debug.apk`

---

## 6. Deploy Public 3D Map (GitHub Pages)

1. On GitHub, go to **Settings → Pages → Build and deployment → Source → GitHub Actions**.
2. Push changes in `app/src/main/assets/ftmk_map.html` or `ftmk_map.geojson` to `main`.
3. Workflow `.github/workflows/deploy-map-pages.yml` automatically publishes the map.
4. Set `publicMapUrl` in `gradle.properties` to your Pages URL and rebuild the APK.
