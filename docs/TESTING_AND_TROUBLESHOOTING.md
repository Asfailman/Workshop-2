# Testing & Troubleshooting Guide

---

## 1. Automated Test Commands

Run from the repository root (`Workshop-2/`):

### Backend & Robot Screen Tests (`unittest` — no extra deps needed)
```powershell
.\venv\Scripts\python.exe -m unittest tests/test_tablet_screen_states.py -v
.\venv\Scripts\python.exe -m unittest tests/test_all_locations_directions.py
.\venv\Scripts\python.exe -m unittest tests/test_nearest_toilet.py
.\venv\Scripts\python.exe -m unittest tests/test_stairs_priority.py
.\venv\Scripts\python.exe -m unittest tests/test_map_chat_parity.py
```

### Extended Backend Tests (if `pytest` is installed)
```powershell
python -m pytest tests/test_daman_simulation.py tests/test_admin_route_recording.py tests/test_vision_obstacle_avoidance.py tests/test_obstacle_avoidance.py tests/test_handoff_docs_and_deps.py tests/test_map_robot_simulation.py tests/test_daman_ngrok_config.py -v
python -m pytest tests/test_reeman_named_saves.py tests/test_reeman_speed_control.py -v
```

### Android Unit Tests & Dual-Flavor Build
```powershell
.\gradlew.bat :app:testUserDebugUnitTest :app:compileUserDebugKotlin :app:compileAdminDebugKotlin
```
*(Or full APK build: `.\gradlew.bat assembleUserDebug assembleAdminDebug`)*

### Node.js 3D Map & QR Expiry Verification
```powershell
node scripts/verify_qr_share_expiry.js
node scripts/verify_ftmk_map_android6.js
node scripts/verify_geojson_parity.js
node scripts/verify_stair_priority.js
node scripts/verify_stair_visibility.js
```

---

## 2. Common Issues & Fixes

| Symptom | Root Cause / Fix |
|---|---|
| **Chest tablet stays on `"Back to Charger"` after tapping Return** | Make sure the backend is restarted with the latest `module_1_back_end/backend/api/v1/robot.py` where `POST /return` and `POST /reeman/loop/start` clear `returning_to_charge`. |
| **Back to Charger screen never appears** | Verify Admin app is rebuilt with the updated `DamanRobotController.returnToCharge()` (calls backend `POST /api/v1/robot/charge` first) and backend is running with the updated `get_charge_screen_status()` logic. |
| **`"Coming to you!"` closes before robot stops** | Ensure both backend (`_monitor_camera_summon_arrival` checks `saw_active`) and User APK (`handleHandSummon` polls `camera_watch/status`) are updated. |
| **Speaking tour stays stuck on Stop 1 text** | Reinstall the latest User APK so `MainActivity` clears `activeSpeakingEvent` when `speaking_event` becomes `null`. |
| **Camera preview missing on Path screen** | Reinstall the latest User APK (`cardGestureWatch` elevation `28dp` floats above `layoutRobotSplash` during `PATROLLING`). |
| **Android app shows `Offline`** | Check Wi-Fi subnet, Windows Firewall TCP port `8000`, and `workshopBackendUrl` in `gradle.properties`. |
| **Ollama connection refused** | Confirm Ollama is running and `ollama pull llama3.2:3b` completed. |
| **Slow or failed Whisper STT** | Run `python scripts/setup/download_models.py` for `models/ggml-base.bin`. |
| **Gradle `SDK location not found`** | Create `local.properties` with `sdk.dir=...` or set `ANDROID_HOME`. |
| **Gradle `JAVA_HOME is not set`** | Point `JAVA_HOME` to JDK 17–21 (e.g., Android Studio's `jbr-21`). |
