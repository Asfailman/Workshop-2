# SLAM Screen Upgrade Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the Admin SLAM screen (`SlamMapActivity`) with non-blocking fast buttons, system status-bar `WindowInsets` fix, named SLAM map management (robot + PC backend backup), visual drag-to-rotate Relocate, and friendlier tablet UI.

**Architecture:** Keep the existing `SlamMapActivity` + `SlamMapView` + `DamanRobotController` + FastAPI backend architecture (Approach A). Split OkHttp networking into a fast command client and a polling client with a cached preferred route (`DIRECT` vs `BACKEND`), add backend named-map endpoints (already drafted in the working tree, to be tested and hardened), extend `ReemanMapModels` and `DamanRobotController` with named-map APIs, add heading-arrow drag/nudge relocate state to `SlamMapView`, and refine `activity_slam_map.xml` + `SlamMapActivity` with `WindowInsetsCompat` padding, Maps library dialog, Save Map name dialog, and Relocate bar.

**Tech Stack:** Kotlin (Android, `minSdk 23`, `AppCompat`, `ViewCompat`/`WindowInsetsCompat`, OkHttp, Coroutines, JUnit 4), Python 3 (FastAPI, `requests`, `unittest`, `TestClient`).

**Spec:** `docs/superpowers/specs/2026-12-23-slam-ux-speed-maps-relocate-design.md`

## Global Constraints
- `minSdkVersion 23` (Android 6.0): use `ViewCompat.setOnApplyWindowInsetsListener` and `WindowInsetsCompat` — no API-30-only calls.
- Do not modify `app/build.gradle.kts`, `MainActivity.kt`, `InteractiveMapActivity.kt`, `RobotCameraActivity.kt`, or add new ML/vision dependencies.
- Keep existing loop patrol and speaking tour behavior intact.
- Preserve existing Reeman saved map IDs when renaming or backing up.
- Named map endpoints on backend: `GET /api/v1/robot/maps`, `POST /api/v1/robot/maps/save`, `POST /api/v1/robot/maps/apply`, `POST /api/v1/robot/maps/rename`, `DELETE /api/v1/robot/maps/{map_id}?delete_backup=false`.
- PC backups live under `module_1_back_end/data/saved_maps/<safe_slug>/` (`metadata.json` + `map.png`).
- Use `.\venv\Scripts\python.exe -m unittest ...` for backend tests and `.\gradlew.bat testAdminDebugUnitTest --offline` (with `JAVA_HOME=C:\Users\asfai\.jdks\jbr-21.0.11`) for Android tests.

## Review Focus
1. **Empty or whitespace-only map name / alias** (e.g., `"   "`): backend returns `400` and Android refuses submission with a clear message instead of creating a nameless backup.
2. **Reeman `rename_map` fails while `save_map` succeeds**: backend still persists the alias in PC backup metadata and returns `status: "ok"` with `rename_result.status == "error"` so the user never loses the map or name.
3. **Unreachable direct robot URL (`DIRECT` times out)**: `DamanRobotController` caches `BACKEND` as preferred route after failure so subsequent button taps go straight to backend without paying a repeat timeout, and re-probes `DIRECT` after the 15s cooldown.
4. **Relocate heading angle wrap-around & NaN**: `normalizeAngleRad` / `bearingRad` handles `-π`/`+π` wrap-around cleanly and returns `0f` / ignores non-finite touch deltas without crashing or sending `NaN` to `/cmd/reloc_pose`.
5. **Status bar / cutout insets applied repeatedly**: `ViewCompat.setOnApplyWindowInsetsListener` uses the original base padding (not accumulating `paddingTop += inset.top` on every insets dispatch).

---

### Task 1: Verify & Test Backend Named SLAM Map Endpoints

> **Note:** `module_1_back_end/backend/api/v1/robot.py` (`lines 252-308`) and `module_1_back_end/backend/services/robot_motion_service.py` already contain the draft implementation for `/api/v1/robot/maps*`. This task audits those methods against the spec, fixes any gaps, and locks behavior down with unit tests.

**Files:**
- Verify/Modify: `module_1_back_end/backend/services/robot_motion_service.py`
- Verify/Modify: `module_1_back_end/backend/api/v1/robot.py`
- Test: `tests/test_reeman_slam_map_endpoints.py`

**Interfaces:**
- Produces:
  - `GET /api/v1/robot/maps` → `{"active_map": str, "maps": [{"id", "name", "alias", "is_active", "width", "height", "resolution", "has_backup", "saved_at", "source"}]}`
  - `POST /api/v1/robot/maps/save` body `{"name": str}` → `{"status": "ok", "id", "alias", "save_result", "rename_result", "backup"}`
  - `POST /api/v1/robot/maps/apply` body `{"name": str}` → `{"apply_map": dict}`
  - `POST /api/v1/robot/maps/rename` body `{"name": str, "alias": str}` → `dict`
  - `DELETE /api/v1/robot/maps/{map_id}?delete_backup=bool` → `dict`

- [ ] **Step 1: Add unit tests to `tests/test_reeman_slam_map_endpoints.py`**

Add tests in `TestReemanSlamMapEndpoints`:
- `test_named_maps_save_list_rename_apply_and_delete_endpoints`: mock `robot_motion_service.list_reeman_maps`, `save_named_reeman_map`, `apply_reeman_map`, `rename_reeman_map`, `delete_reeman_map`; verify HTTP 200 and exact arguments including `delete_backup=True`.
- `test_named_maps_reject_blank_names`: `POST /api/v1/robot/maps/save` with `{"name": "   "}` and `POST /api/v1/robot/maps/rename` with `{"name": "id1", "alias": "   "}` return `400`.
- `test_service_save_named_map_writes_backup_and_merges_with_robot`: use `tempfile.TemporaryDirectory()` as `backup_dir`; verify `map.png` and `metadata.json` are written, `list_reeman_maps(..., backup_dir=...)` returns `source == "both"` with `is_active == True` and `has_backup == True`, and a backup-only entry returns `source == "backup"`.
- `test_service_save_named_map_preserves_backup_alias_when_rename_fails`: fake `http_post` returns `ok=False` for `/cmd/rename_map`; verify `save_named_reeman_map` still returns `status == "ok"`, `rename_result["status"] == "error"`, and `metadata.json` stores `alias == "AI Lab 4"`.
- `test_service_delete_map_respects_delete_backup_flag`: verify `delete_backup=False` keeps the local backup directory and `delete_backup=True` removes it.

- [ ] **Step 2: Run the backend test suite**

Run: `.\venv\Scripts\python.exe -m unittest tests/test_reeman_slam_map_endpoints.py`
Expected: PASS (or FAIL revealing any gap in the draft implementation to fix in Step 3).

- [ ] **Step 3: Fix any failing edge case in `robot_motion_service.py` / `robot.py`**

Specifically check:
- Whitespace-only `name`/`alias` raises `ValueError` → mapped to HTTP `400`.
- `rename_reeman_map` updates existing local backup `metadata.json` alias even if firmware `/cmd/rename_map` fails.
- `_write_local_map_backup` handles `data:image/png;base64,...` prefix cleanly and writes valid PNG bytes.

- [ ] **Step 4: Re-run all backend Reeman tests**

Run: `.\venv\Scripts\python.exe -m unittest tests/test_reeman_admin_endpoints.py tests/test_reeman_auto_charge_loop.py tests/test_reeman_lidar_summon.py tests/test_reeman_slam_map_endpoints.py tests/test_reeman_speaking_tour.py`
Expected: All tests OK.

- [ ] **Step 5: Commit**

```bash
git add module_1_back_end/backend/api/v1/robot.py module_1_back_end/backend/services/robot_motion_service.py tests/test_reeman_slam_map_endpoints.py
git commit -m "feat(backend): add named SLAM map API tests and harden backup edge cases"
```

---

### Task 2: Add `ReemanSavedMap` Model, Dual Clients & Preferred Route Cache

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/telemetry/ReemanMapModels.kt`
- Modify: `app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt`
- Test: `app/src/test/java/com/example/aiguidance_bot/telemetry/ReemanMapProjectionTest.kt`
- Test: `app/src/test/java/com/example/aiguidance_bot/telemetry/DamanRobotControllerMapTest.kt`

**Interfaces:**
- Produces in `ReemanMapModels.kt`:
  - `data class ReemanSavedMap(val id: String, val name: String, val alias: String, val isActive: Boolean, val width: Int, val height: Int, val resolutionMPerPx: Float, val hasBackup: Boolean, val savedAt: String, val source: String)` with `fun displayName(): String` (returns `alias` if non-blank, else `id` truncated cleanly if long)
  - `ReemanMapProjection.parseSavedMaps(json: JSONObject): List<ReemanSavedMap>`
- Produces in `DamanRobotController.kt`:
  - `enum class PreferredRoute { DIRECT, BACKEND }`
  - `internal class RoutePreferenceCache(cooldownMs: Long = 15_000L, clockMs: () -> Long = System::currentTimeMillis)` with `preferBackend(): Boolean`, `recordDirectResult(success: Boolean)`, `currentLabel(): String` (`"Direct"` / `"Backend"`)
  - Split `OkHttpClient`: `commandClient` (`connectTimeout=2s, readTimeout=4s, writeTimeout=4s, maxRequestsPerHost=12`) and `pollingClient` (`connectTimeout=2s, readTimeout=3s, maxRequestsPerHost=6`)
  - Methods:
    - `suspend fun fetchReemanMaps(): Result<List<ReemanSavedMap>>`
    - `suspend fun saveNamedReemanMap(alias: String): Result<JSONObject>`
    - `suspend fun applyReemanMap(mapId: String): Result<JSONObject>`
    - `suspend fun renameReemanMap(mapId: String, alias: String): Result<JSONObject>`
    - `suspend fun deleteReemanMap(mapId: String, deleteBackup: Boolean = false): Result<JSONObject>`
    - `fun activeRouteLabel(): String`
  - Existing `fetchReeman*` polling methods use `pollingClient`; action methods (`setReemanMode`, `saveReemanMap`, `relocateReemanPose`, `navigateToReemanPosition`, `cancelReemanNavigation`, `stop`, named map calls) use `commandClient`.

- [ ] **Step 1: Write failing unit tests in `ReemanMapProjectionTest.kt` and `DamanRobotControllerMapTest.kt`**

- In `ReemanMapProjectionTest.kt`:
  - `parseSavedMaps_parsesActiveBackupAndFallbackName`: feed JSON with two entries (one with `alias="AI Lab 4", is_active=true, has_backup=true, source="both"`, one with blank `alias` and `source="robot"`) plus one invalid entry without `id`/`name`; assert list size is 2, `displayName()` returns `"AI Lab 4"` for the first and falls back to `id` for the second.
- In `DamanRobotControllerMapTest.kt`:
  - `routePreferenceCache_skipsDirectAfterFailureAndRecoversAfterCooldown`: verify `preferBackend()` is `false` initially, flips `true` immediately after `recordDirectResult(false)`, stays `true` before 15s, and flips back to `false` once clock advances ≥ 15s.
  - `saveNamedReemanMap_and_renameReemanMap_rejectBlankInput`: verify blank/`"   "` alias or mapId returns `Result.failure(IllegalArgumentException)`.

- [ ] **Step 2: Run Android unit tests to verify they fail**

Run: `$env:JAVA_HOME = "C:\Users\asfai\.jdks\jbr-21.0.11"; $env:PATH = "$env:JAVA_HOME\bin;$env:PATH"; .\gradlew.bat testAdminDebugUnitTest --offline`
Expected: FAIL (missing `ReemanSavedMap`, `parseSavedMaps`, `RoutePreferenceCache`, named-map methods).

- [ ] **Step 3: Implement `ReemanSavedMap` and `parseSavedMaps` in `ReemanMapModels.kt`**

Keep existing `ReemanMapMetadata`, `SpeakingEvent`, and projection helpers unchanged.

- [ ] **Step 4: Implement dual `OkHttpClient`, `RoutePreferenceCache`, and named-map APIs in `DamanRobotController.kt`**

- Route `postDirectOrBackend` and `getJsonFromUrl` / `postJsonToUrl` / `deleteBackendJson` through explicit `client: OkHttpClient` parameter (`commandClient` for actions, `pollingClient` for polls).
- When `routeCache.preferBackend()` is true, go directly to the backend endpoint instead of paying a direct-robot timeout first; still record direct result when direct is attempted.
- Add `saveNamedReemanMap`, `fetchReemanMaps`, `applyReemanMap`, `renameReemanMap`, `deleteReemanMap` using `commandClient` against backend `/api/v1/robot/maps*` (URL-encoding `mapId` with `URLEncoder.encode(id, "UTF-8")` for `DELETE`).

- [ ] **Step 5: Run Android unit tests to verify they pass**

Run: `$env:JAVA_HOME = "C:\Users\asfai\.jdks\jbr-21.0.11"; $env:PATH = "$env:JAVA_HOME\bin;$env:PATH"; .\gradlew.bat testAdminDebugUnitTest --offline`
Expected: `BUILD SUCCESSFUL`.

- [ ] **Step 6: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/telemetry/ReemanMapModels.kt app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt app/src/test/java/com/example/aiguidance_bot/telemetry/ReemanMapProjectionTest.kt app/src/test/java/com/example/aiguidance_bot/telemetry/DamanRobotControllerMapTest.kt
git commit -m "feat(android): split OkHttp clients, cache route preference, and add named map APIs"
```

---

### Task 3: Visual Heading-Arrow Relocate in `SlamMapView`

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapView.kt`
- Test: `app/src/test/java/com/example/aiguidance_bot/ui/SlamMapHitTest.kt`

**Interfaces:**
- Produces in `SlamMapGestureMath`:
  - `fun normalizeAngleRad(angleRad: Double): Double` (wraps to `(-π, π]`; returns `0.0` if non-finite)
  - `fun bearingRad(fromX: Float, fromY: Float, toX: Float, toY: Float): Double` (returns ROS world heading in radians from `(fromX, fromY)` to `(toX, toY)`; returns `0.0` if non-finite or distance < `1e-4`)
- Produces in `SlamMapView`:
  - `var isRelocateDragEnabled: Boolean = false`
  - `var onRelocateHeadingChanged: ((thetaRad: Double) -> Unit)? = null`
  - `fun setRelocatePreview(worldX: Float?, worldY: Float?, thetaRad: Double = 0.0)`
  - `fun getRelocatePreview(): Triple<Float, Float, Double>?`
  - When `isRelocateDragEnabled` is `true` and a relocate preview exists: touching & dragging anywhere on the map rotates the cyan heading arrow toward the finger position (using `imagePixelToWorld` + `SlamMapGestureMath.bearingRad`) without panning the map; otherwise pan/pinch/tap behaves normally.
  - Draws a prominent cyan ring (`#22D3EE`), translucent fill, and directional arrow along `thetaRad` when relocate preview is non-null.

- [ ] **Step 1: Write failing unit tests in `SlamMapHitTest.kt`**

- `normalizeAngleRad_wrapsAndHandlesNonFinite`: test `0.0`, `Math.PI * 2`, `-Math.PI * 1.5` (`+π/2`), `Double.NaN` (`0.0`).
- `bearingRad_computesWorldHeadingAndGuardsZeroDistance`: test `(0,0) -> (1,0)` (`0.0`), `(0,0) -> (0,1)` (`+π/2`), `(0,0) -> (-1,0)` (`±π`), `(1,1) -> (1,1)` (`0.0`), `Float.NaN` (`0.0`).

- [ ] **Step 2: Run Android unit tests to verify they fail**

Run: `$env:JAVA_HOME = "C:\Users\asfai\.jdks\jbr-21.0.11"; $env:PATH = "$env:JAVA_HOME\bin;$env:PATH"; .\gradlew.bat testAdminDebugUnitTest --offline`
Expected: FAIL (missing `normalizeAngleRad`, `bearingRad`).

- [ ] **Step 3: Implement math helpers and relocate preview drawing/drag in `SlamMapView.kt`**

- Add `normalizeAngleRad` and `bearingRad` to `SlamMapGestureMath`.
- Add `relocatePreviewWorld: Triple<Float, Float, Double>?`, `isRelocateDragEnabled`, `onRelocateHeadingChanged`, `setRelocatePreview`, `getRelocatePreview`.
- Draw the cyan ring + arrow in `onDraw`.
- In `onTouchEvent`, when `isRelocateDragEnabled && relocatePreviewWorld != null`, intercept single-finger `ACTION_MOVE` beyond `tapSlopPx` to rotate the heading arrow live (skipping map pan while rotating); keep pinch-to-zoom working.

- [ ] **Step 4: Run Android unit tests to verify they pass**

Run: `$env:JAVA_HOME = "C:\Users\asfai\.jdks\jbr-21.0.11"; $env:PATH = "$env:JAVA_HOME\bin;$env:PATH"; .\gradlew.bat testAdminDebugUnitTest --offline`
Expected: `BUILD SUCCESSFUL`.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/ui/SlamMapView.kt app/src/test/java/com/example/aiguidance_bot/ui/SlamMapHitTest.kt
git commit -m "feat(android): add visual relocate ring and drag-to-rotate heading arrow"
```

---

### Task 4: Status Bar Insets Fix, Friendly Tablet UI, Named Maps Dialogs & Easy Relocate Wiring

**Files:**
- Modify: `app/src/main/res/layout/activity_slam_map.xml`
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt`

**Interfaces:**
- Consumes: Task 2 (`ReemanSavedMap`, `fetchReemanMaps`, `saveNamedReemanMap`, `applyReemanMap`, `renameReemanMap`, `deleteReemanMap`, `activeRouteLabel`) and Task 3 (`SlamMapView.isRelocateDragEnabled`, `setRelocatePreview`, `getRelocatePreview`, `onRelocateHeadingChanged`, `SlamMapGestureMath.normalizeAngleRad`).

- [ ] **Step 1: Update `activity_slam_map.xml` for friendlier tablet layout**

- Top bar row 1: Back (`40dp × 40dp`), mode title (`Navi Mode` / `Build Map`) + battery & route badge (`tvSlamBattery`), prominent red `E-STOP` (`40dp` height).
- Top bar row 2: 4 equal-width rounded buttons (`40dp` height): `btnSlamModeToggle` (`Build / Navi`), `btnSlamSaveMap` (`Save Map`), `btnSlamMaps` (`Maps`), `btnSlamList` (`Points`).
- Add floating bottom-center **Relocate Bar** (`layoutRelocateBar`, `visibility="gone"`): displays heading readout (`tvRelocateHeading`), quick-turn buttons (`btnRelocMinus15`, `btnRelocPlus15`, `btnRelocPlus90`, `btnRelocFlip180`), `btnRelocSavedPoint` (`Saved Pt`), `btnRelocCancel` (`Cancel`), and `btnRelocConfirm` (`Confirm`).
- Ensure zoom (`+`/`-`/`E`) and D-pad buttons are ≥ `42dp × 42dp` for comfortable tablet tapping.

- [ ] **Step 2: Apply non-accumulating `WindowInsetsCompat` padding in `SlamMapActivity.kt`**

Capture original `topBarBasePaddingTop`, `containerBaseLeft`, `containerBaseRight`, `containerBaseBottom` once in `onCreate`, then in `ViewCompat.setOnApplyWindowInsetsListener(slamMapRoot)`:
- Set `slamTopBar` top padding to `topBarBasePaddingTop + systemBarsOrCutout.top`.
- Set `slamMapContainer` left/right/bottom padding to base values + `systemBars`.

- [ ] **Step 3: Wire Named Maps dialogs & Save Map flow in `SlamMapActivity.kt`**

- `btnSaveMap`: open dialog with `EditText` (hint `"e.g. AI Lab 4"`), reject blank names with a toast. Check live robot mode if `isBuildMode` is false and offer `"Save Anyway"` / `"Switch to Build"` instead of silently blocking. On confirm, call `robotController.saveNamedReemanMap(alias)` with button temporarily disabled and immediate `tvStatus` feedback.
- `btnMaps` (`R.id.btnSlamMaps`): call `robotController.fetchReemanMaps()` and show a clean list dialog with display name, dimensions, `ACTIVE` badge, and `PC Backup` indicator. Tapping a map opens an actions dialog: **Apply**, **Rename**, **Delete** (with confirmation checkbox/choice to also delete PC backup).

- [ ] **Step 4: Wire visual Relocate flow & non-overlapping polling in `SlamMapActivity.kt`**

- Switching `rgTapMode` to `RELOCATE` enables `slamMapView.isRelocateDragEnabled = true`; switching away disables it and hides `layoutRelocateBar` + clears preview.
- Tapping the map in `RELOCATE` mode places the preview at `(wx, wy)` defaulting `thetaRad` to the robot's latest known pose heading (`latestRobotThetaRad`) and shows `layoutRelocateBar`.
- Quick-turn buttons adjust `thetaRad` by `-15°`, `+15°`, `+90°`, `180°` via `SlamMapGestureMath.normalizeAngleRad`.
- `Saved Pt` lets the admin pick a saved position (e.g., `charging_pile`) to immediately relocate to its `(x, y, theta_deg)`.
- `Confirm` sends `robotController.relocateReemanPose(x, y, thetaRad)` and clears the preview on success.
- Add `isMapPollInFlight` / `isTelemetryPollInFlight` guards and throttle `fetchReemanPositions()` / `fetchReemanWalls()` to every 3rd telemetry cycle; display `robotController.activeRouteLabel()` next to battery.
- Add brief disable/re-enable + status text helper `runActionButton(button, busyText)` for `btnModeToggle`, `btnSaveMap`, `btnRelocConfirm`, and `btnEStop` (note: never disable `btnEStop` permanently).

- [ ] **Step 5: Verify compilation and full Android & backend test suites**

Run:
- `$env:JAVA_HOME = "C:\Users\asfai\.jdks\jbr-21.0.11"; $env:PATH = "$env:JAVA_HOME\bin;$env:PATH"; .\gradlew.bat testAdminDebugUnitTest --offline`
- `.\venv\Scripts\python.exe -m unittest tests/test_reeman_admin_endpoints.py tests/test_reeman_auto_charge_loop.py tests/test_reeman_lidar_summon.py tests/test_reeman_slam_map_endpoints.py tests/test_reeman_speaking_tour.py`
Expected: Both PASS cleanly.

- [ ] **Step 6: Commit**

```bash
git add app/src/main/res/layout/activity_slam_map.xml app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt
git commit -m "feat(android): fix SLAM insets, improve tablet UI, add named maps and visual relocate"
```

---

## Self-Review Check
- **Spec coverage:**
  - Dual OkHttp clients + route cache + non-overlapping polling + button feedback → Tasks 2 & 4.
  - Status bar `WindowInsetsCompat` fix (non-accumulating, `minSdk 23`) → Task 4.
  - Named SLAM maps (robot + PC backup, Save/List/Apply/Rename/Delete) → Tasks 1, 2, 4.
  - Visual Relocate (tap + drag arrow + quick-turn buttons + saved point shortcut + Confirm) → Tasks 3 & 4.
  - Friendlier tablet UI (40–44dp touch targets, cleaner 2-row top bar) → Task 4.
- **Type & signature consistency:** `ReemanSavedMap`, `parseSavedMaps`, `RoutePreferenceCache`, `activeRouteLabel`, `normalizeAngleRad`, `bearingRad`, `isRelocateDragEnabled`, `setRelocatePreview`, `getRelocatePreview`, and `btnSlamMaps` match identically across Tasks 1–4.
- **Review Focus coverage:** Every one of the 5 items has an explicit test or guard in its owning task.
