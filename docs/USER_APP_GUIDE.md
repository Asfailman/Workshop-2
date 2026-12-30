# User App Guide (Robot Chest Tablet — `user` APK)

The **`user` flavor** runs on the robot's chest tablet. It serves as both the **friendly animated face of the robot** and the **interactive campus guidance kiosk**.

---

## 1. First Launch & Permissions
1. Install `app-user-debug.apk` on the robot tablet.
2. Grant **Camera** and **Microphone** permissions when prompted.
3. On startup, the app automatically:
   - Starts the live MJPEG camera stream at `http://<TABLET_IP>:8090/video_feed`.
   - Starts raised-hand gesture watch (`HandGestureDetector` on Android 7.0+ / `API 24+`).
   - Enters the full-screen **Patrol / Path** screen.

---

## 2. All 6 Full-Screen Tablet States

| State | Visual on Chest Tablet | What Happens |
|---|---|---|
| **`PATROLLING`** *(Path Screen)* | Full-screen blinking cyan eyes + floating camera preview & detection status bar at top + subtle **Chat** pill | Speaks welcome prompt periodically, watches for raised hands, streams camera to Admin/backend. Visitors can see their hand in the top preview box. |
| **`APPROACHING`** *(Coming to You!)* | Full-screen happy arched cyan eyes, `"Coming to you!"`, giant red **STOP** button | Remains visible until the robot **physically stops** moving near the user (or the user taps **STOP** for instant dual-stop on hardware + backend). |
| **`SPEAKING`** *(Speaking Tour)* | **Walking:** blinking eyes + `"Speaking Tour"`. **At info point:** pulsing cyan eyes + waveform + large live spoken text card | Opens full-screen automatically when Admin taps **Start Speak**. Switches back to the moving path screen automatically as soon as each stop's speech finishes. |
| **`CHARGING`** *(Back to Charger)* | Full-screen sleepy amber eyes + floating `Zzz` + `"Come to sleep"` + beep pill | Speaks `"Come to sleep"` once and plays a repeating beep (`ToneGenerator`) until docking completes, or until Admin taps **Return** / **Stop** / **Cancel**. |
| **`RETURNING`** | Calm blinking cyan eyes + spinner (`"Returning to patrol"`) | Shown while navigating back to the recorded patrol path after a conversation. |
| **`CHATBOT`** | Standard conversational chat UI with 30s idle countdown bar | Visitors can ask questions by typing or voice push-to-talk; returns to patrol automatically when idle or after saying thank you. |

---

## 3. Using the Chatbot
- **Text chat:** Type a destination or question (e.g., *"Where is AI Lab 1?"*, *"Nearest toilet"*, *"Tandas terdekat"*).
- **Voice push-to-talk:** Hold the **microphone button**, speak clearly, then release to transcribe via Whisper STT and receive a spoken + written reply.
- **Language switch:** Toggle between **`AUTO`**, **`EN`**, and **`BM`**.
- **Online/Offline badge:** Green dot means connected to the FastAPI backend; offline mode automatically falls back to `LocalFallbackResponder` for common campus queries.

---

## 4. 3D Floor Map & Expiring QR Share
1. Ask for directions to any room, lab, office, or toilet.
2. Tap **Open 3D Map** to inspect the animated route on `ftmk_map.html`.
3. Tap **QR** to generate a scannable QR code link that opens the same 3D route on any visitor's phone over mobile data.
4. Links automatically expire after **30 minutes**.
