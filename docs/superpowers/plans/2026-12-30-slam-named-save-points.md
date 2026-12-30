# SLAM Loop & Speaking Named Save Points Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add server-persisted named save points for both Loop Patrol and Speaking Tour on the SLAM Map screen, with a **Saves** picker (load, rename, delete), save/update naming prompts, and screen-only **Clear** behavior.

**Architecture:** Extend `ReemanLoopService` with atomic JSON storage for named save lists (`loop_patrol_saves.json` and `speaking_tour_saves.json`), expose CRUD REST endpoints in `robot.py`, add Kotlin models/parsers/API methods in `DamanRobotController.kt` (adding a `PATCH` helper alongside existing `GET`/`POST`/`DELETE`), and wire `btnLoopSaves` / `btnSpeakingSaves` plus active-save tracking and screen-only `Clear` in `activity_slam_map.xml` and `SlamMapActivity.kt`.

**Tech Stack:** Python / FastAPI / pytest (`module_1_back_end`), Android / Kotlin / AppCompat / coroutines / JUnit (`app`).

**Spec:** [2026-12-30-slam-named-save-points-design.md](file:///c:/UTeM/Workshop-2/docs/superpowers/specs/2026-12-30-slam-named-save-points-design.md)

## Global Constraints

- Reuse atomic JSON writes (`tempfile.NamedTemporaryFile` + `fsync` + `os.replace`) in `reeman_loop_service.py`.
- Keep existing `GET/POST/DELETE /reeman/loop-path` and `/reeman/speaking-tour` endpoints intact so startup auto-load keeps working.
- **Clear** on both tabs must only clear on-screen points and stop any active run — never call `DELETE /reeman/loop-path`, `DELETE /reeman/speaking-tour`, or delete any named save point.
- Keep the bottom-left action bar compact and usable on ~360dp portrait screens (`[▶] [Save] [Saves] [Points] [Clear]`).
- No silent overwriting of an unrelated named save point.

## Review Focus

- Saving with a blank or whitespace-only name must be rejected (backend `400`/`422`, Android toast without calling API).
- Calling `PATCH` or `DELETE` with a non-existent `save_id` must return `404`, not silently succeed or wipe other saves.
- Corrupt or missing `loop_patrol_saves.json` / `speaking_tour_saves.json` must return `[]` rather than crashing the server.
- Tapping **Clear** after loading a named save must clear the screen, stop any active run, reset `activeLoopSaveId` / `activeSpeakingSaveId` to `null`, and leave both the named save list and the active single-slot file untouched.
- Loading a named save while a loop or speaking tour is currently running must stop the active run before replacing on-screen points and overlays.

---

## File Structure

- Modify: `module_1_back_end/backend/services/reeman_loop_service.py` — add named save-list persistence helpers and CRUD methods for Loop and Speaking.
- Modify: `module_1_back_end/backend/api/v1/robot.py` — add Pydantic models and `GET/POST/PATCH/DELETE` endpoints under `/reeman/loop-path/saves` and `/reeman/speaking-tour/saves`.
- Create: `tests/test_reeman_named_saves.py` — pytest coverage for service CRUD, validation, corrupt file handling, and FastAPI endpoints.
- Modify: `app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt` — add `LoopSavePoint`, `SpeakingTourSavePoint`, JSON parsers, `patchBackendJson` helper, and 8 API methods.
- Create: `app/src/test/java/com/example/aiguidance_bot/telemetry/NamedSavePointsTest.kt` — JUnit tests for JSON parsing of loop and speaking named save lists.
- Modify: `app/src/main/res/layout/activity_slam_map.xml` — add `btnLoopSaves` and `btnSpeakingSaves` buttons with compact padding for 360dp portrait width.
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt` — wire active save tracking, **Save** (name / update vs save-as-new), **Saves** (load / rename / delete), and screen-only **Clear**.

---

### Task 1: Backend named save-point storage in `ReemanLoopService`

**Files:**
- Modify: `module_1_back_end/backend/services/reeman_loop_service.py`
- Create: `tests/test_reeman_named_saves.py`

**Interfaces:**
- Produces on `ReemanLoopService`:
  - `__init__(..., tour_saves_file: Optional[Path] = None, loop_saves_file: Optional[Path] = None)`
  - `list_loop_saves(self) -> List[Dict[str, Any]]`
  - `save_loop_save(self, name: str, points: List[Dict[str, Any]], save_id: Optional[str] = None) -> Dict[str, Any]`
  - `update_loop_save(self, save_id: str, name: Optional[str] = None, points: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]` (raises `KeyError` if not found)
  - `delete_loop_save(self, save_id: str) -> bool` (`True` if removed, `False` if not found)
  - `list_speaking_saves(self) -> List[Dict[str, Any]]`
  - `save_speaking_save(self, name: str, path_points: List[Dict[str, Any]], info_points: Optional[List[Dict[str, Any]]] = None, save_id: Optional[str] = None) -> Dict[str, Any]`
  - `update_speaking_save(self, save_id: str, name: Optional[str] = None, path_points: Optional[List[Dict[str, Any]]] = None, info_points: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]` (raises `KeyError` if not found)
  - `delete_speaking_save(self, save_id: str) -> bool`
- Save record shape:
  - Loop: `{"id": "<uuid4 hex>", "name": "<trimmed>", "points": [...], "updated_at": "<UTC ISO-8601>"}`
  - Speaking: `{"id": "<uuid4 hex>", "name": "<trimmed>", "path_points": [...], "info_points": [...], "updated_at": "<UTC ISO-8601>"}`

- [ ] **Step 1: Write failing unit tests in `tests/test_reeman_named_saves.py`**
  - `test_loop_saves_crud_lifecycle`: create two saves ("Morning Patrol", "Night Patrol"), list returns both, update/rename first keeps its `id`, delete second leaves only first.
  - `test_speaking_saves_crud_lifecycle`: create speaking save with `path_points` and `info_points`, update name and points by `save_id`, delete removes it.
  - `test_save_rejects_blank_name`: `save_loop_save("   ", pts)` and `save_speaking_save("", pts)` raise `ValueError`.
  - `test_update_and_delete_missing_id`: `update_*` raises `KeyError`, `delete_*` returns `False`.
  - `test_corrupt_or_missing_saves_file_returns_empty`: writing `{not json` to `loop_saves_file` causes `list_loop_saves()` to return `[]`.
- [ ] **Step 2: Run pytest to verify failure**
  - Run: `pytest tests/test_reeman_named_saves.py -v`
  - Expected: FAIL (`TypeError` or `AttributeError` for missing methods/params).
- [ ] **Step 3: Implement helpers and methods in `reeman_loop_service.py`**
  - Add module constants `DEFAULT_LOOP_SAVES_FILE` (`knowledge_base/data/loop_patrol_saves.json`) and `DEFAULT_SPEAKING_SAVES_FILE` (`knowledge_base/data/speaking_tour_saves.json`).
  - Extract small internal `_write_json_atomic(path: Path, payload: Dict[str, Any]) -> None` and `_read_saves_list(path: Path) -> List[Dict[str, Any]]` helpers so Loop and Speaking share atomic write and corrupt-file safety under `self._lock`.
  - Implement all 8 CRUD methods using `uuid.uuid4().hex` for new IDs and `datetime.now(timezone.utc).isoformat()` for `updated_at`.
  - Validate `name.strip()` is non-empty on create and when `name is not None` on update (raise `ValueError`).
  - Re-use `_normalize_point` and `_normalize_info_point` for points.
- [ ] **Step 4: Run pytest to verify pass**
  - Run: `pytest tests/test_reeman_named_saves.py tests/test_reeman_speaking_tour.py -v`
  - Expected: PASS (all new and existing tests green).
- [ ] **Step 5: Commit**
  - `git add module_1_back_end/backend/services/reeman_loop_service.py tests/test_reeman_named_saves.py`
  - `git commit -m "feat: add named save-point storage to ReemanLoopService"`

---

### Task 2: Backend REST endpoints in `robot.py`

**Files:**
- Modify: `module_1_back_end/backend/api/v1/robot.py`
- Modify: `tests/test_reeman_named_saves.py`

**Interfaces:**
- Consumes: Task 1 methods on `loop_module.reeman_loop_service`.
- Produces HTTP endpoints:
  - `GET /api/v1/robot/reeman/loop-path/saves` → `{"saves": [...]}`
  - `POST /api/v1/robot/reeman/loop-path/saves` body `{name, points, save_id?}` → `{"save": {...}}`
  - `PATCH /api/v1/robot/reeman/loop-path/saves/{save_id}` body `{name?, points?}` → `{"save": {...}}` (`404` if missing)
  - `DELETE /api/v1/robot/reeman/loop-path/saves/{save_id}` → `{"deleted": true, "id": save_id}` (`404` if missing)
  - `GET /api/v1/robot/reeman/speaking-tour/saves` → `{"saves": [...]}`
  - `POST /api/v1/robot/reeman/speaking-tour/saves` body `{name, path_points, info_points, save_id?}` → `{"save": {...}}`
  - `PATCH /api/v1/robot/reeman/speaking-tour/saves/{save_id}` body `{name?, path_points?, info_points?}` → `{"save": {...}}` (`404` if missing)
  - `DELETE /api/v1/robot/reeman/speaking-tour/saves/{save_id}` → `{"deleted": true, "id": save_id}` (`404` if missing)

- [ ] **Step 1: Add FastAPI endpoint tests to `tests/test_reeman_named_saves.py`**
  - Use `TestClient(app)` with `monkeypatch.setattr(loop_module, "reeman_loop_service", ReemanLoopService(...tmp_path...))`.
  - Test full `POST` → `GET` → `PATCH` (rename) → `DELETE` round-trip for both `/reeman/loop-path/saves` and `/reeman/speaking-tour/saves`.
  - Test `POST` with blank name returns `400` or `422`.
  - Test `PATCH` and `DELETE` with unknown `save_id` return `404`.
- [ ] **Step 2: Run pytest to verify failure**
  - Run: `pytest tests/test_reeman_named_saves.py -v`
  - Expected: FAIL (`404` on `/saves` routes).
- [ ] **Step 3: Implement Pydantic payload models and 8 route handlers in `robot.py`**
  - Place directly after the existing `/reeman/speaking-tour` and `/reeman/loop-path` handlers (around line 418).
  - Map `ValueError` → `HTTPException(status_code=400, detail=str(exc))` and `KeyError` → `HTTPException(status_code=404, detail="Save point not found.")`.
- [ ] **Step 4: Run pytest to verify pass**
  - Run: `pytest tests/test_reeman_named_saves.py -v`
  - Expected: PASS.
- [ ] **Step 5: Commit**
  - `git add module_1_back_end/backend/api/v1/robot.py tests/test_reeman_named_saves.py`
  - `git commit -m "feat: expose named save-point REST endpoints for loop and speaking"`

---

### Task 3: Android data models, JSON parsers, and API client methods

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt`
- Create: `app/src/test/java/com/example/aiguidance_bot/telemetry/NamedSavePointsTest.kt`

**Interfaces:**
- Produces in `com.example.aiguidance_bot.telemetry`:
  - `data class LoopSavePoint(val id: String, val name: String, val points: List<ReemanSavedPosition>, val updatedAt: String = "")`
  - `data class SpeakingTourSavePoint(val id: String, val name: String, val pathPoints: List<ReemanSavedPosition>, val infoPoints: List<SpeakingInfoPoint>, val updatedAt: String = "")`
  - Companion parsers: `parseLoopSavePoints(array: JSONArray?): List<LoopSavePoint>`, `parseSpeakingTourSavePoints(array: JSONArray?): List<SpeakingTourSavePoint>`
  - Suspend methods on `DamanRobotController`:
    - `fetchLoopSavePoints(): Result<List<LoopSavePoint>>`
    - `saveLoopSavePoint(name: String, points: List<ReemanSavedPosition>, saveId: String? = null): Result<LoopSavePoint>`
    - `renameLoopSavePoint(saveId: String, newName: String): Result<JSONObject>`
    - `deleteLoopSavePoint(saveId: String): Result<JSONObject>`
    - `fetchSpeakingSavePoints(): Result<List<SpeakingTourSavePoint>>`
    - `saveSpeakingSavePoint(name: String, pathPoints: List<ReemanSavedPosition>, infoPoints: List<SpeakingInfoPoint>, saveId: String? = null): Result<SpeakingTourSavePoint>`
    - `renameSpeakingSavePoint(saveId: String, newName: String): Result<JSONObject>`
    - `deleteSpeakingSavePoint(saveId: String): Result<JSONObject>`

- [ ] **Step 1: Write failing unit tests in `NamedSavePointsTest.kt`**
  - `parseLoopSavePoints_parsesEntriesAndSkipsInvalid`: verifies `id`, `name`, `updated_at`, and nested `points` parsing; skips entries missing `id` or `name`.
  - `parseSpeakingTourSavePoints_parsesPathAndInfoPoints`: verifies `id`, `name`, `path_points`, `info_points`, and `updated_at`.
  - `parseSavePoints_handlesNullOrEmpty`: returns `emptyList()`.
- [ ] **Step 2: Run Gradle unit test to verify failure**
  - Run: `.\gradlew.bat testUserDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.NamedSavePointsTest"`
  - Expected: FAIL (unresolved symbols).
- [ ] **Step 3: Implement models, parsers, `patchBackendJson`, and 8 API methods in `DamanRobotController.kt`**
  - Add `patchBackendJson(path: String, jsonBody: JSONObject)` mirroring `postBackendJson` (HTTP `PATCH` with `requestBackendJson`).
  - Implement all 8 suspend methods using the endpoints from Task 2.
- [ ] **Step 4: Run Gradle unit tests to verify pass**
  - Run: `.\gradlew.bat testUserDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.NamedSavePointsTest"`
  - Expected: PASS.
- [ ] **Step 5: Commit**
  - `git add app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt app/src/test/java/com/example/aiguidance_bot/telemetry/NamedSavePointsTest.kt`
  - `git commit -m "feat: add named save-point models and client methods"`

---

### Task 4: SLAM Map UI — **Saves** buttons, dialogs, active-save tracking, and screen-only **Clear**

**Files:**
- Modify: `app/src/main/res/layout/activity_slam_map.xml`
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt`

**Interfaces:**
- Consumes: Task 3 models & methods on `DamanRobotController`.
- Layout IDs added: `btnLoopSaves` (`Saves` right after `btnLoopSave`) and `btnSpeakingSaves` (`Saves` right after `btnSpeakingSave`).

- [ ] **Step 1: Add `btnLoopSaves` and `btnSpeakingSaves` to `activity_slam_map.xml`**
  - Insert `Saves` button (`#0EA5E9` or `#0284C7` tint, `34dp` height, `11sp` bold) between `Save` and `Points` in both `layoutLoopControls` and `layoutSpeakingControls`.
  - Slightly tighten `paddingHorizontal` (`6dp`) and `layout_marginStart` (`3dp`) across the 5 buttons so they fit cleanly on ~360dp portrait width.
- [ ] **Step 2: Bind new views and add active save state in `SlamMapActivity.kt`**
  - Add `btnLoopSaves`, `btnSpeakingSaves`, `activeLoopSaveId: String? = null`, `activeLoopSaveName: String? = null`, `activeSpeakingSaveId: String? = null`, `activeSpeakingSaveName: String? = null`.
- [ ] **Step 3: Implement Save, Saves (Load / Rename / Delete), and screen-only Clear**
  - **Loop Save** (`btnLoopSave`): if `loopWaypoints` is empty, toast. If `activeLoopSaveId != null`, show dialog offering **Update "<name>"** vs **Save as New**; otherwise prompt for a name (reject blank). On save, call `saveLoopSavePoint(...)`, store `activeLoopSaveId`/`activeLoopSaveName`, and sync `saveLoopPath(snapshot)` so startup auto-load stays current.
  - **Loop Saves** (`btnLoopSaves`): call `fetchLoopSavePoints()`, show list (`"<name> — <N> pts"`). Tap item → actions **Load**, **Rename**, **Delete**. **Load** stops any active loop, increments `loopEpoch`, replaces `loopWaypoints`, updates map overlay + active save ID/name, and calls `saveLoopPath(...)`. **Rename** prompts for non-empty name and calls `renameLoopSavePoint`. **Delete** confirms and calls `deleteLoopSavePoint` (clears `activeLoopSaveId`/`activeLoopSaveName` only if deleting the active one).
  - **Loop Clear** (`btnLoopClear`): update dialog message to state it only clears the screen and keeps saved points intact. Stop active loop, increment `loopEpoch`, clear `pendingMoveTarget`, clear `loopWaypoints`, clear overlay, reset `activeLoopSaveId`/`activeLoopSaveName` to `null`. **Do not** call `clearLoopPath()` or delete any save.
  - **Speaking Save / Saves / Clear**: mirror the exact same behavior using `speakingPathPoints`, `speakingInfoPoints`, `speakingEpoch`, `saveSpeakingSavePoint`, `fetchSpeakingSavePoints`, `renameSpeakingSavePoint`, `deleteSpeakingSavePoint`, and `saveSpeakingTour` — and remove `clearSpeakingTour()` from `btnSpeakingClear`.
- [ ] **Step 4: Build & run unit tests**
  - Run: `.\gradlew.bat testUserDebugUnitTest assembleAdminDebug`
  - Expected: BUILD SUCCESSFUL, all unit tests pass.
- [ ] **Step 5: Commit**
  - `git add app/src/main/res/layout/activity_slam_map.xml app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt`
  - `git commit -m "feat: add Saves picker and screen-only Clear for loop and speaking tabs"`

---

## Self-Review Check

- **Spec coverage:** Multiple named saves on server (Tasks 1–2), REST CRUD endpoints (Task 2), Android models/client (Task 3), `[▶] [Save] [Saves] [Points] [Clear]` UI + update vs save-as-new + load/rename/delete + screen-only clear + startup auto-load preservation (Task 4).
- **Type consistency:** `LoopSavePoint`, `SpeakingTourSavePoint`, `saveLoopSavePoint`, `fetchLoopSavePoints`, `renameLoopSavePoint`, `deleteLoopSavePoint`, and speaking equivalents match between Tasks 3 and 4.
- **Review Focus:** All 5 edge cases (blank name, missing ID 404, corrupt JSON file, screen-only Clear preserving server saves, stopping active run on Load) are explicitly tested or handled in the owning tasks.
