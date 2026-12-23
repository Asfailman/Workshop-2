# SLAM Robot Speaking Tour v2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Separate normal `+ Loop Pt` patrol from a dedicated **Speaking Mode** in `SlamMapActivity`, where admins draw a navigable **Speaking Path** (`Path Pt`) and place **Object Info Points** (`Info Pt`) on objects so the robot drives its path repeatedly and stops by itself to speak via the chest tablet when near an Info Point (with no `hands_up` gesture).

**Architecture:** `SlamMapActivity` uses a 2-tab bottom-left panel (`Loop` vs `Speaking`) with completely independent waypoint lists and `SlamMapView` overlays so `+ Loop Pt` and Speaking Tour never connect. `ReemanLoopService` drives `path_points` via Reeman SLAM nav, checks live pose proximity to un-spoken `info_points` on each poll, cancels/pauses nav to emit `speaking_event` + dwell when within `trigger_radius_m`, and resumes the active path leg. `MainActivity` (`user` flavor) continues polling `reeman/loop/status` and speaking `speaking_event` via `TextToSpeech`.

**Tech Stack:** Python 3.10+ (FastAPI, Pydantic, `unittest`), Kotlin Android (`minSdk = 23`, `compileSdk = 35`, Coroutines, `Canvas`, JUnit 4).

**Spec:** [2026-12-18-slam-speaking-tour-v2-design.md](file:///c:/UTeM/Workshop-2/docs/superpowers/specs/2026-12-18-slam-speaking-tour-v2-design.md)

## Global Constraints
- No `hands_up` / `dispatch_gesture` calls in the speaking tour.
- Never mix or connect `loopWaypoints` (`+ Loop Pt`) with `speakingPathPoints` or `speakingInfoPoints`.
- Never send a Reeman navigation goal (`POST /cmd/nav`) to an `Info Pt` coordinate; only navigate to `path_points`.
- Minimum 2 `path_points` required to start a repeating loop.
- Android `minSdk = 23`, `compileSdk = 35`, dual flavors `admin` and `user`.

## Review Focus
1. **Proximity trigger mid-leg must resume the interrupted `path_point`** -> After dwelling for speech, `ReemanLoopService` must re-issue `send_reeman_nav` to `path_points[idx]`, not skip to `idx + 1` (pinned in Task 1).
2. **Same `info_point` must not re-trigger while paused or driving away in the same lap, but MUST trigger again on the next lap** -> `spoken_in_lap` set resets on `idx == 0` (pinned in Task 1).
3. **Resuming after low-battery auto-charge or `/summon` must preserve `info_points` and `mode`** -> `_paused_info_points` / `_info_points` preserved across pause/resume (pinned in Task 1).
4. **Clearing or starting normal `+ Loop Pt` must not clear or alter `speakingPathPoints` / `speakingInfoPoints` (and vice versa)** -> Separate lists, separate map setters, separate Clear buttons (pinned in Task 2 & Task 3).
5. **Backward compatibility if an old `speaking_tour.json` list exists on disk** -> `load_speaking_tour()` handles both `{"path_points", "info_points"}` dict and legacy list without crashing (pinned in Task 1).

---

### Task 1: Backend Proximity Speaking Tour (`ReemanLoopService` & `robot.py`)

**Files:**
- Modify: `module_1_back_end/backend/services/reeman_loop_service.py`
- Modify: `module_1_back_end/backend/api/v1/robot.py`
- Test: `tests/test_reeman_speaking_tour.py`

**Interfaces:**
- Produces:
  - `ReemanSpeakingInfoPoint(name: str, x: float, y: float, speech_text: str, trigger_radius_m: float = 1.2)`
  - `ReemanSpeakingTourPayload(path_points: List[ReemanLoopPoint], info_points: List[ReemanSpeakingInfoPoint])`
  - `GET / POST / DELETE /api/v1/robot/reeman/speaking-tour` -> `{"path_points": [...], "info_points": [...]}`
  - `POST /api/v1/robot/reeman/loop/start` accepts optional `info_points: Optional[List[ReemanSpeakingInfoPoint]] = None` and `mode: str = "loop"`
  - `GET /api/v1/robot/reeman/loop/status` includes `"mode": str`, `"info_points": List[dict]`, `"speaking_event": Optional[dict]`

- [ ] **Step 1: Write failing tests in `tests/test_reeman_speaking_tour.py`**

Cover:
- `test_speaking_tour_v2_save_load_delete_and_legacy_list`: saves `path_points` + `info_points`, loads them back, handles corrupt JSON and legacy list format cleanly, deletes cleanly.
- `test_proximity_trigger_pauses_speaks_resumes_and_resets_per_lap`: robot starts driving toward `P1 -> P2`; when pose enters `trigger_radius_m` of `Info1`, `cancel_reeman_nav` + `send_reeman_speed(0, 0)` are called, `speaking_event` is emitted (and `dispatch_gesture` is NOT called), then `speaking_event` clears after dwell and `send_reeman_nav` is re-issued to the same `path_point`; `Info1` does not re-trigger in lap 1, and triggers again in lap 2.
- `test_http_v2_speaking_tour_and_loop_start_endpoints`: `POST/GET/DELETE /api/v1/robot/reeman/speaking-tour` and `POST /api/v1/robot/reeman/loop/start` with `mode="speaking"` and `info_points`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m unittest tests.test_reeman_speaking_tour -v`
Expected: FAIL.

- [ ] **Step 3: Implement proximity speaking tour & remove `dispatch_gesture` in `reeman_loop_service.py` and `robot.py`**

- Remove `_fire_hands_up_gesture` and all `dispatch_gesture` calls from `reeman_loop_service.py`.
- Add `_normalize_info_point` and update `save_speaking_tour(path_points, info_points)` / `load_speaking_tour() -> Dict[str, List[Dict[str, Any]]]` / `clear_speaking_tour()`.
- Update `start_loop(..., info_points=None, mode="loop")` and `pause_for_summon()` / `resume_from_summon()` / `get_status()`.
- In `_run_loop`, track `spoken_in_lap: set[int] = set()` (cleared whenever `idx == 0` on a new lap). On each poll when `self._info_points` is non-empty, find first `i` not in `spoken_in_lap` where `math.hypot(px - info["x"], py - info["y"]) <= info["trigger_radius_m"]`, cancel nav + stop speed, emit `speaking_event`, dwell, clear `speaking_event`, mark `i` in `spoken_in_lap`, and re-issue `send_reeman_nav` to `wp`.
- Update `robot.py` schemas and `/reeman/speaking-tour` + `/reeman/loop/start` endpoints.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\venv\Scripts\python.exe -m unittest tests.test_reeman_speaking_tour tests.test_reeman_auto_charge_loop -v`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add module_1_back_end/backend/services/reeman_loop_service.py module_1_back_end/backend/api/v1/robot.py tests/test_reeman_speaking_tour.py
git commit -m "feat(backend): proximity-triggered speaking tour with separated path and info points"
```

---

### Task 2: Android Models, `DamanRobotController` & `SlamMapView` Separated Overlays

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt`
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapView.kt`
- Modify: `app/src/test/java/com/example/aiguidance_bot/telemetry/DamanRobotControllerMapTest.kt`

**Interfaces:**
- Consumes: Task 1 `/api/v1/robot/reeman/speaking-tour` (`{"path_points", "info_points"}`) and `/api/v1/robot/reeman/loop/start` (`mode`, `info_points`).
- Produces:
  - `SpeakingInfoPoint(name: String, x: Double, y: Double, speechText: String, triggerRadiusM: Double = 1.2)`
  - `SpeakingTourData(pathPoints: List<ReemanSavedPosition>, infoPoints: List<SpeakingInfoPoint>)`
  - `DamanRobotController.startSpeakingTour(pathPoints: List<ReemanSavedPosition>, infoPoints: List<SpeakingInfoPoint>): Result<JSONObject>`
  - `DamanRobotController.saveSpeakingTour(pathPoints: List<ReemanSavedPosition>, infoPoints: List<SpeakingInfoPoint>): Result<JSONObject>`
  - `DamanRobotController.fetchSpeakingTour(): Result<SpeakingTourData>`
  - `DamanRobotController.parseSpeakingInfoPoints(arr: JSONArray?): List<SpeakingInfoPoint>`
  - `SlamMapView.setSpeakingTourOverlays(pathPoints: List<ReemanSavedPosition>, infoPoints: List<SpeakingInfoPoint>, activePathIndex: Int = -1)`

- [ ] **Step 1: Update `DamanRobotControllerMapTest.kt` with failing tests for `SpeakingTourData` & `startSpeakingTour`**
- [ ] **Step 2: Run unit test to verify it fails**

Run: `$env:JAVA_HOME = "C:\Users\asfai\.jdks\jbr-21.0.11"; .\gradlew.bat testAdminDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.DamanRobotControllerMapTest"`
Expected: FAIL.

- [ ] **Step 3: Implement `SpeakingInfoPoint`, `SpeakingTourData`, `startSpeakingTour`, updated `saveSpeakingTour` / `fetchSpeakingTour` in `DamanRobotController.kt`**
- [ ] **Step 4: Add `setSpeakingTourOverlays` in `SlamMapView.kt`**

Render `speakingPathPoints` (teal/emerald path + `P1, P2...` pins) and `speakingInfoPoints` (amber/orange object markers + dashed proximity circle) independently from `loopWaypoints` (blue `W1, W2...` pins).

- [ ] **Step 5: Run unit tests to verify they pass**

Run: `$env:JAVA_HOME = "C:\Users\asfai\.jdks\jbr-21.0.11"; .\gradlew.bat testAdminDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.DamanRobotControllerMapTest"`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt app/src/main/java/com/example/aiguidance_bot/ui/SlamMapView.kt app/src/test/java/com/example/aiguidance_bot/telemetry/DamanRobotControllerMapTest.kt
git commit -m "feat(android): separate speaking tour models, controller APIs, and map overlays"
```

---

### Task 3: Admin `SlamMapActivity` — `[Loop | Speaking]` Tabs (`Path Pt` + `Info Pt`)

**Files:**
- Modify: `app/src/main/res/layout/activity_slam_map.xml`
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt`

**Interfaces:**
- Consumes: Task 2 `SpeakingInfoPoint`, `SpeakingTourData`, `DamanRobotController.{startSpeakingTour, saveSpeakingTour, fetchSpeakingTour, clearSpeakingTour}`, and `SlamMapView.setSpeakingTourOverlays`.

- [ ] **Step 1: Update `activity_slam_map.xml` with `[Loop | Speaking]` tabs**

- Keep `Go`, `Save Pt`, `Relocate`, and `+ Loop Pt` (`rbAddLoopPoint`) in `rgTapMode` when **Loop** tab is active, with `btnLoopToggle` (`▶ Loop`) and `btnLoopClear` (`Clear`).
- When **Speaking** tab is active, show `Path Pt` (`rbSpeakingPath`) + `Info Pt` (`rbSpeakingInfo`) in `rgTapMode` (or a dedicated speaking radio group) and `btnSpeakingSave` (`Save`) + `btnSpeakingToggle` (`▶ Speak`) + `btnSpeakingClear` (`Clear`).

- [ ] **Step 2: Update `SlamMapActivity.kt` for completely separated Loop & Speaking states**

- Replace `ROBOT_SPEAKING` with `SPEAKING_PATH_POINT` and `SPEAKING_INFO_POINT` in `TapActionMode`.
- Keep `loopWaypoints` strictly for `ADD_LOOP_POINT` (`▶ Loop` / `Clear`).
- Add `speakingPathPoints` and `speakingInfoPoints` for `SPEAKING_PATH_POINT` and `SPEAKING_INFO_POINT`:
  - `SPEAKING_PATH_POINT` tap adds a navigable `ReemanSavedPosition(name = "P${speakingPathPoints.size + 1}", ...)` to `speakingPathPoints`.
  - `SPEAKING_INFO_POINT` tap opens the Label + Speech dialog and adds a `SpeakingInfoPoint` to `speakingInfoPoints`.
- On `onStart()`, auto-load `fetchSpeakingTour()` into `speakingPathPoints` and `speakingInfoPoints` (never into `loopWaypoints`).
- Wire `btnSpeakingSave` -> `saveSpeakingTour(speakingPathPoints, speakingInfoPoints)`.
- Wire `btnSpeakingToggle` -> `startSpeakingTour(speakingPathPoints, speakingInfoPoints)` (requiring `speakingPathPoints.size >= 2`).
- Wire `btnSpeakingClear` -> confirmation dialog -> stop active speaking loop + clear `speakingPathPoints` & `speakingInfoPoints` + `clearSpeakingTour()`.
- In `pollTelemetryOnce()`, route `mode == "speaking"` to `speakingPathPoints`/`speakingInfoPoints` and `mode == "loop"` to `loopWaypoints` so they never cross-contaminate.

- [ ] **Step 3: Build & test both Android flavors + Python backend tests**

Run:
- `$env:JAVA_HOME = "C:\Users\asfai\.jdks\jbr-21.0.11"; .\gradlew.bat testAdminDebugUnitTest testUserDebugUnitTest assembleAdminDebug assembleUserDebug`
- `.\venv\Scripts\python.exe -m unittest tests.test_reeman_speaking_tour tests.test_reeman_auto_charge_loop -v`
Expected: `BUILD SUCCESSFUL` and all Python tests PASS.

- [ ] **Step 4: Commit**

```bash
git add app/src/main/res/layout/activity_slam_map.xml app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt
git commit -m "feat(admin): separate Loop and Speaking tabs with Path Pt and Info Pt in SlamMapActivity"
```
