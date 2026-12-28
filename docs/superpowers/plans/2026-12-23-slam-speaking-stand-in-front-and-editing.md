# SLAM Speaking Stand-in-Front, Dual Save/Load & Point Editing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the Speaking Tour to navigate to a stand-in-front pose facing each Info Point with a concurrent `hands_up` pointing gesture and fixed 5.0 s dwell, add independent Save/Load for Loop Patrol (`loop_patrol.json`), and add per-point Move/Reorder/Edit/Delete with automatic renumbering on both Loop and Speaking tabs.

**Architecture:** The backend (`ReemanLoopService` + `robot.py`) gains atomic `loop_patrol.json` persistence and replaces the early `1.2 m` radius cutoff with per-leg Info Point assignment, segment-projected stand-in-front pose calculation, daemon-threaded `dispatch_gesture("hands_up", hold_seconds=5.0)`, and fixed `5.0 s` dwell. The Android admin app (`SlamMapActivity`, `SlamMapView`, `DamanRobotController`) adds `/reeman/loop-path` calls, a pure JVM-testable `PointListEditor` helper for move/reorder/delete-with-renumbering, epoch-guarded auto-load for both tabs, and a compact `Points` dialog + tap-to-move workflow.

**Tech Stack:** Python 3 / FastAPI / unittest (`module_1_back_end/`), Kotlin / Android (`minSdk = 23`, `compileSdk = 35`) / JUnit 4 (`app/`).

**Spec:** `docs/superpowers/specs/2026-12-23-slam-speaking-stand-in-front-and-editing-design.md`

## Global Constraints

- Never mix or connect `loopWaypoints` with `speakingPathPoints` or `speakingInfoPoints`.
- Fixed dwell duration of `5.0` seconds (`SPEAKING_DWELL_S = 5.0`) per Info Point — no text-length stretching.
- Never cancel navigation early solely because the robot enters a wide radius around an Info Point.
- Never fail the speaking tour if `dispatch_gesture("hands_up", hold_seconds=5.0)` returns `unsupported_by_bridge` or raises an error.
- Never navigate directly onto raw Info Point coordinates; always use the computed stand-in-front pose offset toward the path.
- Android `minSdk = 23`, `compileSdk = 35`, dual flavors `admin` and `user`; keep `speaking_event` payload shape (`event_id`, `label`, `speech_text`, `info_index`, `lap`) unchanged.
- Minimum 2 path points required to start either Loop Patrol or Speaking Tour.
- Edits (move/reorder/delete) remain local in memory until the user taps **Save**; block editing on a tab while that tab's loop/tour is actively running.

## Review Focus

1. **Corrupt or missing `loop_patrol.json`** — `load_loop_path()` must return `[]` without crashing the backend or breaking `SlamMapActivity` auto-load.
2. **Info Point sitting directly on a path segment (distance `0.0 m` from path)** — `_compute_stand_pose()` must avoid division-by-zero when normalizing the vector from `info` to the projected point, falling back to the leg direction.
3. **Stand-in-front nav fails (`move_base` status `4`) or times out** — `_run_loop()` must mark that Info Point spoken for the lap, update `status_text`, skip speaking/gesture there, and continue to the next waypoint instead of stalling.
4. **Slow or failing `dispatch_gesture` HTTP call** — running `dispatch_gesture("hands_up", hold_seconds=5.0)` on a daemon thread must never delay `speaking_event` emission or crash the tour loop.
5. **Deleting a point with a custom name (e.g., `"Printer"`) vs. default name (`"W1"`, `"P2"`, `"I1"`)** — auto-renumbering must renumber default-named points (`W1, W2…`, `P1, P2…`, `I1, I2…`) without overwriting user-entered custom names.

---

### Task 1: Backend Loop Path Persistence & HTTP Endpoints

**Files:**
- Modify: `module_1_back_end/backend/services/reeman_loop_service.py:1-185`
- Modify: `module_1_back_end/backend/api/v1/robot.py:350-395`
- Test: `tests/test_reeman_speaking_tour.py`

**Interfaces:**
- Consumes: existing `ReemanLoopService._normalize_point(pt, idx)` and atomic temp-file write pattern from `save_speaking_tour`.
- Produces:
  - `DEFAULT_LOOP_PATROL_FILE` (`knowledge_base/data/loop_patrol.json`)
  - `ReemanLoopService(tour_file: Optional[Path] = None, loop_file: Optional[Path] = None)`
  - `save_loop_path(points: List[Dict[str, Any]]) -> List[Dict[str, Any]]`
  - `load_loop_path() -> List[Dict[str, Any]]`
  - `clear_loop_path() -> List[Dict[str, Any]]`
  - HTTP `GET /api/v1/robot/reeman/loop-path` -> `{"points": [...]}`
  - HTTP `POST /api/v1/robot/reeman/loop-path` body `{"points": [...]}` -> `{"points": [...]}`
  - HTTP `DELETE /api/v1/robot/reeman/loop-path` -> `{"points": []}`

- [ ] **Step 1: Write failing persistence & HTTP tests in `tests/test_reeman_speaking_tour.py`**

```python
def test_loop_path_save_load_clear_and_corrupt_json(self):
    assert self.service.load_loop_path() == []
    self.loop_path.write_text("{bad json", encoding="utf-8")
    assert self.service.load_loop_path() == []
    pts = [
        {"name": "W1", "x": 1.0, "y": 2.0, "theta_deg": 0.0},
        {"name": "W2", "x": 3.0, "y": 4.0, "theta_deg": 90.0},
    ]
    saved = self.service.save_loop_path(pts)
    assert len(saved) == 2
    assert self.service.load_loop_path() == saved
    assert self.service.clear_loop_path() == []
    assert self.service.load_loop_path() == []

def test_http_loop_path_endpoints_independent_of_speaking_tour(self):
    # Verify POST/GET/DELETE /api/v1/robot/reeman/loop-path do not touch speaking-tour
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run: `venv\Scripts\python.exe -m pytest tests/test_reeman_speaking_tour.py -k "loop_path" -v`
Expected: FAIL (`AttributeError` / `404 Not Found`).

- [ ] **Step 3: Implement `loop_patrol.json` methods in `reeman_loop_service.py` and routes in `robot.py`**

Add `DEFAULT_LOOP_PATROL_FILE`, optional `loop_file` parameter on `ReemanLoopService.__init__`, atomic `save_loop_path`, `load_loop_path`, and `clear_loop_path` (returning `[]` on missing/corrupt JSON). Add `ReemanLoopPathPayload` and `GET / POST / DELETE /reeman/loop-path` in `robot.py`. Keep `speaking_tour.json` and `/reeman/speaking-tour` untouched.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python.exe -m pytest tests/test_reeman_speaking_tour.py -k "loop_path" -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add module_1_back_end/backend/services/reeman_loop_service.py module_1_back_end/backend/api/v1/robot.py tests/test_reeman_speaking_tour.py
git commit -m "feat: add independent loop_patrol.json persistence and API"
```

---

### Task 2: Stand-in-Front Navigation, Concurrent `hands_up` Gesture & Fixed 5.0 s Dwell

**Files:**
- Modify: `module_1_back_end/backend/services/reeman_loop_service.py:12-20, 380-535`
- Test: `tests/test_reeman_speaking_tour.py`

**Interfaces:**
- Consumes: `robot_motion_service.send_reeman_nav`, `cancel_reeman_nav`, `send_reeman_speed`, `get_reeman_pose`, `get_reeman_movebase_status`, `dispatch_gesture("hands_up", hold_seconds=5.0)`.
- Produces:
  - `DEFAULT_STANDOFF_M = 0.6`
  - `_compute_stand_pose(info: Dict[str, Any], leg_start: Dict[str, Any], leg_end: Dict[str, Any], standoff_m: float = DEFAULT_STANDOFF_M) -> Tuple[float, float, float]` (returns `(stand_x, stand_y, stand_theta_rad)`)
  - `_assign_info_points_to_legs(path_points: List[Dict[str, Any]], info_points: List[Dict[str, Any]]) -> Dict[int, List[Tuple[float, int, Dict[str, Any]]]]` (maps `leg_end_idx` to list of `(projection_t, info_idx, info)` sorted by `t`)
  - `_dispatch_gesture_async(gesture: str, hold_seconds: float) -> None` (daemon thread swallowing exceptions)
  - Updated `_run_loop()` behavior:
    - On Lap 1 starting at `idx == 0` (`wp = P1`), skip Info Points assigned to closing leg `Pn -> P1` until the robot actually traverses `Pn -> P1`.
    - For each un-spoken Info Point on the current leg: navigate to `(stand_x, stand_y, stand_theta_rad)`, poll until arrived (`hypot <= ARRIVAL_RADIUS_M`), `move_base` status `4`/completion, or `LEG_TIMEOUT_S`.
    - On `move_base` status `4` or timeout: mark spoken for lap, update `status_text`, skip speaking/gesture, continue to next target.
    - On arrival: `cancel_reeman_nav()`, `send_reeman_speed(0.0, 0.0)`, call `_dispatch_gesture_async("hands_up", SPEAKING_DWELL_S)`, emit `speaking_event`, dwell for fixed `SPEAKING_DWELL_S` (`5.0 s`, no text-length stretch), clear `speaking_event`, mark spoken for lap.
    - Then navigate to the leg's target waypoint `wp`.
    - Reset `spoken_in_lap` when `idx` wraps to `0`.

- [ ] **Step 1: Update & add unit tests in `tests/test_reeman_speaking_tour.py`**

Add tests for:
- `test_compute_stand_pose_faces_info_point_and_handles_zero_distance`: checks offset is `0.6 m` toward the path segment, `theta == atan2(info.y - stand.y, info.x - stand.x)`, and zero-distance info point does not raise `ZeroDivisionError`.
- `test_speaking_tour_navigates_stand_in_front_gestures_and_fixed_dwell`: verifies `send_reeman_nav` is called with the stand-in-front pose (not cancelling early at `1.2 m`), `dispatch_gesture("hands_up", hold_seconds=...)` is called concurrently, `speaking_event` is emitted and cleared after fixed `SPEAKING_DWELL_S` even for very long text (300+ chars), and tour resumes to `wp` and resets on lap 2.
- `test_speaking_tour_skips_info_on_nav_failure_and_ignores_gesture_error`: verifies `status 4` skips speaking without stalling and `dispatch_gesture` returning `unsupported_by_bridge` or raising does not abort the tour.
- `test_lap1_starts_at_p1_without_closing_leg_detour`: verifies Info Points assigned to `Pn -> P1` are NOT visited before reaching `P1` on Lap 1, and ARE visited when traversing `Pn -> P1`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python.exe -m pytest tests/test_reeman_speaking_tour.py -v`
Expected: FAIL against old radius-cancel / no-gesture behavior.

- [ ] **Step 3: Implement `_compute_stand_pose`, `_assign_info_points_to_legs`, `_dispatch_gesture_async`, and updated `_run_loop` in `reeman_loop_service.py`**

Keep existing `test_loop_mode_ignores_info_points_and_status4_advances_without_speaking`, `test_low_battery_auto_charge_mid_leg_during_speaking_tour`, and `test_pause_for_summon_and_resume_preserves_info_points_and_mode` passing. Also surface `send_reeman_nav` error details cleanly in `status_text`.

- [ ] **Step 4: Run full speaking tour & loop test suites**

Run: `venv\Scripts\python.exe -m pytest tests/test_reeman_speaking_tour.py tests/test_reeman_auto_charge_loop.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add module_1_back_end/backend/services/reeman_loop_service.py tests/test_reeman_speaking_tour.py
git commit -m "feat: navigate stand-in-front pose, raise hand, and dwell 5s on speaking tour"
```

---

### Task 3: Android Loop Path API & Pure `PointListEditor` Helper

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt:645-732`
- Create: `app/src/main/java/com/example/aiguidance_bot/ui/PointListEditor.kt`
- Test: `app/src/test/java/com/example/aiguidance_bot/ui/PointListEditorTest.kt`

**Interfaces:**
- Consumes: `ReemanSavedPosition`, `SpeakingInfoPoint`, existing `getBackendJson` / `postBackendJson` / `deleteBackendJson` / `serializeReemanPoints` / `parseReemanLoopPoints`.
- Produces:
  - `DamanRobotController.saveLoopPath(points: List<ReemanSavedPosition>): Result<JSONObject>`
  - `DamanRobotController.fetchLoopPath(): Result<List<ReemanSavedPosition>>`
  - `DamanRobotController.clearLoopPath(): Result<JSONObject>`
  - `PointListEditor.deleteAndRenumberPositions(list: List<ReemanSavedPosition>, index: Int, prefix: String): List<ReemanSavedPosition>`
  - `PointListEditor.deleteAndRenumberInfoPoints(list: List<SpeakingInfoPoint>, index: Int, prefix: String): List<SpeakingInfoPoint>`
  - `PointListEditor.movePosition(list: List<ReemanSavedPosition>, fromIndex: Int, toIndex: Int, prefix: String): List<ReemanSavedPosition>`
  - `PointListEditor.moveInfoPoint(list: List<SpeakingInfoPoint>, fromIndex: Int, toIndex: Int, prefix: String): List<SpeakingInfoPoint>`
  - `PointListEditor.reposition(list: List<ReemanSavedPosition>, index: Int, newX: Double, newY: Double): List<ReemanSavedPosition>`
  - `PointListEditor.repositionInfo(list: List<SpeakingInfoPoint>, index: Int, newX: Double, newY: Double): List<SpeakingInfoPoint>`
  - Renumber rule: only names matching `Regex("^${Regex.escape(prefix)}\\d+$")` are renamed to `"$prefix${i + 1}"`; custom names (e.g. `"Printer"`, `"Door"`) are preserved unchanged.

- [ ] **Step 1: Write failing JVM unit tests in `PointListEditorTest.kt`**

Test:
- Deleting index `0` from `[W1, W2, W3]` returns `[W1, W2]` with old `W2` and `W3` coordinates.
- Deleting index `0` from `[W1, "Printer", W3]` returns `["Printer", W2]` (custom name preserved).
- `movePosition` swaps index `0 -> 1` and renumbers default names; out-of-bounds indices return the list unchanged.
- `reposition` and `repositionInfo` update `(x, y)` while keeping `name`, `thetaDeg`, and `speechText`.
- `deleteAndRenumberInfoPoints` and `moveInfoPoint` behave identically for prefix `"I"`.

- [ ] **Step 2: Run JVM unit tests to verify they fail**

Run: `.\gradlew.bat testAdminDebugUnitTest --tests com.example.aiguidance_bot.ui.PointListEditorTest`
Expected: FAIL (`PointListEditor` not found).

- [ ] **Step 3: Implement `PointListEditor.kt` and add `saveLoopPath` / `fetchLoopPath` / `clearLoopPath` in `DamanRobotController.kt`**

- [ ] **Step 4: Run JVM unit tests to verify they pass**

Run: `.\gradlew.bat testAdminDebugUnitTest --tests com.example.aiguidance_bot.ui.PointListEditorTest`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt app/src/main/java/com/example/aiguidance_bot/ui/PointListEditor.kt app/src/test/java/com/example/aiguidance_bot/ui/PointListEditorTest.kt
git commit -m "feat: add Loop Path API client and PointListEditor renumbering helper"
```

---

### Task 4: `SlamMapView` Move-Highlight & Stand-in-Front Pin Visuals

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapView.kt:110-445`

**Interfaces:**
- Consumes: existing `loopWaypoints`, `speakingPathPoints`, `speakingInfoPoints`.
- Produces:
  - `setEditingHighlight(kind: String?, index: Int)` where `kind` is `"loop"`, `"speaking_path"`, `"speaking_info"`, or `null`.
  - Visual highlight ring (cyan dashed/bold) drawn around the point currently being moved so the admin sees which point will reposition on the next map tap.
  - Softened/subtle stand-in-front Info marker (remove prominent wide dashed stop-trigger ring that implied early radius cancellation).

- [ ] **Step 1: Add `editingHighlightKind` / `editingHighlightIndex`, `setEditingHighlight(...)`, and highlight ring drawing in `SlamMapView.kt`**

Ensure `loopWaypoints` and `speakingPathPoints` + `speakingInfoPoints` remain completely separate visually, and soften `speakingInfoRadiusPaint` / omit the filled stop ring in `drawSpeakingInfoPoints`.

- [ ] **Step 2: Compile Android admin debug to verify no syntax/type errors**

Run: `.\gradlew.bat compileAdminDebugKotlin`
Expected: BUILD SUCCESSFUL.

- [ ] **Step 3: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/ui/SlamMapView.kt
git commit -m "feat: highlight point selected for move in SlamMapView"
```

---

### Task 5: `SlamMapActivity` & Layout — Dual Auto-Load/Save, Independent Tabs & Points Editor Dialog

**Files:**
- Modify: `app/src/main/res/layout/activity_slam_map.xml:420-560`
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt`

**Interfaces:**
- Consumes:
  - `DamanRobotController.fetchLoopPath()`, `saveLoopPath(...)`, `clearLoopPath()` (Task 3)
  - `DamanRobotController.fetchSpeakingTour()`, `saveSpeakingTour(...)`, `clearSpeakingTour()` (existing)
  - `PointListEditor.*` (Task 3)
  - `SlamMapView.setEditingHighlight(...)` (Task 4)
- Produces:
  - Loop tab buttons: `▶ Loop`, `Save`, `Points`, `Clear` (`btnLoopSave`, `btnLoopPoints`)
  - Speaking tab buttons: `▶ Speak`, `Save`, `Points`, `Clear` (`btnSpeakingPoints`)
  - Pending move-edit state `pendingMoveTarget: PendingMoveTarget?` (`LOOP`, `SPEAKING_PATH`, `SPEAKING_INFO`, `index`)
  - Both `loopWaypoints` and `speakingPathPoints`/`speakingInfoPoints` auto-load independently on `onStart()` (guarded by `loopEpoch` and `speakingEpoch`).
  - Switching tabs preserves both lists untouched and clears any pending move-edit highlight cleanly.
  - `Points` dialog lets the user:
    - **Move on Map** (sets `pendingMoveTarget`, calls `setEditingHighlight`, next map tap calls `PointListEditor.reposition*` instead of adding a new point)
    - **Move Up / Move Down** (calls `PointListEditor.move*`)
    - **Edit Label / Speech** (for Speaking Info Points)
    - **Delete** (calls `PointListEditor.deleteAndRenumber*`)
  - Editing is blocked with a short toast if that tab's loop/tour is currently running.
  - `btnLoopClear` clears both in-memory `loopWaypoints` and backend `clearLoopPath()`.

- [ ] **Step 1: Add `btnLoopSave`, `btnLoopPoints`, and `btnSpeakingPoints` to `activity_slam_map.xml`**

Keep the action bars compact so both tabs fit cleanly on phone and tablet landscape screens.

- [ ] **Step 2: Wire dual auto-load, Loop Save/Clear, `pendingMoveTarget` map-tap interception, tab-switch cleanup, and `Points` editor dialogs in `SlamMapActivity.kt`**

Ensure `onStart()` auto-loads both `fetchLoopPath()` (guarded by `loopEpoch`) and `fetchSpeakingTour()` (guarded by `speakingEpoch`) without overwriting user edits. Ensure `selectBottomTab(...)` never clears either list and cancels `pendingMoveTarget`.

- [ ] **Step 3: Run Android compile + unit tests and backend pytest verification**

Run: `.\gradlew.bat testAdminDebugUnitTest compileAdminDebugKotlin`
Run: `venv\Scripts\python.exe -m pytest tests/test_reeman_speaking_tour.py tests/test_reeman_auto_charge_loop.py -v`
Expected: Both PASS / BUILD SUCCESSFUL.

- [ ] **Step 4: Commit**

```bash
git add app/src/main/res/layout/activity_slam_map.xml app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt
git commit -m "feat: add dual save/load and per-point move/reorder/delete editor to SlamMapActivity"
```
