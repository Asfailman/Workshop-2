# Admin App Guide (Operator Device — `admin` APK)

The **`admin` flavor** runs on an operator's phone or tablet to monitor, drive, map, configure speed, and trigger tours or charging on the robot.

---

## 1. Setup & Connection
1. Install `app-admin-debug.apk` on the admin device.
2. Make sure the **Admin device**, **Robot chest tablet**, **Reeman robot**, and **Backend PC** are on the same Wi-Fi/hotspot.
3. Open **Robot Camera** and tap **URL** to configure:
   - **Robot Tablet Camera URL:** `http://<TABLET_IP>:8090/video_feed`
   - **Robot Bridge Control URL:** `http://192.168.0.238` *(or `http://<PC_IP>:8088` in simulation)*
   - **FastAPI Backend URL:** `http://<PC_IP>:8000` *(or your ngrok HTTPS URL)*

---

## 2. Live Camera & Teleop Screen (`RobotCameraActivity`)
- **Live video feed:** Auto-reconnects every 3 seconds if the stream drops.
- **Manual driving:** Press and hold **Forward / Back / Left / Right** (releases immediately to stop).
- **2D Mini-Map:** Toggle **Map** to inspect live pose `(x, y)`, scale, total recorded distance, and start point `A`.
- **Speed Control:** Adjust **manual teleop speed** and **autonomous path speed** (clamped safely to `0.1–0.8 m/s`).
- **Back to Charger (`Return to Charge`):** Calls `POST /api/v1/robot/charge` on the backend first (so the chest tablet immediately shows the full-screen `"Come to sleep"` + repeating beep screen) and sends the robot to `charging_pile`.
- **Direct Dock:** Option for docking when already positioned right in front of the charger (`type = 0`).
- **Return (`btnAdminReturn`):** Calls `POST /api/v1/robot/return`, immediately clears the charging screen, and returns the robot to the path screen.
- **E-STOP:** Halts both direct robot motion and backend patrol/loop immediately.

---

## 3. SLAM Map Editor (`SlamMapActivity`)
Open from the camera screen to manage Reeman maps, patrol loops, and speaking tours:

- **Mode Toggle:** Switch between **Navi Mode** (required for running tours/navigation) and **Build Mode** (mapping/editing).
- **Loop Patrol Tab:**
  - Add path waypoints, reorder/edit/delete points, and save/load **named save points**.
  - Tap **Start Loop** / **Stop Loop** to run persistent multi-point patrols on the backend.
- **Speaking Tour Tab:**
  - Add **Path Points** (at least 2) and **Info Points** (location + spoken script + trigger side/radius).
  - Save, rename, load, or delete **named speaking tour save points**.
  - Tap **Start Speak** → the chest tablet immediately switches to full-screen **Speaking Tour** mode, shows walking eyes between points, displays the live spoken text card + waveform at each info point, and returns to the moving view once each stop finishes speaking.
- **Charging & Relocalization:**
  - Tap the `charging_pile` pin → **Dock Here** to navigate and dock.
  - Use relocalization to sync the robot's pose on the saved map if it drifts.
- **Safety Reminder:** Always keep the physical red Emergency Stop button within reach during autonomous testing.
