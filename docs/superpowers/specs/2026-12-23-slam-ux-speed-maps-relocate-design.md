# SLAM Screen Upgrade: Responsiveness, Status Bar Fix, Friendly UI, Named Maps & Easy Relocate

**Date:** 2026-12-23  
**Approach:** Approach A — Targeted Upgrade on Existing `SlamMapActivity` + `SlamMapView`  
**Status:** Draft (awaiting user approval)

## 1. Intent & Why

On the tablet running the Admin SLAM screen (`SlamMapActivity`), the operator currently hits five practical issues:
1. Buttons (`Switch: Build/Navi`, `Save Map`, `List`, tap actions, Loop/Speaking tabs) feel slow or unresponsive compared to teleop.
2. The top header bar (`slamTopBar`) renders directly behind Android's system status bar (clock, date, Wi-Fi, Bluetooth, battery), making it hard to read and tap `E-STOP` or `Back`.
3. The floating controls look cramped and could be friendlier for tablet use.
4. There is no way to save, name, switch, rename, or delete SLAM maps (e.g., `"AI Lab 4"`, `"AI Lab 2"`), nor keep a PC backup of created mappings.
5. Relocating the robot always hardcodes `theta = 0.0`, forcing the operator to guess orientation without visual feedback.

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- **Fast, non-blocking button commands:** Separate HTTP clients/dispatchers so background telemetry polling can never starve user button actions; remember the last working route (direct robot vs. backend) so taps don't stall waiting for a dead endpoint.
- **No system bar overlap:** Apply `WindowInsets` (`systemBars` + `displayCutout`) padding to `slamTopBar` and safe bottom/side padding to floating controls.
- **Named SLAM maps (Robot + PC backup):**
  - Save the active/newly-built map with a custom user-entered name (e.g., `"AI Lab 4"`).
  - List all saved maps with an active-map badge, and allow **Apply**, **Rename**, and **Delete**.
  - Mirror a backup copy (`image.png` + `metadata.json`) on the PC backend so maps survive robot resets.
- **Easy visual Relocate:**
  - In **Relocate** mode, tap the map to place a pending robot marker + heading arrow; drag around it or use quick angle nudge buttons (`-15°`, `+15°`, `90°`, `Flip 180°`) and tap **Confirm Relocate**.
  - Support one-tap **Relocate to Saved Point** (e.g., `charging_pile`, `Point_A`) using the point's saved `(x, y, theta_deg)`.
- **Friendlier tablet UI:** Larger touch targets (≥ 40–44dp), clearer top bar labels (`Navi`/`Build`, `Save Map`, `Maps`, `Points`, `E-STOP`), clear active/busy button feedback, and tidy floating overlays.

### Non-Goals
- Redesigning unrelated activities (`MainActivity`, `InteractiveMapActivity`, `RobotCameraActivity`).
- Adding new ML/vision models or changing `app/build.gradle.kts` dependencies.
- Creating a separate multi-activity flow (`SavedMapsActivity`) — dialogs inside `SlamMapActivity` keep live map control one tap away.

### Anti-Goals
- Never break existing loop patrol or speaking tour behavior.
- Never silently drop a user's `Save Map` tap without clear visual feedback or live mode check.
- Never overwrite/lose the robot's existing saved map IDs when renaming or backing up.

## 3. Constraints
- **minSdkVersion 23** (Android 6.0 compatibility): use `ViewCompat.setOnApplyWindowInsetsListener` and `WindowInsetsCompat` (no API-30-only calls).
- **Reeman Bigman HTTP API:**
  - `GET /reeman/current_map` → `{"name": "<map_id>"}`
  - `GET /reeman/history_map` → `{"maps": [{"name": "...", "alias": "...", "map": {...}}]}`
  - `POST /cmd/save_map` → `{}`
  - `POST /cmd/apply_map` → `{"name": "<map_id>"}`
  - `POST /cmd/rename_map` → `{"name": "<map_id>", "alias": "<display_name>"}`
  - `POST /cmd/delete_map` → `{"name": "<map_id>"}`
- **Existing uncommitted work:** Do not touch unrelated files outside the SLAM feature.

## 4. Approaches Considered

| Approach | Summary | Trade-off |
|---|---|---|
| **A (Selected)** | Upgrade `SlamMapActivity`, `SlamMapView`, `DamanRobotController`, and backend `/robot/maps/*` in place. | Fast, minimal risk, keeps all live robot controls on one tablet screen. |
| **B** | Full bottom-sheet + separate `SavedMapsActivity` redesign. | Better on small phones, but adds extra taps/screen-switches during live tablet operation and larger diff surface. |

**Why A:** Every reported issue has a direct, local root cause inside the existing SLAM stack. Fixing them in place delivers fast responsiveness, clean status-bar spacing, named maps with PC backup, and visual relocate with minimal churn.

## 5. Detailed Design

### 5.1 Fast & Non-Blocking Networking (`DamanRobotController.kt`)
- **Two OkHttpClients:**
  - `commandClient`: short connect timeout (`2s`), read timeout (`4s`), write timeout (`4s`), higher `maxRequestsPerHost` (`12`) for button actions (`setReemanMode`, `saveReemanMap`, `relocateReemanPose`, `navigateToReemanPosition`, `stop`, map management).
  - `pollingClient`: connect timeout (`2s`), read timeout (`3s`), `maxRequestsPerHost` (`6`) for background telemetry (`pose`, `laser`, `walls`, `positions`, `battery`, `loop_status`, `map`).
- **Preferred Route Cache:** Track which base path last succeeded (`DIRECT` vs `BACKEND`) with a short cooldown (e.g., 15s) so when direct robot IP is unreachable (or vice versa), buttons go straight to the working path instead of paying a timeout on every click.
- **Non-overlapping Polling (`SlamMapActivity.kt`):** Guard `pollTelemetryOnce()` and `pollMapOnce()` with simple in-flight flags / sequential loops; throttle static-ish data (`positions`, `walls`) to every 3rd telemetry tick instead of every 1s.
- **Immediate Button Feedback:** Disable tapped action buttons briefly during the request, update `tvStatus` immediately (`"Switching to Build Map..."`, `"Saving map..."`), and refresh live mode from the robot before rejecting `Save Map`.

### 5.2 Status Bar / System Insets Fix (`activity_slam_map.xml` + `SlamMapActivity.kt`)
- Attach `ViewCompat.setOnApplyWindowInsetsListener` to `slamMapRoot`:
  - Add `systemBars.top` (and `displayCutout.top`) to `slamTopBar`'s top padding so the header sits cleanly below the tablet clock, Wi-Fi, and battery bar.
  - Add `systemBars.left/right/bottom` padding to `slamMapContainer` so floating panels never collide with gesture/navigation bars.

### 5.3 Named SLAM Maps (Robot + PC Backend Backup)
**Backend (`module_1_back_end/backend/services/robot_motion_service.py` + `api/v1/robot.py`):**
- Add helper methods and endpoints:
  - `GET /api/v1/robot/maps` — fetches `history_map` + `current_map` from Reeman, merges with PC backups from `module_1_back_end/data/saved_maps/`, and returns a unified list (`id`, `name`, `alias`, `is_active`, `width`, `height`, `resolution`, `has_backup`, `source`: `"robot" | "both" | "backup"`).
  - `POST /api/v1/robot/maps/save` (`{"name": "AI Lab 4"}`) — calls Reeman `POST /cmd/save_map`, checks `GET /reeman/current_map`, calls `POST /cmd/rename_map` with the requested alias, then fetches the map PNG/metadata and writes a backup under `module_1_back_end/data/saved_maps/<safe_slug>/` (`metadata.json` + `map.png`).
  - `POST /api/v1/robot/maps/apply` (`{"name": "<map_id>"}`) — calls Reeman `POST /cmd/apply_map`.
  - `POST /api/v1/robot/maps/rename` (`{"name": "<map_id>", "alias": "<new_name>"}`) — calls Reeman `POST /cmd/rename_map` and updates matching PC backup metadata if present.
  - `DELETE /api/v1/robot/maps/{map_id}` (`?delete_backup=false` by default) — calls Reeman `POST /cmd/delete_map`; optionally removes local backup when requested.

**Android (`ReemanMapModels.kt`, `DamanRobotController.kt`, `SlamMapActivity.kt`):**
- Add `ReemanSavedMap` data class and JSON parser.
- Add `fetchReemanMaps()`, `saveNamedReemanMap(alias)`, `applyReemanMap(id)`, `renameReemanMap(id, alias)`, `deleteReemanMap(id, deleteBackup)`.
- **Save Map flow:**
  - Tapping **Save Map** opens an input dialog (default hint: `"e.g. AI Lab 4"`).
  - If the robot is currently in Navi mode, offer a one-tap confirmation note ("Save current map anyway" / "Switch to Build first") instead of silently blocking.
  - Saves on robot, applies the name, backs up on PC, and updates `tvStatus` + refreshes the map.
- **Maps Library dialog:**
  - Top bar gains a **Maps** button (alongside **Points** for saved waypoints/positions).
  - Shows each map with its display name (`alias` or short ID), dimensions, **ACTIVE** badge, and **PC Backup ✓** badge.
  - Actions per map: **Apply**, **Rename**, **Delete** (with confirmation).

### 5.4 Easier Visual Relocate (`SlamMapView.kt` + `SlamMapActivity.kt`)
- Add pending relocate preview state on `SlamMapView`: `(x, y, thetaRad)`.
- Draw a prominent cyan ring + directional arrow pointing along `thetaRad` so the operator can visually line up the robot's pose with the map walls and live LiDAR points.
- When `tapActionMode == RELOCATE`:
  - **Tap** sets the pending `(x, y)` (defaulting `thetaRad` to the robot's current heading so you don't lose orientation!).
  - **Drag** from the pending ring rotates the heading arrow live toward your finger.
  - A compact floating **Relocate Bar** appears at the bottom center with:
    - `-15°`, `+15°`, `90°`, `180°` quick-turn buttons
    - `Saved Pt` shortcut (pick a saved position like `charging_pile` and immediately relocate to its saved `(x, y, theta_deg)`)
    - `Cancel` and bright `Confirm Relocate` button
- Tapping **Confirm Relocate** sends `relocateReemanPose(x, y, thetaRad)` and clears the preview on success.

### 5.5 Friendlier Tablet UI (`activity_slam_map.xml` + `SlamMapActivity.kt`)
- Top bar row 1: Back button, mode pill/title (`Navi Mode` / `Build Map`), battery + connection status (`Online` / `Direct` / `Backend`), and prominent red `E-STOP`.
- Top bar row 2: Clean equal-width rounded buttons: `Build / Navi`, `Save Map`, `Maps`, `Points`.
- Minimum `40dp`–`44dp` touch targets on zoom, D-pad, and action buttons for comfortable finger tapping on a tablet.
- Clear status pill text showing active mode, action progress, and connection errors concisely.

## 6. Verification Plan
- **Backend unit tests (`unittest`):** Extend `tests/test_reeman_slam_map_endpoints.py` to cover list/merge with PC backup, save+rename+backup, apply, rename, delete, and invalid input handling.
- **Android unit tests (`testAdminDebugUnitTest`):**
  - Test `ReemanSavedMap` parsing and heading angle math (`atan2` / degree normalization).
  - Test route-cache fallback behavior in `DamanRobotController`.
- **On-device check (manual):**
  - Verify `slamTopBar` sits cleanly below the tablet status bar (clock, Wi-Fi, battery).
  - Verify every button responds promptly with visible feedback while polling is active.
  - Verify saving a named map (`"AI Lab 4"`), viewing it in **Maps**, renaming, applying, and PC backup file creation.
  - Verify Relocate tap + drag arrow + angle buttons + Confirm sends the expected `(x, y, theta)`.

## 7. Open Questions / Left to Builder
- Safe filename slugging for PC backups (`re.sub(r"[^a-zA-Z0-9_-]+", "_", name)` with map ID fallback).
- Exact Reeman `rename_map` payload key tolerance: Reeman firmware accepts `{"name": id, "alias": alias}`; backend can preserve compatibility cleanly and still persist the alias in PC backup metadata even if firmware returns an error.
