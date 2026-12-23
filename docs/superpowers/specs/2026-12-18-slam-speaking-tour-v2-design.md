# SLAM Robot Speaking Tour v2 (Separated Loop & Proximity Info Points) — Design Document

**Date:** 2026-12-18  
**Status:** Approved  
**Supersedes:** `2026-12-18-slam-robot-speaking-design.md` (separates `+ Loop Pt` from Speaking Tour, adds proximity-based object Info Points, and removes `hands_up` gesture from this feature)

---

## 1. Intent & Why

Separate the **normal patrol loop (`+ Loop Pt`)** from the **Robot Speaking** feature in the Admin SLAM mapping screen so their waypoints never mix or connect into the same path:
- **`+ Loop Pt`** remains a simple, silent repeating movement loop (robot drives from point to point like usual).
- **Speaking Mode** is a dedicated, independent tour where the admin draws a **Speaking Path** (navigable floor points for the robot to drive repeatedly) and places **Object Info Points** directly on objects on the SLAM map (e.g., on a table or 3D printer). As the robot drives the Speaking Path, when it comes near an Info Point, it stops by itself, speaks that point's description through the chest tablet app, and then resumes driving the path.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Complete Separation in Admin UI (`SlamMapActivity` + `SlamMapView`):**
  - Keep **`+ Loop Pt`** (`loopWaypoints`, `▶ Loop`, `Clear`) completely independent for normal silent patrol.
  - Add a dedicated **Speaking** tab/mode with two sub-tap actions:
    1. **Path Pt** (`SPEAKING_PATH_POINT`): taps add navigable waypoints to `speakingPathPoints` (drawn as its own path on `SlamMapView`, separate from `loopWaypoints`).
    2. **Info Pt** (`SPEAKING_INFO_POINT`): taps on an object prompt for **Label** + **Speech Text** and add an object marker to `speakingInfoPoints` (drawn as a distinct Info pin + proximity radius ring on `SlamMapView`).
  - Dedicated Speaking Tour controls: **Save** (`POST /api/v1/robot/reeman/speaking-tour`), **`▶ Speak` / `■ Stop`** (starts/stops the speaking tour loop), and **Clear** (confirmation dialog that stops any running speaking tour and clears both `speakingPathPoints` + `speakingInfoPoints` on screen and backend).
  - Auto-load saved `speakingPathPoints` and `speakingInfoPoints` when `SlamMapActivity` reopens (`GET /api/v1/robot/reeman/speaking-tour`).
- **Backend Proximity-Triggered Speaking Loop (`ReemanLoopService` + `/api/v1/robot/...`):**
  - Support two separate loop payloads or modes: normal silent `start_loop(points)` and speaking tour `start_speaking_tour(path_points, info_points, trigger_radius_m=1.2)`.
  - While driving `path_points` via Reeman SLAM navigation (`POST /cmd/nav`, which handles path-following and LiDAR obstacle avoidance), on every pose poll check distance from live `(x, y)` to each `info_point` not yet spoken in the current lap.
  - When `hypot(pose.x - info.x, pose.y - info.y) <= trigger_radius_m`:
    1. Stop the robot (`cancel_reeman_nav()` + `send_reeman_speed(0.0, 0.0)`).
    2. Emit `speaking_event` (`event_id`, `label`, `speech_text`, `info_index`, `lap`) on `GET /api/v1/robot/reeman/loop/status`.
    3. Dwell for speech duration, then clear `speaking_event`, mark that `info_point` spoken for the current lap, and **resume** navigating to the current `path_point` (`send_reeman_nav` to `path_points[idx]`).
  - Reset spoken `info_points` at the start of each new lap (`idx == 0`).
- **Chest Tablet Speech (`MainActivity` — `user` flavor):**
  - Keep existing polling of `GET /api/v1/robot/reeman/loop/status` and `TextToSpeech` playback (`speakText`) for each new `speaking_event.event_id`, respecting active user chat and splash welcome suppression.

### Non-Goals
- **No hand/arm gesture (`hands_up`)** — explicitly excluded from this feature per user instruction.
- Do not modify `MoveNet` / `SSD MobileNet` gesture & human greeting behavior.

### Anti-Goals
- **Never connect `+ Loop Pt` pins with Speaking Path or Info pins.** They must remain separate lists, separate overlays, and separate Start/Stop controls.
- **Never send a navigation goal (`POST /cmd/nav`) to an Info Point's coordinates** — Info Points sit on obstacles (tables, 3D printers); the robot only navigates to `path_points`.
- **Never re-trigger the same Info Point multiple times in the same lap** while paused or driving away from it.

---

## 3. Constraints

1. **Reeman SLAM Navigation (`http://192.168.0.238/`):** Path-following and LiDAR obstacle avoidance are handled by Reeman `POST /cmd/nav` + `POST /cmd/cancel_goal` + `POST /cmd/speed`.
2. **Speech Output:** Robot speech plays through the **chest tablet app** (`user` flavor `MainActivity.kt` `TextToSpeech`).
3. **Minimum Path Points:** Speaking Path requires at least 2 `path_points` to run a repeating loop (and at least 1 `info_point` to speak, though 0 `info_points` can still drive the path).
4. **Android Compatibility:** `minSdk = 23`, `compileSdk = 35`, dual flavors `admin` and `user`.

---

## 4. Approaches Considered & Chosen

### Approach A (Chosen): Continuous Proximity Trigger Along the Speaking Path
- **How it works:** Admin places `path_points` (navigable route) and `info_points` (on objects). `ReemanLoopService` checks live pose distance to un-spoken `info_points` every poll (`1s`). When within `trigger_radius_m` (~`1.2 m`), it pauses nav, emits `speaking_event` for the chest tablet, dwells, and resumes the active `path_point`.
- **Trade-offs:** Works anywhere along a corridor or room without requiring a `path_point` next to every object; clean separation between obstacle-free driving path and object markers.

### Approach B (Rejected): Check Info Points Only at Path Points
- **Why rejected:** Forces the admin to place a `path_point` next to every object; objects along straight hallways would be skipped.

---

## 5. Architecture & Key Touchpoints

1. **Backend (`module_1_back_end/`):**
   - `backend/services/reeman_loop_service.py`:
     - Update `speaking_tour.json` schema to `{"path_points": [...], "info_points": [...]}` (with backward-compatible fallback if an old list format is on disk).
     - Add `start_speaking_tour(path_points, info_points, trigger_radius_m=1.2)` (or extend `start_loop` with optional `info_points`).
     - In `_run_loop`: remove `dispatch_gesture("hands_up")`; add proximity check against `info_points` not in `spoken_in_lap`, pause nav -> emit `speaking_event` -> dwell -> clear `speaking_event` -> re-issue `send_reeman_nav` to current `path_point`.
   - `backend/api/v1/robot.py`:
     - Update `GET / POST / DELETE /api/v1/robot/reeman/speaking-tour` for `{"path_points": [...], "info_points": [...]}` and add `POST /api/v1/robot/reeman/speaking-tour/start` (or optional `info_points` on `/reeman/loop/start`).
2. **Admin App (`app/` — `DamanRobotController.kt`, `SlamMapView.kt`, `SlamMapActivity.kt`, `activity_slam_map.xml`):**
   - `SlamMapView`: Render `loopWaypoints` (normal loop) and `speakingPathPoints` + `speakingInfoPoints` separately with distinct colors/markers so they never visually connect.
   - `SlamMapActivity` + `activity_slam_map.xml`: Keep `+ Loop Pt` (`▶ Loop` / `Clear`) untouched for normal patrol; add **Speaking** mode controls (`Path Pt`, `Info Pt`, `Save`, `▶ Speak`, `Clear`).
3. **Chest Tablet (`app/` — `MainActivity.kt`):**
   - Existing `reeman/loop/status` polling + `SpeakingEvent` playback already works with `speaking_event` (no protocol break).

---

## 6. What's Left to the Builder

- Default `trigger_radius_m` (recommended `1.2 m`) and speaking dwell calculation.
- Exact visual styling/colors in `SlamMapView.kt` for `speakingPathPoints` (e.g., teal/amber dashed or solid path) vs `speakingInfoPoints` (e.g., speech-bubble/info pin + subtle radius circle) vs normal `loopWaypoints`.
- Compact layout arrangement in `activity_slam_map.xml` (e.g., a 2-tab toggle `[Loop | Speaking]` in the bottom-left card so it stays compact on phones!).
- Unit tests in `tests/test_reeman_speaking_tour.py` covering proximity pause/speak/resume, per-lap deduplication, lap reset, and removal of `hands_up` gesture calls.
