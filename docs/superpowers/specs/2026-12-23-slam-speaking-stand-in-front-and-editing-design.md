# SLAM Speaking Stand-in-Front, Dual Save/Load & Point Editing — Design Document

**Date:** 2026-12-23  
**Status:** Draft (Pending Approval)  
**Supersedes:** `2026-12-18-slam-speaking-tour-v2-design.md` (re-enables hand-up pointing gesture, replaces premature radius cutoff with stand-in-front navigation + 5s fixed dwell, adds independent Loop Save/Load, and adds per-point move/reorder/delete editing with auto-renumbering)

---

## 1. Intent & Why

In the Admin SLAM mapping screen (`SlamMapActivity`), the Speaking Tour and normal Loop Patrol need to work reliably and independently:
1. On a **Speaking Tour**, the robot currently stops prematurely the moment it enters a `1.2 m` radius around an Info Point instead of driving up in front of it, does not face the Info Point, does not raise its hand to point at it (the v2 spec removed `dispatch_gesture`), and the user reports the robot is not properly following the drawn path.
2. **Loop Patrol** has no persistence (`loopWaypoints` only lives in memory), whereas Speaking Tour persists to `speaking_tour.json`, so reopening the screen or switching tabs loses Loop points.
3. Neither Loop nor Speaking lets the user **move**, **reorder/arrange**, or **delete** an individual point (only Clear All exists).

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Speaking Tour: Navigate Path → Stand in Front → Face → Raise Hand → Speak 5s → Resume**
  - Verify and fix why path points were not moving reliably along the drawn Speaking Path.
  - Replace the premature radius-cancel trigger with an **ordered tour** that computes a safe **stand-in-front pose** biased toward the drawn path segment / nearest navigable path point, with heading `theta = atan2(info.y - stand.y, info.x - stand.x)` facing the Info Point.
  - Navigate to the stand-in-front pose, stop (`cancel_reeman_nav()` + `send_reeman_speed(0.0, 0.0)`), dispatch the pointing/hand-up gesture (`dispatch_gesture("hands_up", hold_seconds=5.0)` — failing gracefully if the bridge reports `unsupported_by_bridge`), emit `speaking_event` for chest-tablet TTS, stay for a fixed **5.0 seconds**, clear `speaking_event`, mark the Info Point spoken for the current lap, and resume navigating the remaining path points to the next Info Point.
- **Independent Save & Load for Both Loop and Speaking**
  - Add `loop_patrol.json` + `GET / POST / DELETE /api/v1/robot/reeman/loop-path` on the backend alongside the existing `speaking_tour.json` + `/reeman/speaking-tour`.
  - Auto-load both saved Loop points and saved Speaking Tour points when `SlamMapActivity` opens.
  - Switching between the **Loop** and **Speaking** tabs must never wipe or overwrite either list.
  - Both tabs expose their own **Save** and **Clear** controls.
- **Per-Point Editing (Move, Reorder, Delete with Auto-Renumbering)**
  - Add a **Points** management dialog/list on both tabs (and support tapping an existing point on the map in edit mode) for:
    - `loopWaypoints` (auto-labeled `W1, W2, W3…` when using default names)
    - `speakingPathPoints` (auto-labeled `P1, P2, P3…` when using default names)
    - `speakingInfoPoints` (auto-labeled `I1, I2, I3…` when using default names, plus editing `name` and `speechText`)
  - **Move:** select "Move" on a point, then tap the new spot on the SLAM map to reposition it in place (keeping its index and speech/label metadata).
  - **Reorder/Arrange:** Move Up / Move Down buttons to change the sequence.
  - **Delete:** remove a single point and automatically renumber remaining default-named points (`W1`, `P1`, `I1`, etc.) — deleting point 1 turns old point 2 into point 1.

### Non-Goals
- Do not change the chest tablet (`user` flavor `MainActivity.kt`) TTS polling protocol; keep the existing `speaking_event` shape (`event_id`, `label`, `speech_text`, `info_index`, `lap`) backward compatible.
- Do not require the user to manually place a separate "stand here" dot for every Info Point.
- Do not modify `MoveNet` / `SSD MobileNet` human-greeting gesture detection.

### Anti-Goals
- **Never mix or connect `loopWaypoints` with `speakingPathPoints` or `speakingInfoPoints`.** They remain separate files, separate endpoints, separate in-memory lists, and separate map overlays.
- **Never cancel navigation early just because the robot enters a wide radius around an Info Point** — it must drive to the stand-in-front pose first before stopping and speaking.
- **Never fail the speaking tour if the bridge does not support `/gesture`** — `unsupported_by_bridge` or gesture errors must log/continue smoothly to speech and resuming the path.
- **Never navigate directly onto the raw Info Point coordinates** when it sits on an obstacle (use the stand-in-front pose offset toward the path).

---

## 3. Constraints

1. **Reeman SLAM Navigation (`http://192.168.0.238/`):** Path following uses `POST /cmd/nav`, `POST /cmd/cancel_goal`, `POST /cmd/speed`.
2. **Gesture Endpoint:** Uses existing `robot_motion_service.dispatch_gesture("hands_up", hold_seconds=5.0)`.
3. **Dwell Duration:** Fixed **5.0 seconds** (`SPEAKING_DWELL_S = 5.0`) per Info Point as requested by the user (do not stretch dwell to 12 s based on text length).
4. **Android Compatibility:** `minSdk = 23`, `compileSdk = 35`, dual flavors `admin` and `user`.
5. **Minimum Points:** Both Loop Patrol and Speaking Path require at least 2 path points to start a repeating loop.

---

## 4. Approaches Considered & Chosen

### Approach A (Chosen): Ordered Tour Queue with Backend Auto-Stand-in-Front
- **How it works:** `ReemanLoopService` drives `path_points` in order. For each un-spoken `info_point` associated with the current path leg (closest point on segment `prev_wp -> wp` or the path point nearest to the info point), it computes a stand-in-front pose on the path side of the info point with heading facing the info point (`atan2(info.y - stand.y, info.x - stand.x)`). It navigates to that stand-in-front pose, stops, calls `dispatch_gesture("hands_up", hold_seconds=5.0)`, emits `speaking_event`, stays for a fixed `5.0 s`, clears the event, marks the info point spoken for the lap, and resumes the remaining path points.
- **Trade-offs:** Slightly more backend geometry than a naive backoff, but stays on walkable path floor and produces a clean facing/pointing angle toward each object with only 1 tap per Info Point.

### Approach B (Rejected): Exact Info-Point Backoff (No Path Bias)
- **Why rejected:** Backing off `0.6 m` along the robot's raw approach line can land near walls or corners instead of on the navigable path the admin drew.

---

## 5. Architecture & Key Touchpoints

### 5.1 Backend (`module_1_back_end/`)
1. **`backend/services/reeman_loop_service.py`:**
   - **Loop persistence:** Add `DEFAULT_LOOP_PATROL_FILE` (`knowledge_base/data/loop_patrol.json`) with atomic `save_loop_path(points)`, `load_loop_path()`, and `clear_loop_path()` matching `speaking_tour.json` pattern.
   - **Stand-in-front helper (`_compute_stand_pose(info, leg_start, leg_end, standoff_m=0.6)`):**
     - Project `info (x, y)` onto the segment `[leg_start, leg_end]` (clamped to `[0, 1]`) to get the nearest navigable point on the drawn path.
     - If the distance from that projected point to `info` is greater than `standoff_m`, place the stand pose on the line from `info` toward the projected path point at distance `standoff_m` (if already closer than `standoff_m`, use the projected path point so we stay on the path side).
     - Compute `theta = atan2(info["y"] - stand_y, info["x"] - stand_x)` so the robot faces the Info Point.
   - **Tour execution in `_run_loop`:**
     - Build/sort un-spoken `info_points` assigned to the current leg `(prev_wp -> wp)` by projection parameter `t` along the leg (within corridor proximity, e.g. `trigger_radius_m` or nearest leg fallback so no Info Point is skipped on a lap).
     - For each assigned Info Point:
       1. Send `send_reeman_nav(stand_x, stand_y, stand_theta)`.
       2. Poll until arrived (`hypot(px - stand_x, py - stand_y) <= ARRIVAL_RADIUS_M`) or `move_base` status indicates completion/failure or timeout.
       3. Stop (`cancel_reeman_nav()`, `send_reeman_speed(0.0, 0.0)`).
       4. Call `robot_motion_service.dispatch_gesture("hands_up", hold_seconds=SPEAKING_DWELL_S)` (errors swallowed safely).
       5. Emit `speaking_event` (`event_id`, `label`, `speech_text`, `info_index`, `lap`).
       6. Dwell for fixed `SPEAKING_DWELL_S` (**5.0 s** — remove the text-length extension that stretched dwell to 12 s).
       7. Clear `speaking_event`, mark `info_index` in `spoken_in_lap`.
     - After handling the leg's Info Points, navigate to the leg's target waypoint `wp` (`send_reeman_nav`).
     - Reset `spoken_in_lap` when `idx` wraps to `0` (new lap).
   - **Root-cause check:** Ensure `send_reeman_nav` failures are surfaced clearly in `status_text` and verify that starting a speaking tour uses `path_points` properly even when `info_points` is empty or non-empty.
2. **`backend/api/v1/robot.py`:**
   - Add `GET / POST / DELETE /api/v1/robot/reeman/loop-path` backed by `load_loop_path()`, `save_loop_path()`, and `clear_loop_path()`.
3. **`tests/test_reeman_speaking_tour.py`:**
   - Update existing tests to assert:
     - Stand-in-front pose calculation & `send_reeman_nav` called with stand-in-front `(x, y, theta)` facing the Info Point.
     - Fixed 5.0 s dwell (no 12 s stretch).
     - `dispatch_gesture("hands_up", hold_seconds=5.0)` called on arrival at stand-in-front pose (and tour continues if bridge returns `unsupported_by_bridge`).
     - `loop_patrol.json` save/load/clear + HTTP `GET / POST / DELETE /api/v1/robot/reeman/loop-path`.

### 5.2 Android Admin App (`app/`)
1. **`telemetry/DamanRobotController.kt`:**
   - Add `fetchLoopPath()`, `saveLoopPath(points)`, `clearLoopPath()` calling `reeman/loop-path`.
2. **`ui/SlamMapActivity.kt` & `res/layout/activity_slam_map.xml`:**
   - Add **Save** and **Points** buttons to the Loop tab controls, and **Points** button to the Speaking tab controls (keep both tabs compact and scrollable/wrapped on small screens).
   - Auto-load **both** `fetchLoopPath()` and `fetchSpeakingTour()` on `onStart()` independently (each guarded by its own epoch counter so a slow fetch never overwrites edits).
   - Add a pure helper (unit-testable on JVM) for **delete + renumber** (`W1, W2…`, `P1, P2…`, `I1, I2…`), **move up/down reorder**, and **reposition in place**.
   - **Points dialog:** shows numbered list (Loop waypoints; Speaking Path points + Speaking Info points grouped cleanly) with actions per point:
     - **Move on Map** (sets a pending `editingTarget` so the next map tap moves that exact point instead of adding a new one, with a clear status prompt)
     - **Move Up / Move Down**
     - **Edit Label / Speech** (for Info Points)
     - **Delete** (removes the point and renumbers subsequent default-named points)
   - Switching between Loop and Speaking tabs never clears or resets either list and cancels any pending "Move on Map" edit cleanly.
3. **`ui/SlamMapView.kt`:**
   - Keep `loopWaypoints` and `speakingPathPoints` + `speakingInfoPoints` visually separate.
   - Highlight a point currently selected for "Move on Map" so the user knows which point will move.
   - Remove or soften the old `trigger_radius_m` dashed stop ring / replace with a subtle info marker so it reflects stand-in-front behavior rather than early radius stop.
4. **Unit tests (`app/src/test/...`):**
   - Test point deletion + renumbering (`W1, W2, W3` delete #1 -> `W1, W2` with old #2 coordinates), reorder up/down, and custom-name preservation.

---

## 6. What's Left to the Builder

- Exact button labels/sizing in `activity_slam_map.xml` so both tabs fit cleanly on phone and tablet landscape screens.
- Exact `standoff_m` default (recommended `0.6 m`, clamped safely to stay on the path side if closer).
- Handling the case where an Info Point is placed near multiple segments (assign each Info Point to the single closest leg `(prev_wp -> wp)` on each lap so it is visited exactly once per lap).
- Checking during implementation why the robot previously failed to move along drawn paths (inspect live `send_reeman_nav` payload/response and `ReemanLoopService` thread state, including whether `ARRIVAL_RADIUS_M` or `movebase_status` or `mode` caused early exit).

### Calls Made (check while approving)
- **Stand-in-front nav failure/timeout:** If navigating to an Info Point's stand-in-front pose fails (`move_base` status `4`) or times out, mark that Info Point spoken for the current lap, update `status_text`, skip speaking at that point, and continue to the next path waypoint.
- **Closing leg (`Pn -> P1`) on Lap 1:** When starting Lap 1 at `idx = 0` (`P1`), drive straight to `P1` first; only visit Info Points assigned to `Pn -> P1` when the robot actually traverses the leg from `Pn` back to `P1`.
- **Concurrent hand-up gesture:** Dispatch `dispatch_gesture("hands_up", hold_seconds=5.0)` in a daemon thread concurrently with emitting `speaking_event` and the fixed `5.0 s` dwell so speech is never delayed if the gesture HTTP endpoint blocks or times out.
- **Edits stay local until Save:** Move/Reorder/Delete edits update the in-memory list immediately (and persist only when the user taps **Save**); if that tab's tour or loop is currently running, edits are blocked with a short prompt to stop it first (or applied on the next Start) so the running tour isn't mutated mid-flight.
