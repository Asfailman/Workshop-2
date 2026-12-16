# Reeman Interactive SLAM Map & Point-Drop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an interactive SLAM map screen in the Android Admin app (matching `http://192.168.0.238/`) that renders the live Reeman occupancy-grid map, LiDAR scan, virtual walls, saved positions, and robot pose, lets the admin drop points on the map to navigate or save named waypoints, and supports Build/Save Map mode—working both on local Wi-Fi and over `ngrok` via the FastAPI backend.

**Architecture:** Extend `robot_motion_service.py` and `/api/v1/robot/*` to proxy Reeman's map, LiDAR, virtual-wall, mode/save-map, and save-position endpoints; add pure coordinate-projection and base64-PNG decoding models in Kotlin; build a custom `SlamMapView` supporting pinch-zoom/pan, layer toggles, and tap-to-world coordinate picking; and host it in `SlamMapActivity` launched from the Admin controls in `RobotCameraActivity`.

**Tech Stack:** Python 3.10+ / FastAPI / `requests` / `unittest`; Android Kotlin / `Canvas` / `ScaleGestureDetector` / `OkHttp` / JUnit4.

**Spec:** User request + live Reeman Web UI (`http://192.168.0.238/` `RMB101-ROS-I5-B2.2.8G`) + [REEMAN_ROBOT_API_REFERENCE.md](file:///c:/UTeM/Workshop-2/docs/REEMAN_ROBOT_API_REFERENCE.md).

## Global Constraints

- Minimum Android SDK is `23` (`minSdk = 23`), target SDK `35`, Kotlin with `OkHttpClient` and `org.json.JSONObject` (no new third-party map SDKs).
- Must work both directly on LAN (`http://192.168.0.238`) and remotely via `ngrok` (`workshopBackendUrl` → `/api/v1/robot/*`).
- All coordinates passed to Reeman `POST /cmd/nav` and `POST /cmd/reloc_pose` must be `(x_meters: Double, y_meters: Double, theta_rad: Double)`.
- Preserve existing Admin teleop, patrol, and E-Stop safety behavior; any navigation/docking action must be cancellable via `Cancel` or `E-STOP`.

## Review Focus

- **Missing or malformed `/reeman/map` metadata** (`resolution <= 0`, `width == 0`, or empty `image_url`): `ReemanMapProjection` must return `null` / safe fallback bounds instead of dividing by zero or crashing `BitmapFactory.decodeByteArray`.
- **Map tap outside the occupancy-grid bitmap bounds**: tapping the teal background outside the map PNG must clamp or ignore invalid pixel coordinates cleanly without throwing.
- **Unreachable robot over LAN when using `ngrok`**: every new `DamanRobotController` map/mode/position call must fall back to `/api/v1/robot/*` when direct `http://192.168.0.238` fails or is blank.
- **Concurrent polling during `Build mode` (mapping)**: polling `/reeman/map` every ~2–3s while `/reeman/pose` + `/reeman/laser` poll every ~1s must not leak bitmaps or block the UI thread; decode PNGs on `Dispatchers.IO`.
- **Accidental tap-to-navigate while panning/zooming**: `SlamMapView` must distinguish a single tap (`< 12px` drag slop, single pointer) from pan/pinch gestures before firing `onMapTapped(worldX, worldY)`.

---

### Task 1: Backend Reeman SLAM Map, LiDAR, Walls, Mode & Save-Position Proxy Endpoints

**Files:**
- Modify: `module_1_back_end/backend/services/robot_motion_service.py:590-615`
- Modify: `module_1_back_end/backend/api/v1/robot.py:165-178`
- Test: `tests/test_reeman_slam_map_endpoints.py`

**Interfaces:**
- Consumes: `get_robot_base_url()` in `backend.core.config`
- Produces:
  - `GET /api/v1/robot/map` → `{"map": {...}}`
  - `GET /api/v1/robot/laser` → `{"coordinates": [[x, y], ...]}`
  - `GET /api/v1/robot/walls` → `{"coordinates": [[x, y], ...]}`
  - `POST /api/v1/robot/mode` (`{"mode": 1|2}`) → `{"mode": {...}}`
  - `POST /api/v1/robot/map/save` → `{"save_map": {...}}`
  - `POST /api/v1/robot/positions` (`{"name": str, "x": float, "y": float, "theta_deg": float}`) → `{"positions": {...}}`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_reeman_slam_map_endpoints.py
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "module_1_back_end"))

from backend.main import app
from backend.services.robot_motion_service import robot_motion_service


class TestReemanSlamMapEndpoints(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_get_map_laser_and_walls(self):
        sample_map = {"width": 320, "height": 224, "resolution": 0.05, "origin_x": -8.0, "origin_y": -5.0, "image_url": "data:image/png;base64,AAA"}
        with patch.object(robot_motion_service, "get_reeman_map", return_value=sample_map), \
             patch.object(robot_motion_service, "get_reeman_laser", return_value={"coordinates": [[1.0, 2.0]]}), \
             patch.object(robot_motion_service, "get_reeman_walls", return_value={"coordinates": [[0.5, 0.5], [1.5, 0.5]]}):
            r_map = self.client.get("/api/v1/robot/map")
            self.assertEqual(r_map.status_code, 200)
            self.assertEqual(r_map.json()["map"]["width"], 320)

            r_laser = self.client.get("/api/v1/robot/laser")
            self.assertEqual(r_laser.status_code, 200)
            self.assertEqual(r_laser.json()["coordinates"], [[1.0, 2.0]])

            r_walls = self.client.get("/api/v1/robot/walls")
            self.assertEqual(r_walls.status_code, 200)
            self.assertEqual(len(r_walls.json()["coordinates"]), 2)

    def test_mode_save_map_and_save_position(self):
        with patch.object(robot_motion_service, "set_reeman_mode", return_value={"status": "ok"}) as m_mode, \
             patch.object(robot_motion_service, "save_reeman_map", return_value={"status": "ok"}) as m_save, \
             patch.object(robot_motion_service, "save_reeman_position", return_value={"status": "ok"}) as m_pos:
            r1 = self.client.post("/api/v1/robot/mode", json={"mode": 1})
            self.assertEqual(r1.status_code, 200)
            m_mode.assert_called_once_with(1)

            r2 = self.client.post("/api/v1/robot/map/save")
            self.assertEqual(r2.status_code, 200)
            m_save.assert_called_once()

            r3 = self.client.post("/api/v1/robot/positions", json={"name": "Lobby", "x": 1.2, "y": 3.4, "theta_deg": 90.0})
            self.assertEqual(r3.status_code, 200)
            m_pos.assert_called_once_with("Lobby", 1.2, 3.4, 90.0)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m unittest tests\test_reeman_slam_map_endpoints.py`
Expected: FAIL with `AttributeError: ... does not have the attribute 'get_reeman_map'`.

- [ ] **Step 3: Implement Reeman map/laser/walls/mode/save methods in `robot_motion_service.py` and routes in `robot.py`**

Add `get_reeman_map(base_url, http_get)` (calls `GET /reeman/map`, falls back to `GET /reeman/history_map` first map if needed), `get_reeman_laser`, `get_reeman_walls`, `set_reeman_mode(mode: int)`, `save_reeman_map()`, and `save_reeman_position(name, x, y, theta_deg)` in `robot_motion_service.py`, and wire `/map`, `/laser`, `/walls`, `/mode`, `/map/save`, and `POST /positions` in `robot.py`. *(Note: verify `POST /cmd/android_target` exact JSON body on `http://192.168.0.238/` before finalizing `save_reeman_position`.)*

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m unittest tests\test_reeman_slam_map_endpoints.py`
Expected: `Ran 2 tests ... OK`

- [ ] **Step 5: Commit**

```bash
git add module_1_back_end/backend/services/robot_motion_service.py module_1_back_end/backend/api/v1/robot.py tests/test_reeman_slam_map_endpoints.py
git commit -m "feat(backend): add Reeman SLAM map, laser, walls, mode, and position proxy endpoints"
```

---

### Task 2: Pure Coordinate Projection & Map Data Models (`ReemanMapModels.kt`)

**Files:**
- Create: `app/src/main/java/com/example/aiguidance_bot/telemetry/ReemanMapModels.kt`
- Test: `app/src/test/java/com/example/aiguidance_bot/telemetry/ReemanMapProjectionTest.kt`

**Interfaces:**
- Produces:
  - `data class ReemanMapMetadata(val width: Int, val height: Int, val resolutionMPerPx: Float, val originX: Float, val originY: Float, val imageBase64: String)`
  - `object ReemanMapProjection`:
    - `fun worldToImagePixel(worldX: Float, worldY: Float, meta: ReemanMapMetadata): Pair<Float, Float>?`
    - `fun imagePixelToWorld(px: Float, py: Float, meta: ReemanMapMetadata): Pair<Float, Float>?`
    - `fun parseMapJson(json: JSONObject): ReemanMapMetadata?`
    - `fun stripDataUriPrefix(dataUri: String): String`

- [ ] **Step 1: Write the failing test**

```kotlin
package com.example.aiguidance_bot.telemetry

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ReemanMapProjectionTest {
    @Test
    fun `worldToImagePixel and imagePixelToWorld round-trip accurately`() {
        val meta = ReemanMapMetadata(
            width = 320,
            height = 224,
            resolutionMPerPx = 0.05f,
            originX = -8.0f,
            originY = -5.0f,
            imageBase64 = ""
        )
        val (px, py) = ReemanMapProjection.worldToImagePixel(0.0f, 0.0f, meta)!!
        assertEquals(160f, px, 0.01f)
        assertEquals(124f, py, 0.01f) // height - (0 - (-5))/0.05 = 224 - 100

        val (wx, wy) = ReemanMapProjection.imagePixelToWorld(px, py, meta)!!
        assertEquals(0.0f, wx, 0.01f)
        assertEquals(0.0f, wy, 0.01f)
    }

    @Test
    fun `invalid resolution returns null instead of dividing by zero`() {
        val bad = ReemanMapMetadata(320, 224, 0.0f, 0f, 0f, "")
        assertNull(ReemanMapProjection.worldToImagePixel(1f, 1f, bad))
        assertNull(ReemanMapProjection.imagePixelToWorld(10f, 10f, bad))
    }
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\gradlew.bat testAdminDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.ReemanMapProjectionTest"`
Expected: FAIL (unresolved reference `ReemanMapMetadata`).

- [ ] **Step 3: Implement `ReemanMapModels.kt`**

Implement `ReemanMapMetadata`, `ReemanMapProjection` (handling ROS occupancy-grid Y-flip: `px = (worldX - originX) / resolution`, `py = height - (worldY - originY) / resolution`), `parseMapJson` (supporting both direct `/reeman/map` and `/api/v1/robot/map` `{"map": ...}` wrapper), and `stripDataUriPrefix`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\gradlew.bat testAdminDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.ReemanMapProjectionTest"`
Expected: `BUILD SUCCESSFUL`

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/telemetry/ReemanMapModels.kt app/src/test/java/com/example/aiguidance_bot/telemetry/ReemanMapProjectionTest.kt
git commit -m "feat(android): add ReemanMapMetadata and ROS occupancy-grid coordinate projection"
```

---

### Task 3: `DamanRobotController` Map, LiDAR, Walls & Build-Mode Client Methods

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt:380-430`
- Test: `app/src/test/java/com/example/aiguidance_bot/telemetry/DamanRobotControllerMapTest.kt`

**Interfaces:**
- Consumes: `ReemanMapMetadata`, `ReemanMapProjection` (Task 2)
- Produces:
  - `suspend fun fetchReemanMap(): Result<ReemanMapMetadata>`
  - `suspend fun fetchReemanLaser(): Result<List<Pair<Float, Float>>>`
  - `suspend fun fetchReemanWalls(): Result<List<Pair<Float, Float>>>`
  - `suspend fun setReemanMode(mode: Int): Result<JSONObject>`
  - `suspend fun saveReemanMap(): Result<JSONObject>`
  - `suspend fun saveReemanPosition(name: String, x: Double, y: Double, thetaDeg: Double): Result<JSONObject>`

- [ ] **Step 1: Write the failing test**

Write `DamanRobotControllerMapTest.kt` testing `parseCoordinatesList(json)` for `/reeman/laser` and `/reeman/restrict_layer` (`{"coordinates": [[1.2, 3.4], [5.6, 7.8]]}` and empty/null `coordinates`).

- [ ] **Step 2: Run test to verify it fails**

Run: `.\gradlew.bat testAdminDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.DamanRobotControllerMapTest"`
Expected: FAIL (unresolved reference).

- [ ] **Step 3: Implement map/laser/walls/mode/save methods in `DamanRobotController.kt`**

Each method tries direct Reeman (`$baseUrl/reeman/...` or `$baseUrl/cmd/...`) when `isReemanBridgeUrl(baseUrl)` is true, and falls back to `backendRobotUrl(...)` (`GET /api/v1/robot/map`, `/laser`, `/walls`, `POST /mode`, `/map/save`, `/positions`).

- [ ] **Step 4: Run test to verify it passes**

Run: `.\gradlew.bat testAdminDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.DamanRobotControllerMapTest"`
Expected: `BUILD SUCCESSFUL`

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt app/src/test/java/com/example/aiguidance_bot/telemetry/DamanRobotControllerMapTest.kt
git commit -m "feat(android): add Reeman map, laser, walls, and build-mode methods to DamanRobotController"
```

---

### Task 4: Interactive `SlamMapView` Canvas (Occupancy Grid + Overlays + Tap-to-Drop Point)

**Files:**
- Create: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapView.kt`
- Test: `app/src/test/java/com/example/aiguidance_bot/ui/SlamMapHitTest.kt`

**Interfaces:**
- Consumes: `ReemanMapMetadata`, `ReemanMapProjection`, `ReemanSavedPosition`
- Produces:
  - `class SlamMapView(context, attrs)` with:
    - `fun updateMapBitmap(bitmap: Bitmap?, metadata: ReemanMapMetadata?)`
    - `fun updateTelemetry(poseX: Float?, poseY: Float?, thetaRad: Float, laserPts: List<Pair<Float, Float>>, wallPts: List<Pair<Float, Float>>, savedPositions: List<ReemanSavedPosition>)`
    - `fun setLayerVisibility(showPositions: Boolean, showLaser: Boolean, showWalls: Boolean)`
    - `fun resetExtent()`
    - `var onMapWorldTapped: ((worldX: Double, worldY: Double) -> Unit)?`
    - `var onSavedPositionTapped: ((ReemanSavedPosition) -> Unit)?`

- [ ] **Step 1: Write the failing test**

Write `SlamMapHitTest.kt` verifying `SlamMapGestureMath.findNearestPosition(tapPxX, tapPxY, screenPins, hitRadiusPx = 36f)` returns the tapped `ReemanSavedPosition` within radius and `null` outside radius, and `isSingleTap(dx, dy, slopPx = 12f)` returns `true` for taps and `false` for drags.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\gradlew.bat testAdminDebugUnitTest --tests "com.example.aiguidance_bot.ui.SlamMapHitTest"`
Expected: FAIL.

- [ ] **Step 3: Implement `SlamMapView.kt`**

Render teal background (`#2E8B99` matching Reeman Web UI), occupancy-grid `Bitmap` transformed by zoom/pan `Matrix`, red dotted virtual walls, orange LiDAR dots, pink circular position pins (`charging_pile`, `Point_A`, etc.) with labels, and green directional robot arrow. Support `ScaleGestureDetector` pinch-to-zoom, single-finger pan, and single-tap hit-testing (pin first, then `onMapWorldTapped`).

- [ ] **Step 4: Run test to verify it passes**

Run: `.\gradlew.bat testAdminDebugUnitTest --tests "com.example.aiguidance_bot.ui.SlamMapHitTest"`
Expected: `BUILD SUCCESSFUL`

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/ui/SlamMapView.kt app/src/test/java/com/example/aiguidance_bot/ui/SlamMapHitTest.kt
git commit -m "feat(android): add interactive SlamMapView with pinch-zoom, overlays, and tap-to-drop point"
```

---

### Task 5: `SlamMapActivity` Screen & Admin Integration

**Files:**
- Create: `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt`
- Create: `app/src/main/res/layout/activity_slam_map.xml`
- Modify: `app/src/main/AndroidManifest.xml:48-52`
- Modify: `app/src/main/res/layout/activity_robot_camera.xml:57-70`
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/RobotCameraActivity.kt:230-240`

**Interfaces:**
- Consumes: `SlamMapView` (Task 4), `DamanRobotController` (Task 3)
- Produces: Full-screen interactive map screen launched from Admin header button `🗺 SLAM`.

- [ ] **Step 1: Create `activity_slam_map.xml` and register `SlamMapActivity` in `AndroidManifest.xml`**

Include:
- Top bar: Back, live status (`Navi Mode` / `Build Mode`, battery %), **Navi / Build Map** toggle, **Save Map** button, **List** (Calibration List) button, **E-STOP** button.
- Full-bleed `SlamMapView` with floating `+` / `−` / `E` (reset extent) controls on the left, layer checkboxes (`Position`, `LiDAR`, `Walls`) on the top-right, tap-action mode chips (`Drop & Go`, `Save Point`, `Relocate`) at the bottom-left, and a compact D-pad on the bottom-right for driving during mapping.

- [ ] **Step 2: Implement `SlamMapActivity.kt`**

- Poll `fetchReemanMap()` every 2.5s (decoding base64 PNG on `Dispatchers.IO`) and `fetchReemanPose()` + `fetchReemanLaser()` + `fetchReemanPositions()` + `fetchReemanWalls()` every 1s.
- On `onMapWorldTapped(wx, wy)`:
  - If mode == **Drop & Go**: show confirmation or immediately send `navigateToReemanPosition(wx, wy, 0.0)` and draw a temporary target marker.
  - If mode == **Save Point**: prompt for point name (e.g., `Point_D` or `charging_pile`) and call `saveReemanPosition(...)`.
  - If mode == **Relocate**: call `relocateReemanPose(wx, wy, 0.0)`.
- On `onSavedPositionTapped(pos)`: open quick action sheet (**Navigate Here**, **Relocate Here**, **Dock Here** if `charging_pile`).
- Add `🗺 SLAM` button in `activity_robot_camera.xml` header (visible only when `BuildConfig.IS_ADMIN`) launching `SlamMapActivity`.

- [ ] **Step 3: Build & run all Admin unit tests**

Run: `.\gradlew.bat testAdminDebugUnitTest assembleAdminDebug`
Expected: `BUILD SUCCESSFUL`

- [ ] **Step 4: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt app/src/main/res/layout/activity_slam_map.xml app/src/main/AndroidManifest.xml app/src/main/res/layout/activity_robot_camera.xml app/src/main/java/com/example/aiguidance_bot/ui/RobotCameraActivity.kt
git commit -m "feat(admin): add full-screen interactive SLAM map with point-drop navigation and mapping mode"
```
