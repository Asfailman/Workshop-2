# Admin Robot Speed Control Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a single `Speed` button in the Admin app (`SlamMapActivity`) that opens a popup with separate sliders for Manual Drive (D-pad, auto-scaled turn speed) and Path Following (Nav / Loop / Speaking), wired end-to-end across Android and the FastAPI backend.

**Architecture:** Persist manual linear speed (`0.1–0.8 m/s`, default `0.3`) and path-following speed (`0.1–0.8 m/s`, default `0.4`) in `PreferencesHelper` and mirror them via `GET/POST /api/v1/robot/speed`. Manual D-pad commands pass exact `linear_speed_mps` / auto-scaled `vth` through both direct Reeman `POST /cmd/speed` and backend `POST /api/v1/robot/teleop`. Path-following speed first probes the live Reeman robot at `http://192.168.0.238` for a native global nav-speed endpoint; otherwise it manages a single reserved `admin_global_speed` polygon via `GET/POST /reeman/special_polygon` and `/cmd/special_polygon`, preserving user-drawn polygons like `"laju"`.

**Tech Stack:** Kotlin (Android, minSdk 23, OkHttp, Coroutines, JUnit), Python 3 (FastAPI, Pydantic, Requests, `unittest`).

**Spec:** [2026-12-30-admin-robot-speed-control-design.md](file:///c:/UTeM/Workshop-2/docs/superpowers/specs/2026-12-30-admin-robot-speed-control-design.md)

## Global Constraints

- `minSdkVersion 23` (Android 6.0): use standard `SeekBar`, `AlertDialog`, and `LinearLayout` (no API 26+/30+ only calls).
- Speed range for both sliders: `0.1` to `0.8 m/s` (step `0.05 m/s`).
- Defaults: manual linear speed `0.3 m/s`, path-following speed `0.4 m/s`.
- Manual turn speed (`vth`) auto-scales: `clamp(vx * (0.5 / 0.3), 0.2, 1.0)` rad/s.
- Preserve backward compatibility for legacy DAMAN integer `speed` (`1..600`).
- Stop commands must always send `vx = 0.0, vth = 0.0` (never scaled).
- Never delete or overwrite existing user-defined speed zones (e.g., `"laju"`).
- Do not modify unrelated activities (`MainActivity`, `InteractiveMapActivity`, `RobotCameraActivity`).

## Review Focus

- **Out-of-range / NaN / zero speeds** from API or prefs: clamp both `manual_speed_mps` and `path_speed_mps` to `[0.1, 0.8]`, and fall back to defaults if non-finite.
- **Stop command with non-zero manual speed:** `command == "stop"` must always produce `(vx=0.0, vth=0.0)` regardless of slider setting.
- **Existing `special_polygon` preservation:** Updating `admin_global_speed` must replace only the entry with `name == "admin_global_speed"` and keep `"laju"` (and any other polygons) intact, even if `polygons` returned by the robot is `null` or empty.
- **Robot unreachable during `Apply`:** Save the chosen speeds locally on the tablet, report the unreachable error clearly in `tvSlamStatus`, and do not crash or silently drop feedback.
- **Narrow portrait screen top bar:** Adding `btnSlamSpeed` next to `btnSlamList` in `slamTopBar` row 2 must keep all 5 buttons legible and tappable (`minHeight`/`height = 40dp`, concise labels).

---

### Task 1: Probe Live Reeman Firmware for Native Global Nav-Speed Endpoint

**Files:**
- Modify: `docs/REEMAN_ROBOT_API_REFERENCE.md` (append probe result only if a native endpoint is confirmed)

**Interfaces:**
- Consumes: Live robot at `http://192.168.0.238` (user is plugged in)
- Produces: Confirmed path-speed mechanism for Task 2 and Task 4 (`native endpoint` OR `special_polygon` fallback)

- [ ] **Step 1: Run read-only HTTP probe against the robot**

Run (outside sandbox, only this probe command):
```powershell
foreach ($path in @('/reeman/special_polygon','/reeman/speed','/reeman/max_vel','/reeman/nav_speed','/reeman/config')) {
  Write-Host "=== GET $path ==="
  try { (Invoke-WebRequest -Uri "http://192.168.0.238$path" -TimeoutSec 3 -UseBasicParsing).Content } catch { $_.Exception.Message }
}
```
Expected: HTTP 200 JSON for `/reeman/special_polygon` (and `/reeman/config`). Record if any speed endpoint returns valid JSON.

- [ ] **Step 2: Record finding in `docs/REEMAN_ROBOT_API_REFERENCE.md` if a new endpoint responds**

If no native global nav-speed endpoint responds, proceed with the spec's `admin_global_speed` polygon fallback in Tasks 2–4 without changing the API reference.

---

### Task 2: Backend Speed Helpers, Clamping & Endpoints

**Files:**
- Modify: `module_1_back_end/backend/services/robot_motion_service.py`
- Modify: `module_1_back_end/backend/api/v1/robot.py`
- Test: `tests/test_reeman_speed_control.py`

**Interfaces:**
- Consumes: Task 1 probe result (defaulting to `special_polygon` fallback)
- Produces:
  - `SPEED_MPS_MIN = 0.1`, `SPEED_MPS_MAX = 0.8`, `DEFAULT_MANUAL_SPEED_MPS = 0.3`, `DEFAULT_PATH_SPEED_MPS = 0.4`
  - `clamp_speed_mps(value: float, default: float) -> float`
  - `compute_reeman_teleop_velocity(command: str, linear_speed_mps: Optional[float] = None) -> Tuple[float, float]`
  - `robot_motion_service.get_reeman_special_polygons(base_url=None, http_get=None) -> List[Dict[str, Any]]`
  - `robot_motion_service.set_reeman_path_speed(speed_mps: float, base_url=None, http_get=None, http_post=None) -> Dict[str, Any]`
  - `GET /api/v1/robot/speed` → `{"manual_speed_mps": float, "path_speed_mps": float, "robot_speed": dict|None}`
  - `POST /api/v1/robot/speed` body `{"manual_speed_mps": Optional[float], "path_speed_mps": Optional[float]}` → updated speeds + `robot_apply` dict
  - `TeleopCommandRequest` accepts optional `linear_speed_mps: Optional[float] = Field(default=None, ge=0.1, le=0.8)`

- [ ] **Step 1: Write failing unit tests in `tests/test_reeman_speed_control.py`**

```python
import math
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "module_1_back_end"))

from backend.main import app
from backend.services.robot_motion_service import (
    DEFAULT_MANUAL_SPEED_MPS,
    DEFAULT_PATH_SPEED_MPS,
    RESERVED_SPEED_POLYGON_NAME,
    clamp_speed_mps,
    compute_reeman_teleop_velocity,
    robot_motion_service,
)


class TestReemanSpeedControl(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_clamp_speed_mps_bounds_and_nan(self):
        self.assertEqual(clamp_speed_mps(0.01, DEFAULT_MANUAL_SPEED_MPS), 0.1)
        self.assertEqual(clamp_speed_mps(2.5, DEFAULT_PATH_SPEED_MPS), 0.8)
        self.assertEqual(clamp_speed_mps(float("nan"), DEFAULT_MANUAL_SPEED_MPS), DEFAULT_MANUAL_SPEED_MPS)

    def test_compute_reeman_teleop_velocity_auto_scales_and_stops(self):
        self.assertEqual(compute_reeman_teleop_velocity("forward", 0.3), (0.3, 0.0))
        self.assertEqual(compute_reeman_teleop_velocity("backward", 0.6), (-0.6, 0.0))
        vx, vth = compute_reeman_teleop_velocity("left", 0.6)
        self.assertEqual(vx, 0.0)
        self.assertAlmostEqual(vth, 1.0, places=3)
        _, vth_low = compute_reeman_teleop_velocity("right", 0.1)
        self.assertAlmostEqual(vth_low, -0.2, places=3)
        self.assertEqual(compute_reeman_teleop_velocity("stop", 0.8), (0.0, 0.0))

    def test_set_reeman_path_speed_preserves_existing_polygons(self):
        existing = [{"name": "laju", "speed": 0.8, "polygon": [[0, 0], [1, 0], [1, 1], [0, 0]]}]
        get_resp = MagicMock(ok=True, status_code=200)
        get_resp.json.return_value = {"polygons": existing}
        post_resp = MagicMock(ok=True, status_code=200)

        with patch("backend.services.robot_motion_service.requests.get", return_value=get_resp), patch(
            "backend.services.robot_motion_service.requests.post", return_value=post_resp
        ) as mock_post:
            res = robot_motion_service.set_reeman_path_speed(0.55, base_url="http://mock")
            self.assertEqual(res["status"], "ok")
            sent = mock_post.call_args.kwargs["json"]["polygons"]
            names = [p["name"] for p in sent]
            self.assertIn("laju", names)
            self.assertIn(RESERVED_SPEED_POLYGON_NAME, names)
            global_poly = next(p for p in sent if p["name"] == RESERVED_SPEED_POLYGON_NAME)
            self.assertAlmostEqual(global_poly["speed"], 0.55, places=3)

    def test_set_reeman_path_speed_handles_null_polygons(self):
        get_resp = MagicMock(ok=True, status_code=200)
        get_resp.json.return_value = {"polygons": None}
        post_resp = MagicMock(ok=True, status_code=200)

        with patch("backend.services.robot_motion_service.requests.get", return_value=get_resp), patch(
            "backend.services.robot_motion_service.requests.post", return_value=post_resp
        ) as mock_post:
            res = robot_motion_service.set_reeman_path_speed(0.45, base_url="http://mock")
            self.assertEqual(res["status"], "ok")
            sent = mock_post.call_args.kwargs["json"]["polygons"]
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]["name"], RESERVED_SPEED_POLYGON_NAME)

    def test_speed_endpoints_and_teleop_linear_speed_mps(self):
        with patch("backend.api.v1.robot.ROBOT_PROTOCOL", "reeman"), patch.object(
            robot_motion_service,
            "send_reeman_speed",
            return_value={"status": "ok", "http_status": 200},
        ) as mock_speed, patch.object(
            robot_motion_service,
            "set_reeman_path_speed",
            return_value={"status": "ok", "speed_mps": 0.5},
        ) as mock_path:
            r_set = self.client.post(
                "/api/v1/robot/speed",
                json={"manual_speed_mps": 0.45, "path_speed_mps": 0.5},
            )
            self.assertEqual(r_set.status_code, 200)
            body = r_set.json()
            self.assertAlmostEqual(body["manual_speed_mps"], 0.45, places=2)
            self.assertAlmostEqual(body["path_speed_mps"], 0.5, places=2)
            mock_path.assert_called_once_with(0.5)

            r_get = self.client.get("/api/v1/robot/speed")
            self.assertEqual(r_get.status_code, 200)
            self.assertAlmostEqual(r_get.json()["manual_speed_mps"], 0.45, places=2)

            r_teleop = self.client.post(
                "/api/v1/robot/teleop",
                json={"command": "forward", "amount": 15, "speed": 200, "linear_speed_mps": 0.6},
            )
            self.assertEqual(r_teleop.status_code, 200)
            mock_speed.assert_called_once_with(0.6, 0.0)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m unittest tests/test_reeman_speed_control.py -v`
Expected: FAIL with `ImportError` (constants/functions not yet defined).

- [ ] **Step 3: Implement helpers in `robot_motion_service.py` and routes in `robot.py`**

In `module_1_back_end/backend/services/robot_motion_service.py`:
- Add constants: `SPEED_MPS_MIN = 0.1`, `SPEED_MPS_MAX = 0.8`, `DEFAULT_MANUAL_SPEED_MPS = 0.3`, `DEFAULT_PATH_SPEED_MPS = 0.4`, `ANGULAR_MIN_RAD = 0.2`, `ANGULAR_MAX_RAD = 1.0`, `RESERVED_SPEED_POLYGON_NAME = "admin_global_speed"`.
- Add `clamp_speed_mps(value: float, default: float = DEFAULT_MANUAL_SPEED_MPS) -> float` (handles `NaN`/inf by returning `default`).
- Add `compute_reeman_teleop_velocity(command: str, linear_speed_mps: Optional[float] = None) -> Tuple[float, float]` with auto-scaled angular speed `max(0.2, min(1.0, round(vx * (0.5 / 0.3), 3)))` and `(0.0, 0.0)` for `"stop"` or unknown commands.
- Add `get_reeman_special_polygons(...)` and `set_reeman_path_speed(speed_mps, ...)` merging a single reserved polygon covering `[-100.0, -100.0]` to `[100.0, 100.0]` while preserving all other polygons. (If Task 1 found a native global nav-speed endpoint, use it first and fall back to `special_polygon`.)
- Store in-memory current `manual_speed_mps` and `path_speed_mps` on `RobotMotionService` (initialized to defaults).

In `module_1_back_end/backend/api/v1/robot.py`:
- Add optional `linear_speed_mps: Optional[float] = Field(default=None, ge=0.1, le=0.8)` to `TeleopCommandRequest`.
- Update `send_teleop_command` for `ROBOT_PROTOCOL == "reeman"` to call `compute_reeman_teleop_velocity(req.command, req.linear_speed_mps or robot_motion_service.manual_speed_mps)`.
- Add `RobotSpeedRequest`, `GET /speed`, and `POST /speed`.

- [ ] **Step 4: Run backend speed tests and existing Reeman admin tests**

Run: `.\venv\Scripts\python.exe -m unittest tests/test_reeman_speed_control.py tests/test_reeman_admin_endpoints.py -v`
Expected: PASS (all tests green, including existing `test_teleop_reeman_protocol` asserting `(0.3, 0.0)` default).

- [ ] **Step 5: Commit**

```bash
git add module_1_back_end/backend/services/robot_motion_service.py module_1_back_end/backend/api/v1/robot.py tests/test_reeman_speed_control.py
git commit -m "feat(backend): add separate manual and path speed controls for Reeman"
```

---

### Task 3: Android Speed Helpers, Preferences & Controller Wiring

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/data/PreferencesHelper.kt`
- Modify: `app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt`
- Test: `app/src/test/java/com/example/aiguidance_bot/telemetry/ReemanSpeedControlTest.kt`

**Interfaces:**
- Consumes: Task 2 backend contract (`POST /api/v1/robot/teleop` with `linear_speed_mps`, `POST /api/v1/robot/speed`)
- Produces:
  - `PreferencesHelper.DEFAULT_MANUAL_SPEED_MPS = 0.3f`, `DEFAULT_PATH_SPEED_MPS = 0.4f`, `SPEED_MPS_MIN = 0.1f`, `SPEED_MPS_MAX = 0.8f`
  - `PreferencesHelper.getManualSpeedMps(context: Context): Float` / `setManualSpeedMps(context: Context, speedMps: Float)`
  - `PreferencesHelper.getPathSpeedMps(context: Context): Float` / `setPathSpeedMps(context: Context, speedMps: Float)`
  - `DamanCommand` gains optional `val linearSpeedMps: Float? = null`
  - `object ReemanSpeedMath` with `clampSpeedMps(value: Float, default: Float): Float`, `autoScaleAngularRad(linearMps: Float): Double`, `computeTeleopVelocity(command: String, linearMps: Float): Pair<Double, Double>`, `buildUpdatedSpeedPolygons(existing: JSONArray?, speedMps: Double): JSONArray`
  - `DamanRobotController.setReemanPathSpeed(speedMps: Float, manualSpeedMps: Float? = null): Result<String>`

- [ ] **Step 1: Write failing unit tests in `ReemanSpeedControlTest.kt`**

Test:
- `clampSpeedMps` clamps low (`0.01f` → `0.1f`), high (`2.0f` → `0.8f`), and `Float.NaN` → default.
- `computeTeleopVelocity("forward", 0.5f)` → `(0.5, 0.0)`.
- `computeTeleopVelocity("left", 0.6f)` → `(0.0, 1.0)` (clamped max).
- `computeTeleopVelocity("right", 0.1f)` → `(0.0, -0.2)` (clamped min).
- `computeTeleopVelocity("stop", 0.8f)` → `(0.0, 0.0)`.
- `buildUpdatedSpeedPolygons` keeps `"laju"` polygon and adds/replaces `"admin_global_speed"` with requested speed, and handles `null` input.

- [ ] **Step 2: Run Android unit test to verify it fails**

Run: `.\gradlew.bat testAdminDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.ReemanSpeedControlTest"`
Expected: FAIL (`Unresolved reference: ReemanSpeedMath`).

- [ ] **Step 3: Implement `PreferencesHelper` speed keys, `ReemanSpeedMath`, and `DamanRobotController` wiring**

- In `PreferencesHelper.kt`: add `getManualSpeedMps`, `setManualSpeedMps`, `getPathSpeedMps`, `setPathSpeedMps` using `clampSpeedMps` logic.
- In `DamanRobotController.kt`:
  - Add `ReemanSpeedMath` helper object (pure Kotlin + `org.json`, unit-testable without Android).
  - Add `val linearSpeedMps: Float? = null` to `DamanCommand`.
  - Update `sendCommand` Reeman branch to compute `(vx, vth)` via `ReemanSpeedMath.computeTeleopVelocity(command.command, command.linearSpeedMps ?: ReemanSpeedMath.DEFAULT_MANUAL_SPEED_MPS)` and pass `linearSpeedMps` to `sendBackendTeleop` fallback.
  - Add `setReemanPathSpeed(speedMps: Float, manualSpeedMps: Float? = null): Result<String>` that tries direct `GET /reeman/special_polygon` + `POST /cmd/special_polygon` (respecting `routeCache`) and falls back to backend `POST /api/v1/robot/speed`.

- [ ] **Step 4: Run Android unit test to verify it passes**

Run: `.\gradlew.bat testAdminDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.ReemanSpeedControlTest"`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/data/PreferencesHelper.kt app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt app/src/test/java/com/example/aiguidance_bot/telemetry/ReemanSpeedControlTest.kt
git commit -m "feat(android): add speed preferences and Reeman speed controller helpers"
```

---

### Task 4: Admin App `Speed` Button & Dual-Slider Dialog UI

**Files:**
- Modify: `app/src/main/res/layout/activity_slam_map.xml` (row 2 of `slamTopBar`)
- Create: `app/src/main/res/layout/dialog_robot_speed.xml`
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt`

**Interfaces:**
- Consumes: Task 3 `PreferencesHelper`, `ReemanSpeedMath`, `DamanCommand.linearSpeedMps`, `DamanRobotController.setReemanPathSpeed`
- Produces: Single `Speed` button (`btnSlamSpeed`) opening `dialog_robot_speed.xml` with two sliders (`seekManualSpeed`, `seekPathSpeed`) and `Reset` / `Cancel` / `Apply`.

- [ ] **Step 1: Add `btnSlamSpeed` to `activity_slam_map.xml`**

In `slamTopBar` row 2 (after `btnSlamList`): add `Button` with `android:id="@+id/btnSlamSpeed"`, equal weight (`layout_width="0dp"`, `layout_weight="1"`), `layout_marginStart="6dp"`, `layout_height="40dp"`, `backgroundTint="#334155"`, `text="Speed"`, `textColor="#22D3EE"`, `textSize="12sp"`, `textStyle="bold"`.

- [ ] **Step 2: Create `app/src/main/res/layout/dialog_robot_speed.xml`**

Dark-themed dialog layout (`#0F172A` background) containing:
- Title: `"Robot Speed"`
- Section 1: `"Manual Drive (D-pad)"`, live readout `tvManualSpeedValue` (`"0.30 m/s  •  Turn: 0.50 rad/s (auto)"`), `SeekBar` `seekManualSpeed` (`android:max="14"` mapping index `0..14` → `0.10..0.80 m/s` in `0.05` steps)
- Section 2: `"Path Following (Nav / Loop)"`, live readout `tvPathSpeedValue` (`"0.40 m/s"`), `SeekBar` `seekPathSpeed` (`android:max="14"`)
- Action row: `btnSpeedReset` (`"Reset"`), `btnSpeedCancel` (`"Cancel"`), `btnSpeedApply` (`"Apply"`)

- [ ] **Step 3: Wire `btnSlamSpeed`, dialog, and D-pad in `SlamMapActivity.kt`**

- Track `private var manualSpeedMps: Float = ReemanSpeedMath.DEFAULT_MANUAL_SPEED_MPS` and `private var pathSpeedMps: Float = ReemanSpeedMath.DEFAULT_PATH_SPEED_MPS`, loaded from `PreferencesHelper` in `onCreate`.
- In `startHoldMovement`, pass `linearSpeedMps = manualSpeedMps` in `DamanCommand(...)`.
- Wire `btnSlamSpeed.setOnClickListener { showSpeedControlDialog() }`:
  - Initializes both `SeekBar`s from saved prefs.
  - Updates readout labels live while dragging.
  - **Reset** snaps sliders to `0.30 m/s` and `0.40 m/s`.
  - **Apply** saves both values in `PreferencesHelper`, updates `manualSpeedMps`/`pathSpeedMps`, calls `robotController.setReemanPathSpeed(newPath, newManual)` off the main thread, and shows clear success or error feedback in `tvStatus` (e.g., `"Speed saved: Manual 0.40 m/s • Path 0.50 m/s"` or `"Saved locally; robot update failed: ..."`).

- [ ] **Step 4: Run full unit test suites and assemble Admin debug APK**

Run:
```powershell
.\gradlew.bat testAdminDebugUnitTest assembleAdminDebug
.\venv\Scripts\python.exe -m unittest tests/test_reeman_speed_control.py tests/test_reeman_admin_endpoints.py -v
```
Expected: All Android & Python tests PASS and `assembleAdminDebug` builds cleanly.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/res/layout/activity_slam_map.xml app/src/main/res/layout/dialog_robot_speed.xml app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt
git commit -m "feat(admin): add Speed button and dual-slider speed dialog in SlamMapActivity"
```
