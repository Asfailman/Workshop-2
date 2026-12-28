# Long-Range Hand Raise & Wave Summon Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the broken short-range / motion-fragile hand gesture detector with backend **YOLO11-Pose + ByteTrack** tracking over the robot tablet's existing Wi-Fi MJPEG stream, detecting raised hands and waves reliably from 1 m–10 m while the robot is moving.

**Architecture:** Keep the Android chest tablet lightweight by streaming higher-resolution MJPEG frames (`:8090/video_feed`) with optional on-device MoveNet bypass. On the RTX 3050 backend laptop, `CameraGestureService` reads only the latest decoded frame, runs `ultralytics` YOLO11-Pose + ByteTrack (`classes=[0]`, FP16 on CUDA), and passes tracked COCO-17 keypoints to a pure-Python torso-relative classifier (`pose_gesture_logic.py`) that triggers the existing `_handle_camera_summon(bearing_deg)` callback.

**Tech Stack:** Python 3.10+, FastAPI, `ultralytics>=8.3.0` (`yolo11s-pose.pt` / ByteTrack), `opencv-python>=4.9.0`, PyTorch CUDA 12.x, `pytest`, Kotlin / CameraX (Android `minSdk = 23`).

**Spec:** [2026-12-28-yolo-pose-gesture-summon-design.md](file:///c:/UTeM/Workshop-2/docs/superpowers/specs/2026-12-28-yolo-pose-gesture-summon-design.md)

## Global Constraints

- Robot chest tablet runs Android 6.0+ (`minSdk = 23`, RK3399 CPU) and streams MJPEG on port `8090` (`/video_feed`).
- Backend runs on Windows laptop with **NVIDIA RTX 3050 4 GB VRAM** + Ryzen 5 7535HS alongside Ollama (`llama3.2:3b`) and Whisper; use `half=True` (FP16) on CUDA.
- Keep existing `CameraGestureService` public methods (`register_stream`, `start_watching`, `stop_watching`, `acknowledge_summon`, `get_status`, `set_on_summon`) and all existing status keys backward-compatible.
- No silent fallback to the broken skin-motion detector unless `GESTURE_ALLOW_LEGACY_FALLBACK=true`.
- Do not commit `.pt` model weights to git.

## Review Focus

- **Person drifts horizontally while robot drives or turns without waving:** must not trigger `wave_summon` (tested in Task 2: `test_lateral_drift_without_wave_does_not_trigger`).
- **Person waves while robot drives/turns (body shifts horizontally):** must still trigger `wave_summon` because wrist X is torso-relative (tested in Task 2: `test_wave_triggers_while_person_drifts`).
- **Small person at 10 m (`box_height_px` ~60 px at 720p):** must not be rejected by old `shoulderWidth < 0.08` cutoff (tested in Task 2: `test_raise_hand_at_10m_scale_triggers`).
- **Multiple people where foreground person is idle and background person waves:** must detect the waving person instead of being hijacked by the closer idle person (tested in Task 2: `test_multi_person_selects_waving_background_person`).
- **`ultralytics` missing or fails to load:** must surface a clear error in `status["last_error"]` and not silently fall back to legacy skin-motion detection (tested in Task 3: `test_missing_ultralytics_sets_last_error_without_silent_fallback`).

---

### Task 1: Pure-Python Torso-Relative Pose Gesture Logic

**Files:**
- Create: `module_1_back_end/backend/services/pose_gesture_logic.py`
- Test: `tests/test_pose_gesture_logic.py`

**Interfaces:**
- Produces:
  - `TrackedPersonPose(track_id: int, bbox_xyxy: tuple[float, float, float, float], keypoints: list[tuple[float, float, float]], timestamp_s: float)` — dataclass where each keypoint is `(x_px, y_px, conf)` in COCO-17 order.
  - `GestureDecision(track_id: int, action: Literal["raise_hand", "wave_summon"], confidence: float, bearing_deg: float, estimated_distance_m: float)`
  - `PoseGestureTracker(min_box_height_px: float = 40.0, hfov_deg: float = 62.0, confirm_hits: int = 4, confirm_window: int = 6, wave_window_s: float = 1.2, stale_track_s: float = 2.0)`
    - `.update(poses: list[TrackedPersonPose], frame_width: int, timestamp_s: float) -> GestureDecision | None`
    - `.reset() -> None`

- [ ] **Step 1: Write failing unit tests in `tests/test_pose_gesture_logic.py`**

Cover all core behaviors and Review Focus items using synthetic COCO-17 poses:
```python
def test_raise_hand_at_1m_5m_and_10m_scales_triggers(): ...
def test_raise_hand_at_10m_scale_triggers(): ...  # box_height=60px at 1280x720
def test_wave_triggers_while_person_drifts(): ...  # shoulder center shifts +25px/frame across 1280px width
def test_lateral_drift_without_wave_does_not_trigger(): ...  # arm at waist while drifting
def test_multi_person_selects_waving_background_person(): ...
def test_simultaneous_triggers_pick_closest_then_wave(): ...
def test_confirmation_window_requires_4_of_6_hits(): ...
def test_stale_track_history_is_cleaned_up(): ...
```

- [ ] **Step 2: Run pytest to verify tests fail**

Run: `pytest tests/test_pose_gesture_logic.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'backend.services.pose_gesture_logic'`).

- [ ] **Step 3: Implement `module_1_back_end/backend/services/pose_gesture_logic.py`**

Use pure Python stdlib (`collections.deque`, `dataclasses`, `math`, `typing`). Implement:
- Scale reference `S = shoulder_width` when both shoulders have `conf >= 0.25`, else `box_height * 0.22`.
- Raised wrist check: `wrist.conf >= 0.28` and `wrist.y < shoulder.y - 0.18 * S` (and `wrist.y < elbow.y + 0.10 * S` when `elbow.conf >= 0.25`).
- Wave check over `wave_window_s`: `rel_x = (wrist.x - shoulder_mid_x) / S` while wrist stays at or above `shoulder.y + 0.20 * S`; trigger when `span >= 0.35`, `path_len >= 1.6 * span`, and direction reversals `>= 2`.
- Bearing: `((0.5 - center_x_norm) / 0.5) * (hfov_deg / 2.0)`.
- Distance estimate: `clamp(1.7 * (frame_width / (2 * tan(radians(hfov_deg / 2)))) / max(box_height_px, 1.0) * 0.75, 0.5, 12.0)` (monocular proxy, calibrated via box height).

- [ ] **Step 4: Run pytest to verify tests pass**

Run: `pytest tests/test_pose_gesture_logic.py -v`
Expected: PASS (all tests green).

- [ ] **Step 5: Commit**

```bash
git add module_1_back_end/backend/services/pose_gesture_logic.py tests/test_pose_gesture_logic.py
git commit -m "feat: add torso-relative multi-person pose gesture tracker"
```

---

### Task 2: Config Env Vars & Requirements Documentation

**Files:**
- Modify: `module_1_back_end/backend/core/config.py`
- Modify: `requirements.txt`

**Interfaces:**
- Produces in `backend.core.config`:
  - `GESTURE_POSE_MODEL: str` (default `"yolo11s-pose.pt"`)
  - `GESTURE_IMGSZ: int` (default `640`)
  - `GESTURE_MIN_BOX_HEIGHT_PX: float` (default `40.0`)
  - `GESTURE_HFOV_DEG: float` (default `62.0`)
  - `GESTURE_DEVICE: str` (default `"auto"`)
  - `GESTURE_ALLOW_LEGACY_FALLBACK: bool` (default `False`)

- [ ] **Step 1: Add gesture config constants to `module_1_back_end/backend/core/config.py`**

Read values from `os.getenv(...)` with the defaults listed in Interfaces above.

- [ ] **Step 2: Update `requirements.txt`**

Add `opencv-python>=4.9.0` and `ultralytics>=8.3.0` under the optional vision section with a clear install note for PyTorch CUDA 12.x on the RTX 3050 laptop.

- [ ] **Step 3: Quick import verification**

Run: `python -c "import sys; sys.path.insert(0, 'module_1_back_end'); from backend.core import config; print(config.GESTURE_POSE_MODEL, config.GESTURE_IMGSZ, config.GESTURE_DEVICE)"`
Expected: `yolo11s-pose.pt 640 auto`

- [ ] **Step 4: Commit**

```bash
git add module_1_back_end/backend/core/config.py requirements.txt
git commit -m "chore: add YOLO11-Pose gesture config and dependency notes"
```

---

### Task 3: Backend `CameraGestureService` with YOLO11-Pose + ByteTrack

**Files:**
- Modify: `module_1_back_end/backend/services/camera_gesture_service.py`
- Create: `tests/test_camera_gesture_service_yolo.py`

**Interfaces:**
- Consumes: `PoseGestureTracker`, `TrackedPersonPose`, `GestureDecision` from `backend.services.pose_gesture_logic`; gesture constants from `backend.core.config`.
- Produces (backward-compatible `CameraGestureService` API + extended `get_status()` keys):
  - Existing keys: `stream_url`, `watching`, `summoned`, `last_summon_bearing_deg`, `last_summon_at`, `last_error`
  - New keys: `engine`, `model`, `device`, `fps`, `people_detected`, `last_summon_action`, `last_summon_distance_m`, `last_summon_track_id`

- [ ] **Step 1: Write failing service tests in `tests/test_camera_gesture_service_yolo.py`**

```python
def test_status_includes_yolo_fields_and_legacy_keys(): ...
def test_handle_detected_summon_records_action_distance_and_track_id(): ...
def test_missing_ultralytics_sets_last_error_without_silent_fallback(): ...
def test_process_poses_triggers_on_summon_callback_with_cooldown(): ...
def test_legacy_fallback_only_used_when_flag_enabled(): ...
```

- [ ] **Step 2: Run pytest to verify tests fail**

Run: `pytest tests/test_camera_gesture_service_yolo.py -v`
Expected: FAIL (new status keys / metadata args missing).

- [ ] **Step 3: Update `module_1_back_end/backend/services/camera_gesture_service.py`**

- Keep `_iter_mjpeg_jpegs` and `analyze_frame_for_raised_hand` intact for backward compatibility and opt-in legacy fallback.
- Add lazy `_load_pose_model()` that imports `ultralytics.YOLO` and `torch`, selects `"cuda:0"` if `device == "auto"` and `torch.cuda.is_available()`, else `"cpu"`, and uses `half=(device.startswith("cuda"))`.
- Add a lightweight latest-frame holder so the MJPEG reader thread always overwrites the single pending frame (zero lag queue buildup).
- In the inference loop, run `model.track(frame, persist=True, tracker="bytetrack.yaml", imgsz=self._imgsz, conf=0.30, classes=[0], verbose=False)`, extract `TrackedPersonPose` objects, feed them to `self._gesture_tracker.update(...)`, update rolling `fps` and `people_detected`, and call `_handle_detected_summon(decision.bearing_deg, action=..., distance_m=..., track_id=...)`.
- If `ultralytics` fails to load and `GESTURE_ALLOW_LEGACY_FALLBACK` is `False`, set `last_error` clearly and stop cleanly without silently running the skin-motion detector.

- [ ] **Step 4: Run pytest to verify tests pass**

Run: `pytest tests/test_camera_gesture_service_yolo.py tests/test_pose_gesture_logic.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add module_1_back_end/backend/services/camera_gesture_service.py tests/test_camera_gesture_service_yolo.py
git commit -m "feat: integrate YOLO11-Pose and ByteTrack into CameraGestureService"
```

---

### Task 4: Android Tablet Stream Resolution & CPU Relief

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/vision/HandGestureDetector.kt`
- Modify: `app/src/main/java/com/example/aiguidance_bot/vision/TabletCameraStreamer.kt` (optional JPEG quality constant `75` if desired)

**Interfaces:**
- Modifies `HandGestureDetector` constructor with a backward-compatible default parameter:
  `private val runOnDevicePose: Boolean = true`
  so existing call sites continue to compile unchanged, while backend-watched mode can pass `runOnDevicePose = false` to skip MoveNet + SSD MobileNet on the RK3399 CPU and keep only CameraX capture + `onFrameBitmap` streaming.

- [ ] **Step 1: Update `HandGestureDetector.kt`**

- Add `private val runOnDevicePose: Boolean = true` parameter.
- Raise preferred `ImageAnalysis` resolution from `Size(640, 480)` to `Size(1280, 720)` (CameraX gracefully selects the closest supported hardware size on older Android 6.0 devices).
- Inside `analyzeFrame()`, when `!runOnDevicePose`, invoke `onFrameBitmap?.invoke(bitmap)`, recycle `bitmap`, update status once to `"Streaming to backend AI camera"`, and return early (skipping MoveNet + `ObstacleObjectDetector`).

- [ ] **Step 2: Verify existing Android unit tests compile & pass**

Run: `.\gradlew.bat testUserDebugUnitTest`
Expected: `BUILD SUCCESSFUL`.

- [ ] **Step 3: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/vision/HandGestureDetector.kt
git commit -m "feat: raise preferred camera resolution and allow streaming-only mode"
```

---

### Task 5: End-to-End Verification on RTX 3050 Laptop

- [ ] **Step 1: Run full backend test suite for gesture & robot endpoints**

Run: `pytest tests/test_pose_gesture_logic.py tests/test_camera_gesture_service_yolo.py tests/test_reeman_lidar_summon.py -v`
Expected: PASS.

- [ ] **Step 2: Check GPU/CUDA & `ultralytics` availability on laptop venv**

If not yet installed:
```powershell
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124
pip install ultralytics>=8.3.0 opencv-python>=4.9.0
```
Verify CUDA:
```powershell
python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
```
Expected: `True NVIDIA GeForce RTX 3050 Laptop GPU`.

- [ ] **Step 3: Live test checklist with physical robot**
  - Start backend (`python scripts/run_backend.py`) and register `http://<TABLET_IP>:8090/video_feed`.
  - Confirm `GET /api/v1/robot/camera/status` shows `"engine": "yolo_pose"`, `"device": "cuda:0"`, and healthy `fps`.
  - Test `raise_hand` and `wave_summon` at **1 m**, **5 m**, and **10 m** while the robot is stationary and while moving/turning.
  - Check VRAM usage with `nvidia-smi` alongside Ollama (`llama3.2:3b`); if VRAM exceeds ~3.6 GB, set `GESTURE_POSE_MODEL=yolo11n-pose.pt`.
