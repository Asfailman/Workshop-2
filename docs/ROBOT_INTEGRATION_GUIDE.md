# Humanoid Robot Integration Guide

This guide explains **where and how to connect the SV/Dr's humanoid robot** to the AI Guidance Bot system (FastAPI backend, Android client, and 3D campus map).

---

## 1. Integration Architecture

```text
User Speech / Text
   │
   ▼
Android App / Robot Kiosk (ApiService.kt)
   │  POST /api/v1/assistant/query  or  /api/v1/assistant/chat/voice
   ▼
FastAPI Backend (module_1_back_end/)
   ├── STTService (Whisper.cpp / faster-whisper)
   ├── AssistantService + NLPModule (Ollama llama3.2:3b) + CampusNLP
   └── RoutingService (Dijkstra on map_geometry.json / campus_map.json)
   │
   ├─► Returns JSON: `handoff` + `route_info` (steps, distances, path_ids)
   │
   └─► Android 3D Map (ftmk_map.html)
          └─► RobotNavigationBridge.kt -> `onRouteCalculated(payloadJson)`
                 │  (total_distance_meters, estimated_escort_seconds, robot_waypoints)
                 ▼
         Humanoid Robot Controller / Bridge Server
         (e.g. ROS2, WebSocket, or HTTP POST http://ROBOT_IP:8088/manual/base)
```

---

## 2. Configuration File

Robot host/port configuration lives in [`module_1_back_end/backend/core/config.py`](../module_1_back_end/backend/core/config.py):

```python
ROBOT_MODE = os.getenv("ROBOT_MODE", "hardware").strip().lower()
ROBOT_IP = os.getenv("ROBOT_IP", "127.0.0.1" if ROBOT_MODE == "simulation" else "192.168.0.238")
ROBOT_PORT = int(os.getenv("ROBOT_PORT", "8088" if ROBOT_MODE == "simulation" else "80"))
ROBOT_PROTOCOL = os.getenv("ROBOT_PROTOCOL", "daman" if ROBOT_MODE == "simulation" else "reeman").strip().lower()
```

Update `ROBOT_IP`, `ROBOT_PORT`, and `ROBOT_PROTOCOL` (via environment variables or `config.py`) to match your humanoid robot's onboard bridge or ROS gateway on the local network. See [`REEMAN_ROBOT_API_REFERENCE.md`](REEMAN_ROBOT_API_REFERENCE.md) for Reeman SLAM HTTP API details.

---

## 3. Seam A: Backend Navigation Payload (`handoff` & `route_info`)

When a user requests navigation (e.g. `"Bring me to AI Lab 1"`), [`POST /api/v1/assistant/query`](../module_1_back_end/docs/api_contract.md) and `POST /api/v1/assistant/chat/voice` return a structured `AssistantQueryResponse` containing `handoff` and `route_info`.

You can also compute routes directly via `POST /api/v1/route/` ([`route.py`](../module_1_back_end/backend/api/v1/route.py)):

```json
{
  "start_id": "MAIN_ENTRANCE",
  "destination_id": "B_B_L2_AI_LAB_1"
}
```

### Key Fields Produced for Robot Execution
- `intent`: `"GUIDANCE_REQUEST"` when navigation is requested.
- `destination_id`: Resolved destination identifier (e.g. `"B_B_L2_AI_LAB_1"`).
- `handoff`:
  - `type`: `"NAVIGATION"` (or `"NAVIGATION_UNAVAILABLE"` if no path exists)
  - `start_id`, `destination_id`, `destination_name`
  - `route`: Full calculated route object
- `route_info` (same structure as `POST /api/v1/route/`):
  - `status`: `"success"`
  - `start`, `destination`, `total_distance` (meters), `estimated_minutes`
  - `path_ids`: Ordered list of topological node IDs
  - `instructions`: Human-readable navigation directions
  - `steps`: Structured list of checkpoints (`step_number`, `node_id`, `type` such as `START`/`CORRIDOR`/`STAIRS`/`BRIDGE`/`ARRIVE`, `building`, `floor`, `distance_meters`, `landmark`)

### Where to Hook Backend Robot Dispatch
In [`module_1_back_end/backend/services/assistant_service.py`](../module_1_back_end/backend/services/assistant_service.py), `AssistantService.handle_query(...)` constructs `handoff` and `route_info`. Your SV/Dr can either:
1. Have the **robot PC poll/call** `POST /api/v1/assistant/query` or `POST /api/v1/route/` directly and translate `route_info["steps"]` / `path_ids` into robot motion goals, **or**
2. Add an async HTTP / ROS2 publisher inside `module_1_back_end/backend/` that forwards `handoff` to `http://{ROBOT_IP}:{ROBOT_PORT}` whenever `intent == "GUIDANCE_REQUEST"`.

---

## 4. Seam B: Android 3D Map Telemetry Bridge (`RobotNavigationBridge.kt`)

When a route is selected or calculated inside the 3D map ([`ftmk_map.html`](../app/src/main/assets/ftmk_map.html)), the WebView dispatches JSON telemetry to Android via `window.AndroidBridge.onRouteCalculated(JSON.stringify(payload))`:

```json
{
  "start_name": "Aras 1: Block A Lobby",
  "destination_id": "A2_E2_2",
  "destination_name": "AI Lab 1",
  "malay_name": "Makmal AI 1",
  "floor": "Aras 2",
  "block": "Block B",
  "room_no": "2",
  "route_mode": "STAIRS",
  "total_distance_meters": 45,
  "estimated_escort_seconds": 38,
  "target_coordinates_pct": { "x": 58.5, "y": 54.0 },
  "robot_waypoints": [
    { "node_id": "HUB_A_CENTER", "segment_distance_m": 4.2, "heading_deg": 90 }
  ]
}
```

Android receives this in [`RobotNavigationBridge.kt`](../app/src/main/java/com/example/aiguidance_bot/telemetry/RobotNavigationBridge.kt):
- Method: `@JavascriptInterface fun onRouteCalculated(payloadJson: String)`
- Extracts `total_distance_meters`, `estimated_escort_seconds`, and `robot_waypoints` (`segment_distance_m`, `heading_deg`).
- Replace or extend the `onTelemetryReceived` callback / log block in `RobotNavigationBridge.kt` to forward waypoint vectors directly to the humanoid robot bridge.

---

## 5. Reference Hardware Starter (`docs/legacy_daman_starter/`)

The folder [`docs/legacy_daman_starter/`](legacy_daman_starter/README_FOR_STUDENTS.txt) contains reference starter code for an HTTP-based humanoid robot bridge (`BridgeServer` listening on port `8088`):
- [`DamanRobotController.kt`](legacy_daman_starter/DamanRobotController.kt) — Android HTTP client posting JSON commands to `POST http://ROBOT_IP:8088/manual/base`
- [`robot_control.py`](legacy_daman_starter/robot_control.py) — Python client (`DamanRobot("192.168.1.50")`) sending `forward`, `backward`, `left`, `right`, `stop`
- [`README_FOR_STUDENTS.txt`](legacy_daman_starter/README_FOR_STUDENTS.txt) — Network, cleartext HTTP, and safety/E-stop rules

### Safety Checklist Before Hardware Testing
1. Never bypass the robot's onboard emergency-stop or obstacle-avoidance logic.
2. Verify both the backend PC, Android device, and robot controller are reachable on the same LAN/Wi-Fi subnet.
3. Notice FTMK multi-floor routes include `STAIRS` transitions — filter or pause autonomous wheeled/legged base dispatch at stair checkpoints unless your humanoid platform supports stair traversal or human handover.
4. Test with low speed and clamped step distances first in an open corridor.

---

## 6. Local Simulation Mode (No DAMAN Tablet Permission Required)

When testing on your PC + Android Emulator without SV permission to run on the physical DAMAN tablet:

1. **Start the Mock DAMAN BridgeServer** on port `8088`:
   ```powershell
   python scripts/mock_daman_bridge.py
   ```
   Open `http://127.0.0.1:8088/` in a browser to view the live 2D pose trail, E-stop control, and command log.
2. **Start the FastAPI Backend** on port `8000` (`ROBOT_MODE` defaults to `"simulation"` targeting `127.0.0.1:8088`):
   ```powershell
   python scripts/run_backend.py
   ```
   Test the new robot endpoints in Swagger (`http://127.0.0.1:8000/docs`):
   - `GET /api/v1/robot/status` — check bridge reachability & simulated state
   - `POST /api/v1/robot/plan` — preview safe DAMAN commands (stops at `STAIRS`)
   - `POST /api/v1/robot/dispatch` — execute planned commands against the mock bridge
   - `POST /api/v1/robot/stop` — send immediate `stop`
   - `POST /api/v1/robot/obstacle` — report front obstacle (`blocked`, `left_clear`, `right_clear`) during patrol
   - `GET /sensors/obstacle` (on mock/ROS bridge) — 270° LiDAR + ultrasonic clearance reading (see [`docs/legacy_daman_starter/ros_obstacle_bridge.py`](legacy_daman_starter/ros_obstacle_bridge.py))
3. **Run Android Studio Emulator or Physical Phone** (optional):
   In `gradle.properties`, set:
   ```properties
   workshopBackendUrl=http://10.0.2.2:8000
   robotBridgeUrl=http://10.0.2.2:8088
   robotSimulationMode=true
   ```
   Open `http://127.0.0.1:8088/` in a browser and use **▶ Start Patrol** + **🚧 Obstacle Ahead** to verify obstacle avoidance and return-to-path, or open any route in the 3D Map screen and tap **Simulate Run** in the bottom HUD.
4. **Switching to Real Hardware (`192.168.1.50:8088`):**
   Set `ROBOT_MODE=hardware` and `ROBOT_IP=192.168.1.50` for the backend, and set `robotBridgeUrl=http://192.168.1.50:8088` and `robotSimulationMode=false` in `gradle.properties`.
