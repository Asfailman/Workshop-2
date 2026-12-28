# Camera Summon Approach → Arrive → 30s Idle Design

**Date:** 2026-12-28
**Status:** Draft (awaiting user approval)

## Intent & Why

After YOLO11-Pose detects a raised hand or wave (1 m–10 m), the robot must **drive to 0.65 m in front of the person without counting down the 30-second idle timer while moving**, then switch to chat/greeting mode and start the **30-second idle timer** (resetting on any user touch/interaction) until the timer expires or the user says `"thank you"`, returning to patrol.

## Goals / Non-Goals / Anti-Goals
- **Goals:**
  - Always navigate to ~0.65 m in front of the person: prefer LiDAR cluster match along `bearing_deg`, **fall back to YOLO11-Pose `distance_m`** if LiDAR misses (common at 5 m–10 m).
  - Track `summon_state`: `"idle"` → `"approaching"` → `"arrived"`.
  - Tablet polls `GET /api/v1/robot/camera/status` every `1 s` while patrolling; shows `"Coming to you..."` during `"approaching"` (**idle timer OFF**), and only on `"arrived"` opens chat, greets, calls `POST /api/v1/robot/camera/ack`, and starts `ConversationIdleManager.startOrReset(30)`.
- **Non-Goals:** No new WebSocket/SSE server; no changes to `ConversationIdleManager`'s existing 30 s / reset-on-touch / `"thank you"` / return-to-patrol behavior.
- **Anti-Goals:** Never start the 30 s timer while the robot is still driving; never stay stuck in `"approaching"` forever if blocked (use a safety arrival timeout, e.g. `25 s`, and stop polling if watch mode stops).

## Approaches Considered
- **Option 1 — Tablet polls `/api/v1/robot/camera/status` *(Picked)*:** Zero new infrastructure, reliable on Android 6.0 / Wi-Fi / ngrok, ~0.5 s average latency.
- **Option 2 — WebSocket/SSE push:** Slightly lower latency (~50 ms) but adds reconnect complexity on Android 6.0 for no noticeable UX gain.

## Design
1. **Backend (`camera_gesture_service.py`):**
   - Pass optional `distance_m` to `_on_summon` cleanly (supporting existing 1-arg callbacks via fallback or `set_on_summon_with_meta` / optional signature check).
   - Add `summon_state` (`"idle"` | `"approaching"` | `"arrived"`) and `target_pose` (`{"x": float, "y": float, "theta": float}` | `None`) to `get_status()`.
   - Add `set_summon_state(state, target_pose=None)` and reset `summon_state = "idle"`, `target_pose = None` on `acknowledge_summon()`.
2. **Backend (`api/v1/robot.py`):**
   - Update `_handle_camera_summon(bearing_deg, distance_m=None)`:
     - Pause loop & save anchor pose as today.
     - Try LiDAR `find_nearest_person_from_laser(...)`; if `None` and `distance_m` is provided, use `distance_m` clamped to `[0.65, 10.0]` m.
     - Compute `target_x, target_y, target_theta` (stopping `0.65 m` short).
     - Set `summon_state = "approaching"`, send `send_reeman_nav(...)`, and start a small background monitor thread that checks Reeman pose every `0.5 s`: once within `0.45 m` of `(target_x, target_y)` OR after `25.0 s` elapsed, set `summon_state = "arrived"`.
     - If not Reeman / pose unavailable, transition straight to `"arrived"` so the tablet still greets instead of hanging.
3. **Android (`MainActivity.kt`):**
   - While `isRobotWatchActive` is true, launch a `1 s` polling coroutine hitting `GET /api/v1/robot/camera/status`.
   - On `"approaching"`: keep splash visible, update status text to `"Coming to you... 🚶"`, keep `ConversationIdleManager` **stopped**.
   - On `"arrived"`: guard against duplicate handling, call `POST /api/v1/robot/camera/ack`, switch to chat screen, append/speak greeting, and call `startConversationIdleTimer(30)` (reusing existing `ConversationIdleManager` touch-reset, `"thank you"`, and `completeConversationAndReturn` logic).

## Testing
- **Backend unit tests (`unittest`):**
  - `_handle_camera_summon` falls back to `distance_m` when LiDAR returns `None`.
  - `summon_state` transitions `"idle"` → `"approaching"` → `"arrived"` (arrival by proximity and by timeout), and resets to `"idle"` on `acknowledge_summon()`.
- **Android verification:** Compile and pass `testUserDebugUnitTest` with JDK 21.
