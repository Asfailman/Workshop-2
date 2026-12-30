# SLAM Loop & Speaking Named Save Points — Design

**Date:** 2026-12-30
**Status:** Draft (awaiting approval)
**Size:** Small change

## Intent & Why

On the SLAM Map screen, both the **Loop** tab and the **Speaking** tab currently only support a single saved file on the server (`loop_patrol.json` and `speaking_tour.json`). Saving overwrites the previous route, and tapping **Clear** deletes the saved file on the server. Users need to save multiple named routes/tours, clear the screen to build a new one, and reopen any previous save point later.

## Goals

- Allow saving multiple named save points independently for **Loop** and **Speaking** on the backend server.
- Add a **Saves** button to both bottom action bars (`[▶] [Save] [Saves] [Points] [Clear]`).
- Let **Save** prompt for a name (and when a save point is currently loaded, offer to **Update** it or **Save as New**).
- Let **Saves** open a picker dialog listing saved entries (name, point count, timestamp/metadata) with **Load**, **Rename**, and **Delete** actions.
- Change **Clear** on both tabs so it **only clears the points on screen** (and stops any active loop/tour), never deleting saved points on the server.
- Keep existing auto-load on screen open via the current active save files (`loop_patrol.json` / `speaking_tour.json`).

## Non-Goals

- Changing how the robot executes a loop or speaking tour.
- Adding cloud sync, user accounts, or cross-map filtering for save points (save points live on the backend alongside existing patrol/tour JSON files).
- Redesigning the top bar **Maps** dialog or the **Points** editor dialog.

## Anti-Goals

- **Clear** must never delete or overwrite a named save point or the persisted server list.
- No silent overwriting of an unrelated named save point when saving a newly created route.

## Constraints

- Reuse existing backend atomic JSON write pattern (`tempfile` + `os.replace`) in `reeman_loop_service.py`.
- Keep the bottom-left overlay compact and usable on portrait phones (~360dp width).
- Preserve backwards compatibility with existing `GET/POST/DELETE /reeman/loop-path` and `/reeman/speaking-tour` endpoints.

## Approaches Considered

1. **Named Save Points on the Server (Chosen):** Add `loop_patrol_saves.json` and `speaking_tour_saves.json` in `module_1_back_end` plus list/save/rename/delete endpoints, and add a **Saves** button on both Android tabs. Matches the existing server-backed **Maps** pattern so save points persist across devices and app reinstalls.
2. **Phone-Only Local Save Points:** Store named saves in Android `SharedPreferences` with no backend changes. Rejected because saves would be lost on reinstall or switching devices, inconsistent with existing server-backed saves.
3. **Keep 4-Button Bar & Tuck Inside `Points`:** Hide save/load inside the existing `Points` dialog. Rejected because it adds an extra tap and makes switching saves less discoverable.

## Decided Behavior

### Backend (`module_1_back_end/backend/services/reeman_loop_service.py` & `backend/api/v1/robot.py`)

- **Storage files** (next to `loop_patrol.json` and `speaking_tour.json` in `knowledge_base/data/`):
  - `loop_patrol_saves.json`: `{ "saves": [ { "id": "<uuid>", "name": "...", "points": [...], "updated_at": "<iso>" } ] }`
  - `speaking_tour_saves.json`: `{ "saves": [ { "id": "<uuid>", "name": "...", "path_points": [...], "info_points": [...], "updated_at": "<iso>" } ] }`
- **New REST endpoints:**
  - Loop:
    - `GET /reeman/loop-path/saves` — list all named loop save points
    - `POST /reeman/loop-path/saves` — create a new save point (`name`, `points`); optionally accept `save_id` to update an existing one
    - `PATCH /reeman/loop-path/saves/{save_id}` — rename (or update name/points)
    - `DELETE /reeman/loop-path/saves/{save_id}` — delete a single named save point
  - Speaking:
    - `GET /reeman/speaking-tour/saves` — list all named speaking tour save points
    - `POST /reeman/speaking-tour/saves` — create or update a save point (`name`, `path_points`, `info_points`, optional `save_id`)
    - `PATCH /reeman/speaking-tour/saves/{save_id}` — rename (or update name/points)
    - `DELETE /reeman/speaking-tour/saves/{save_id}` — delete a single named save point
- Existing `save_loop_path` / `load_loop_path` / `save_speaking_tour` / `load_speaking_tour` stay intact so startup auto-load continues to work seamlessly.

### Android (`DamanRobotController.kt`, `activity_slam_map.xml`, `SlamMapActivity.kt`)

- **Layout:** Add `btnLoopSaves` (`Saves`) and `btnSpeakingSaves` (`Saves`) right after `Save` on each tab's horizontal action bar:
  - Loop: `[▶ Loop (N)] [Save] [Saves] [Points] [Clear]`
  - Speaking: `[▶ Speak (N)] [Save] [Saves] [Points] [Clear]`
- **Tracking current save:** Hold `activeLoopSaveId` / `activeLoopSaveName` and `activeSpeakingSaveId` / `activeSpeakingSaveName` in `SlamMapActivity` (reset to `null` when **Clear** is tapped).
- **Save flow:**
  - If no active save is loaded: prompt for a name → create new named save on server and also update the active single-slot file (`loop_patrol.json` / `speaking_tour.json`).
  - If an active save is already loaded: offer **Update "<name>"** or **Save as New**.
- **Saves flow:**
  - Fetch the list from the server and display an `AlertDialog` showing each save's name and point count (e.g. `Morning Patrol — 4 pts` or `Lab Tour — 3 path, 2 info`).
  - Tapping a save opens actions: **Load**, **Rename**, **Delete**.
  - Loading replaces the on-screen points (stopping any active run first), updates the map overlay and active save ID/name, and syncs the active single-slot file on the server so reopening the screen remembers it.
- **Clear flow:**
  - Stops any active loop/tour, clears the on-screen points and map overlays, resets active save ID/name to `null`.
  - Does **not** call `DELETE /reeman/loop-path`, `DELETE /reeman/speaking-tour`, or delete any named save point.

## Left to the Builder

- Exact Kotlin data class names (`LoopSavePoint`, `SpeakingTourSavePoint`, etc.) and small helper methods to avoid duplicating dialog logic across Loop and Speaking.
- Exact button horizontal padding / font size tweaks if needed so 5 buttons fit comfortably on a 360dp portrait screen.
- Unit tests for the new backend service save/list/update/rename/delete methods and JSON parsing tests on Android.
