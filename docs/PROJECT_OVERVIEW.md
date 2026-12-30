# Project Overview — AI Guidance Bot (Workshop 2)

An AI-powered campus guidance and autonomous robot navigation system developed for **FTMK / FAIX, Universiti Teknikal Malaysia Melaka (UTeM)**. It connects a **bilingual Android chest-tablet app**, an **Android Admin control app**, a **FastAPI backend**, a **local Ollama + Whisper AI pipeline**, and the **Reeman Bigman humanoid robot** (plus a full local 2D simulator).

---

## Documentation Map

| Guide | Who It's For |
|---|---|
| [`README.md`](../README.md) | Quick entry point & repo summary |
| [`docs/PROJECT_OVERVIEW.md`](PROJECT_OVERVIEW.md) | Architecture, modules, tech stack, and feature catalog |
| [`docs/INSTALL_GUIDE.md`](INSTALL_GUIDE.md) | Clean setup from scratch (Backend, AI, Docker, Android, GitHub Pages) |
| [`docs/USER_APP_GUIDE.md`](USER_APP_GUIDE.md) | Using the robot's chest tablet (`user` APK) & all 6 full-screen states |
| [`docs/ADMIN_APP_GUIDE.md`](ADMIN_APP_GUIDE.md) | Using the operator phone/tablet (`admin` APK), SLAM editor, speed & tours |
| [`docs/TESTING_AND_TROUBLESHOOTING.md`](TESTING_AND_TROUBLESHOOTING.md) | Running all test suites & fixing common issues |
| [`RUN_ON_ROBOT.md`](../RUN_ON_ROBOT.md) | Hardware checklist for running on the physical Reeman robot |
| [`docs/ROBOT_INTEGRATION_GUIDE.md`](ROBOT_INTEGRATION_GUIDE.md) | Navigation payload & bridge seams for hardware integration |
| [`docs/REEMAN_ROBOT_API_REFERENCE.md`](REEMAN_ROBOT_API_REFERENCE.md) | Reeman Bigman HTTP/SLAM API reference |

---

## System Architecture

```text
┌───────────────────────────┐        ┌───────────────────────────┐
│   Admin Android App       │        │   User / Chest Tablet App │
│   (app/, `admin` flavor)  │        │   (app/, `user` flavor)   │
│  • RobotCameraActivity    │        │  • MainActivity (Chat/UI) │
│  • SlamMapActivity        │        │  • Full-Screen RobotEyes  │
│  • Speed & Save Points    │        │  • Camera MJPEG (:8090)   │
└─────────────┬─────────────┘        │  • 3D Map + 30m QR Share  │
              │ HTTP / JSON          └─────────────┬─────────────┘
              ▼                                    │ HTTP / Audio / Polling
┌──────────────────────────────────────────────────▼─────────────┐
│                  FastAPI Backend (`:8000`)                     │
│                  (module_1_back_end/)                          │
│  • Assistant & Dijkstra Routing   • Whisper STT Service        │
│  • Reeman Loop & Speaking Tour    • Camera Gesture Summon      │
│  • Charge Screen State            • Named Save Points          │
└─────────────┬────────────────────────────────────┬─────────────┘
              │ Python                             │ HTTP SLAM API
              ▼                                    ▼
┌───────────────────────────┐        ┌───────────────────────────┐
│   AI / NLP Module (AI/)   │        │  Reeman Bigman Robot (:80)│
│  • Ollama (`llama3.2:3b`) │        │  (or Mock Bridge `:8088`) │
│  • CampusNLP & Rec Engine │        │  • LiDAR / Pose / Nav     │
└───────────────────────────┘        └───────────────────────────┘
```

---

## Core Features

### 1. Conversational Campus Assistant
- Bilingual **English & Bahasa Melayu** (`AUTO` / `EN` / `BM`) powered by **Ollama `llama3.2:3b`**.
- Phonetic/typo repair for Malaysian English and campus terms (`CampusAutoCorrector`, `CampusSpeechCorrector`).
- Offline resilience via `LocalFallbackResponder` when the backend is unreachable.
- Clean TTS output via `SpeechSanitizer` (strips emojis/markdown before speaking).

### 2. Speech-to-Text (STT)
- Push-to-talk voice recording (`WavRecorder`) sent to `/api/v1/assistant/chat/voice`.
- Uses **`faster-whisper` (`small`, `float16`)** automatically on NVIDIA CUDA GPUs, with fast CPU fallback to **`pywhispercpp` (`ggml-base.bin`)**.

### 3. Interactive 3D Campus Map & 30-Minute Expiring QR Share
- Standalone WebView 3D floor map (`app/src/main/assets/ftmk_map.html` + `ftmk_map.geojson`) compatible with **Android 6.0+ (`minSdk = 23`)**.
- Generates a **30-minute expiring QR link** pointing to the GitHub Pages deployment (no ngrok or PC required for visitors scanning on mobile data).

### 4. Full-Screen Chest Tablet Experience (`user` APK)
Uses `layoutRobotSplash` (immersive sticky full-screen) + animated Canvas `RobotEyesView`:
- **`PATROLLING`:** Full-screen glowing blinking cyan eyes + floating live camera preview & raised-hand navigator card at the top.
- **`APPROACHING`:** Happy arched cyan eyes, `"Coming to you!"`, giant red `STOP` button (dual-stop on hardware + backend). Stays open until the robot actually stops (`saw_active` + `move_base` finished or stationary pose).
- **`SPEAKING`:** Opens full-screen immediately when the admin starts a speaking tour; shows animated eyes while walking between stops, switches to waveform + large live spoken text card at info points, and automatically returns to the moving view once speech finishes.
- **`CHARGING`:** Sleepy amber eyes + `Zzz`, speaks `"Come to sleep"`, and loops a repeating `ToneGenerator` beep until docked/stopped; tapping **Return** on Admin immediately switches back to the path screen.
- **`RETURNING`:** Calm blinking eyes + progress spinner while returning to the recorded path.
- **`CHATBOT`:** Full chat UI with 30-second idle countdown to return to patrol.

### 5. Raised-Hand Gesture Summon & Obstacle Detection
- On-device **MediaPipe HandGestureDetector** (`API 24+`) + **MoveNet / SSD MobileNet** obstacle analysis.
- Optional backend **YOLO11-Pose + ByteTrack** long-range summon service (streams chest tablet camera from `:8090/video_feed`).

### 6. Admin Control & SLAM Operations (`admin` APK)
- Live robot camera view with auto-reconnect and press-and-hold manual teleop.
- Adjustable **manual & path speed controls** (`dialog_robot_speed.xml`).
- **SLAM Map Editor** (`SlamMapActivity`): Build/Navi modes, named save points for loop & speaking tours, virtual walls, relocalization, charging dock trigger, **Return to Path**, and **E-STOP**.

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Android** | Kotlin `2.0.21`, AGP `8.7.3`, Gradle `8.9`, `compileSdk 35`, `minSdk 23`, OkHttp, CameraX, MediaPipe, TensorFlow Lite |
| **Backend** | Python `3.10+`, FastAPI, Uvicorn, Pydantic v2, Requests, HTTPX, python-dotenv |
| **AI / Voice** | Ollama (`llama3.2:3b`), `faster-whisper`, `pywhispercpp`, `SpeechRecognition`, optional `ultralytics` YOLO11-Pose |
| **Maps & Web** | HTML/CSS/JS 3D floor map, GeoJSON, GitHub Actions → GitHub Pages |
| **Testing** | Python `unittest` & `pytest`, JUnit 4, Node.js verification scripts |
