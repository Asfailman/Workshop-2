# Run Campus Bot on the Physical DAMAN Robot

## 1. Prerequisites
1. **Android Studio** with **Android SDK Platform 35** and **JDK 17–21** (`minSdk = 23` for the DAMAN Android 6.0+ chest tablet).
2. **Python 3.10+** and **Ollama** on the backend PC:
   ```powershell
   python -m pip install -r requirements.txt
   ollama pull llama3.2:3b
   ```
3. Connect the **physical Reeman Bigman robot** (`192.168.0.238`, port `80`), the **backend PC**, and your **Admin phone** to the **same Wi-Fi / hotspot**.

## 2. Start the Backend (Hardware Mode)
In PowerShell from the repository root (`ROBOT_MODE=hardware`, `ROBOT_IP=192.168.0.238`, `ROBOT_PORT=80`, `ROBOT_PROTOCOL=reeman` are already the defaults in `config.py`):
```powershell
$env:ROBOT_MODE = "hardware"
$env:ROBOT_IP = "192.168.0.238"
$env:ROBOT_PORT = "80"
$env:ROBOT_PROTOCOL = "reeman"
python scripts/run_backend.py
```
Verify health at `http://localhost:8000/api/v1/health` and robot reachability at `http://localhost:8000/api/v1/robot/status`.

*(Optional for 270° LiDAR / ultrasonic patrol avoidance directly from the robot's Linux ROS system: run `docs/legacy_daman_starter/ros_obstacle_bridge.py` on the robot's Linux base.)*

## 3. Configure `gradle.properties` & Build Both APKs
In root [`gradle.properties`](gradle.properties):
```properties
workshopBackendUrl=http://<YOUR_PC_LAN_IP>:8000
robotBridgeUrl=http://192.168.0.238
robotSimulationMode=false
```
Build both flavors:
```powershell
$env:JAVA_HOME = "C:\Users\user\.jdks\jbr-21.0.11"
.\gradlew.bat assembleUserDebug assembleAdminDebug
```

## 4. Install & Run
1. **Robot Chest Tablet (`user` APK)**:
   - Install `app/build/outputs/apk/user/debug/app-user-debug.apk`.
   - Allow **Microphone** and **Camera** permissions.
   - On the **full-screen Path screen (`PATROLLING`)**, the robot shows large blinking cyan eyes with a floating **live camera preview & raised-hand navigator** at the top, speaks *"Hi, welcome to FAIX. Raise your hand to call me."* (with `SpeechSanitizer` stripping emojis/symbols), streams its front camera on `http://<TABLET_IP>:8090/video_feed`, and runs `ObstacleFrameAnalyzer` during patrol.
   - When summoned, the full-screen **`"Coming to you!"`** screen stays visible until the robot physically stops (or the visitor taps the giant red **STOP** button).
   - When **Start Speak** is tapped on Admin, the chest tablet opens full-screen **Speaking Tour** mode: animated eyes while moving between stops, live waveform + large spoken text card at each info point, then automatically returns to the moving view once speech finishes.
   - When **Return to Charger** is tapped on Admin, the chest tablet shows the full-screen **`"Come to sleep"`** amber sleepy-eyes screen with repeating beep until docked; tapping **Return** on Admin switches straight back to the Path screen.
   - *Note:* MediaPipe Open-Palm summon requires Android 7.0+ (`API 24+`); on Android 6.0 tablets, camera streaming and obstacle detection still run automatically.
2. **Admin Phone / Tablet (`admin` APK)**:
   - Install `app/build/outputs/apk/admin/debug/app-admin-debug.apk`.
   - Tap **URL** and enter:
     - **Robot Tablet Camera URL**: `http://<TABLET_IP>:8090/video_feed` (auto-reloads & reconnects every 3s)
     - **Robot Bridge Control URL**: `http://192.168.0.238` *(or `http://<PC_IP>:8088` in simulation)*
     - **FastAPI Backend URL**: `http://<PC_IP>:8000` *(or your `ngrok` URL)*
   - Tap **Map** to toggle the **2D Mini-Map** showing live `(x, y)` pose, `1sq` scale, total distance, `0,0` origin, and the `A` start position of your recorded patrol.
   - Use **● Record** → **Closed-Loop Patrol (`A → B → C → D → A`)** and drive with **Front / Back / Left / Right**, then tap **■ Close Loop** to auto-connect `D → A`.
   - Use **▶ Patrol / ■ Stop** to start/stop repeating a saved loop, and **E-STOP** (with the physical Emergency Stop Switch within reach) to halt all movement immediately.
