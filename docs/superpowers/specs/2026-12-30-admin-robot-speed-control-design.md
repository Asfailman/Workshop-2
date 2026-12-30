# Admin App Robot Speed Control (Manual Drive & Path Following)

**Date:** 2026-12-30  
**Size:** Small change  
**Approach:** Approach A — Tablet + Backend Synced Speed Controls  
**Status:** Draft (awaiting user approval)

## 1. Intent & Why

The operator wants to control the Reeman robot's movement speed from the Admin app (`SlamMapActivity`) separately for:
1. **Manual driving (D-pad)** — currently hardcoded to `vx = ±0.3 m/s`, `vth = ±0.5 rad/s` in both Android and backend.
2. **Path-following (Drop & Go, Loop, Speaking tour)** — currently `POST /cmd/nav` sends no speed parameter.

A single `Speed` button keeps the live map uncluttered while giving fast access to two sliders.

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- Add a single **`Speed`** button in `slamTopBar` of `SlamMapActivity` that opens a compact dark-theme popup dialog.
- Provide **two separate sliders** inside the dialog:
  - **Manual Drive (D-pad):** `0.1`–`0.8 m/s` linear speed (default `0.3 m/s`). Turn speed (`vth`) **auto-scales** proportionally with the linear speed (ratio `0.5 / 0.3`, clamped safely to `0.2`–`1.0 rad/s`).
  - **Path Following (Nav / Loop / Speaking):** `0.1`–`0.8 m/s` (default `0.4 m/s`).
- Persist both values in Android `PreferencesHelper` so settings survive app restarts.
- Pass the manual speed through both direct Reeman HTTP calls (`POST /cmd/speed`) and the FastAPI backend fallback (`POST /api/v1/robot/teleop`).
- Expose backend `GET/POST /api/v1/robot/speed` and matching direct/backend calls in `DamanRobotController` to control path-following speed on the Reeman base.
- Include **Reset**, **Cancel**, and **Apply** buttons in the dialog, with immediate status feedback in `tvSlamStatus`.

### Non-Goals
- Adding a separate 3rd slider for turn speed (user explicitly chose auto-scaling).
- Redesigning unrelated activities (`MainActivity`, `InteractiveMapActivity`, `RobotCameraActivity`).
- Overwriting or deleting existing user-drawn speed zones on the robot (e.g., `"laju"`).

### Anti-Goals
- Never break existing D-pad stop safety (`vx = 0, vth = 0` on release or `E-STOP`).
- Never leave `POST /api/v1/robot/teleop` stuck at hardcoded `0.3 m/s` when called through the backend/ngrok.
- Never silently drop a user's `Apply` action without feedback if the robot is unreachable.

## 3. Constraints
- **minSdkVersion 23** (Android 6.0 compatibility): standard `SeekBar` + `AlertDialog` / dark-themed view.
- **Reeman Bigman HTTP API** (`http://192.168.0.238/`):
  - Manual: `POST /cmd/speed` with `{"vx": <float>, "vth": <float>}`.
  - Path following: `POST /cmd/nav` only takes `(x, y, theta)`; `GET/POST /reeman/special_polygon` and `/cmd/special_polygon` are documented for speed zones.
- **Existing tests:** Keep all existing unit tests passing and add unit coverage for speed clamping, turn-speed auto-scaling, and `special_polygon` merge logic.

## 4. Approaches Considered

| Approach | Summary | Trade-off |
|---|---|---|
| **A (Selected)** | Tablet UI + `PreferencesHelper` + `DamanRobotController` + backend `teleop` & `/robot/speed` endpoints. | Slightly larger diff touching both Android and Python backend, **but** works identically over direct robot Wi-Fi and backend/ngrok and persists across restarts. |
| **B** | Tablet-only direct calls to `/cmd/speed` and `/cmd/special_polygon` with no backend changes. | Fewer files changed, **but** backend `/teleop` fallback stays hardcoded at `0.3 m/s` and backend-driven loops stay out of sync. |

**Why A:** Selected by the user so both manual and path-following speeds work reliably whether connected directly to the robot or via the backend/ngrok.

## 5. Decided Design Details

### UI (`activity_slam_map.xml` + `SlamMapActivity.kt`)
- Add **`Speed`** button (`btnSlamSpeed`) to row 2 of `slamTopBar` (next to `Points`).
- Tapping `Speed` opens a compact dialog showing:
  - **Manual Drive (D-pad):** slider `0.1`–`0.8 m/s` (0.05 m/s step), live label showing current `m/s` and auto-scaled turn speed note.
  - **Path Following (Nav / Loop):** slider `0.1`–`0.8 m/s` (0.05 m/s step), live label showing current `m/s`.
  - **Reset** (restores `0.3 m/s` manual, `0.4 m/s` path), **Cancel**, and **Apply**.

### Manual Drive Speed (`DamanRobotController.kt` + `robot.py`)
- Convert linear speed `vx` (`0.1`–`0.8 m/s`, clamped) to auto-scaled angular speed `vth = clamp(vx * (0.5 / 0.3), 0.2, 1.0)`.
- `DamanCommand` / `TeleopCommandRequest` continue to support legacy `speed` (int `1..600`) for backward compatibility, plus optional `vx` / `vth` (or `linear_speed_mps`) so Reeman receives the exact float speed without breaking DAMAN simulation mode.
- `PreferencesHelper` stores `manualLinearSpeedMps` (default `0.3f`) and `pathSpeedMps` (default `0.4f`).

### Path-Following Speed (`robot_motion_service.py` + `robot.py` + `DamanRobotController.kt`)
- Backend exposes:
  - `GET /api/v1/robot/speed` — returns current configured `path_speed_mps` and `manual_speed_mps` (plus active robot speed-zone / firmware state if reachable).
  - `POST /api/v1/robot/speed` — updates `path_speed_mps` (and optionally `manual_speed_mps`) and applies path speed to the Reeman base.
- When applying `path_speed_mps` to the Reeman robot:
  - **Probe first during implementation** (robot is plugged in at `192.168.0.238`): if the firmware exposes a native global nav-speed endpoint, use it.
  - **Fallback:** maintain a single reserved full-map polygon (e.g., `name: "admin_global_speed"`, covering the map bounds with `speed: path_speed_mps`) via `GET /reeman/special_polygon` + `POST /cmd/special_polygon`, preserving all other user-defined polygons such as `"laju"`.

## 6. Left to the Builder
- Exact probe of `http://192.168.0.238` to confirm whether a native global nav-speed endpoint exists on firmware `RMB101-ROS-I5-B2.2.8G` (otherwise use the reserved `special_polygon` approach).
- Exact polygon bounds fallback when map metadata isn't yet loaded (e.g., `[-100, -100]` to `[100, 100]` meters).
- Visual styling polish of the `Speed` button inside row 2 of `slamTopBar` so all buttons fit cleanly on narrow portrait screens and tablets.
