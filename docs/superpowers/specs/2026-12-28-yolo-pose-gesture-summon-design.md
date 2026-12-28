# Long-Range Hand Raise & Wave Summon (Backend YOLO11-Pose + ByteTrack)

**Date:** 2026-12-28
**Status:** Draft (awaiting user approval)

## Intent & Why

The current on-device hand gesture summon pipeline fails on the physical Reeman Bigman robot when patrolling:
- `MoveNetActionLogic.kt` drops every person with `shoulderWidth < 0.08f` (~4.5 m max), so users at 5 m–10 m can never trigger a summon.
- `HandGestureDetector.kt` captures at `640×480` and `MoveNetActionDetector.kt` squashes the entire frame to `192×192` for a **single-person** model (`MoveNet SinglePose Lightning`), losing wrist/arm detail at distance and letting background people steal focus.
- Wave detection (`isOscillating()`) tracks raw image `wrist.x` instead of torso-relative position, so robot driving/turning breaks it.
- The robot's Android 6.0 RK3399 chest tablet shares its CPU across MoveNet, `ObstacleObjectDetector`, and `TabletCameraStreamer` JPEG encoding, reducing FPS and adding motion blur compared to a modern personal tablet.
- Meanwhile, the existing backend `CameraGestureService` (`module_1_back_end/backend/services/camera_gesture_service.py`) only does a `160×120` frame-diff + skin-color mask, which intentionally drops frames while the robot moves (`total_active >= MAX_TOTAL_ACTIVE`).

Because the chest tablet is already connected over Wi-Fi to the backend laptop (**NVIDIA RTX 3050 4 GB + Ryzen 5 7535HS**) and already streams MJPEG at `http://<TABLET_IP>:8090/video_feed`, offloading multi-person pose + tracking to the backend solves accuracy, range (1 m–10 m), and moving-robot reliability at once.

## Goals, Non-Goals & Anti-Goals

### Goals
- Reliably detect **both** raised-hand (`raise_hand`) and waving (`wave_summon`) gestures from **1 m to 10 m** away.
- Work reliably **while the robot is moving or turning** and **with multiple people in view** (no single-person hijacking, no raw frame-diff rejection).
- Keep existing backend summon wiring (`_handle_camera_summon(bearing_deg)` in `module_1_back_end/backend/api/v1/robot.py`, REST endpoints for register/status/start/stop/acknowledge).
- Run comfortably alongside Ollama (`llama3.2:3b`) and Whisper STT on an **RTX 3050 4 GB** laptop.
- Provide clean, tunable thresholds and clear debug/status telemetry (detected people count, active gesture, track ID, bearing, estimated distance, backend FPS, device `cuda`/`cpu`).

### Non-Goals
- Training a brand-new custom gesture neural network from scratch (rule-based torso-relative geometry on accurate YOLO11-Pose keypoints is fast, interpretable, and easy to tune for 1 m–10 m).
- Replacing `ObstacleFrameAnalyzer` / LiDAR obstacle avoidance.
- Building a brand-new Android admin UI screen (existing camera URL registration & status endpoints remain compatible).

### Anti-Goals (what would count as failure even if it technically runs)
- Triggering false summons from walking, swinging arms near waist height, or camera shake while the robot moves.
- Exhausting the RTX 3050's 4 GB VRAM and crashing Ollama or Whisper during a live demo.
- Starving the Android tablet's MJPEG stream by running redundant heavy on-device ML while backend gesture watch is active.

## Constraints

- **Robot chest tablet:** Android 6.0+ (`minSdk = 23`), RK3399 CPU, streams MJPEG over HTTP on port `8090` (`/video_feed`).
- **Backend laptop:** NVIDIA RTX 3050 **4 GB VRAM**, Ryzen 5 7535HS, Windows, Python `venv`, FastAPI (`scripts/run_backend.py`).
- **Shared GPU budget:** Ollama `llama3.2:3b` and Whisper may also use VRAM, so the pose model must be lightweight and use FP16 (`half=True`) on CUDA.
- **No `camera_gesture_service` API breakage:** `register_stream`, `start_watching`, `stop_watching`, `acknowledge_summon`, `get_status`, and `set_on_summon(callback)` must keep working with existing callers and tests.

## Approaches Considered

| Approach | Summary | Trade-offs | Decision |
| --- | --- | --- | --- |
| **A — Backend YOLO11-Pose + ByteTrack** | Stream higher-res MJPEG from tablet to backend; run `yolo11s-pose` (or `yolo11n-pose`) + ByteTrack on RTX 3050; evaluate torso-relative raise/wave per tracked person ID. | Needs Wi-Fi during patrol (~50–150 ms latency, negligible for summoning). Frees tablet CPU and detects multiple people accurately at 1 m–10 m even while moving. | **Picked** (user confirmed Wi-Fi + RTX 3050 backend) |
| **B — On-device Android only** | Patch `MoveNetActionLogic.kt` cutoff + torso-relative wave, add crop-then-pose using `ssd_mobilenet_v1`. | 100% offline, but RK3399 CPU is too slow for multi-person crop-then-pose and accuracy beyond ~6–7 m remains weak. | Rejected |
| **C — Hybrid (Backend + On-device fallback)** | Option A when Wi-Fi is up + patched MoveNet when backend is unreachable. | Most resilient, but two separate detectors to tune and maintain. | Rejected for now (can be added later if needed) |

## Architecture & Design

### 1. Gesture Classifier Module (Pure Python, Unit-Testable)
New file: `module_1_back_end/backend/services/pose_gesture_logic.py`

Extracts pure geometry and temporal tracking logic with **zero** `ultralytics` / `cv2` / `requests` dependency so it is fast and straightforward to unit test with pytest:

- **Input per tracked person per frame:** `track_id`, COCO-17 keypoints `(x, y, conf)` in pixel or normalized coordinates, bounding box `(x1, y1, x2, y2)`, timestamp `t_s`, image width `W`.
- **Keypoint visibility & distance handling (1 m–10 m):**
  - Drop the old `shoulderWidth < 0.08` cutoff. Instead require a valid person box height (e.g., `box_height_px >= 40` at 640p/720p — a 1.7 m person at 10 m with a ~62° HFOV webcam is roughly ~60–90 px tall at 720p) and upper-body keypoints (left/right shoulder conf ≥ `0.25`, or nose + one shoulder).
  - Estimate distance from bounding-box height (or shoulder span when both shoulders are high-confidence) clamped to `[0.5, 12.0]` meters.
- **Torso-relative raise-hand (`raise_hand`):**
  - Scale reference `S = shoulder_width` (fallback: `box_height * 0.22`).
  - Wrist is considered **raised** when `wrist.conf >= 0.28` AND `wrist.y < shoulder.y - 0.18 * S` (image Y increases downward).
  - Prefer wrist above elbow (`wrist.y < elbow.y + 0.10 * S`) when elbow conf ≥ `0.25` to reject hands tucked near the chin or holding a phone.
- **Torso-relative wave (`wave_summon`):**
  - Track a short sliding window (`deque` of last ~1.2 s, keyed by `track_id`) of **normalized horizontal wrist offset relative to that person's shoulder midpoint**:
    `rel_x = (wrist.x - shoulder_mid_x) / S`
  - Because `rel_x` is centered on the person's own shoulders and scaled by their own shoulder width, **robot driving, turning, and approaching the person do not cause drift or false waves**.
  - A wave is detected when the wrist stays at or above `shoulder.y + 0.20 * S` across the window, `span = max(rel_x) - min(rel_x) >= 0.35`, total path length `>= 1.6 * span`, and at least **2 direction reversals** occur (eliminating a single straight arm lift or passing blur).
- **Temporal confirmation & multi-person selection:**
  - Require a per-`track_id` sliding confirmation window (e.g., `>= 4` active gesture frames out of the last `6` analyzed frames, or ≥ `0.35 s` hold) before triggering `summon`.
  - When multiple people trigger simultaneously, select the closest confirmed person (largest box height / smallest estimated distance), breaking ties by wave over static raise-hand, then highest confidence.
  - Garbage-collect stale `track_id` histories after `2.0 s` without sightings.
- **Bearing calculation:**
  - `bearing_deg = ((0.5 - center_x_norm) / 0.5) * (HFOV_DEG / 2.0)` with default `HFOV_DEG = 62.0` (matching existing robot code).

### 2. Backend Pose Service (`CameraGestureService`)
Update: `module_1_back_end/backend/services/camera_gesture_service.py`

- **Model & runtime:** Load `ultralytics.YOLO(model_name)` lazily on `start_watching()` (default `yolo11s-pose.pt`, overridable via env var `GESTURE_POSE_MODEL`, e.g. `yolo11n-pose.pt` if sharing VRAM heavily with Ollama + Whisper).
- **Device & precision:** Auto-select `cuda:0` when `torch.cuda.is_available()`, else `cpu`. Use `half=True` (FP16) on CUDA to keep VRAM around ~300–500 MB.
- **Tracking:** Run `model.track(frame, persist=True, tracker="bytetrack.yaml", imgsz=640, conf=0.30, classes=[0], verbose=False)` (default `imgsz=640`, configurable via `GESTURE_IMGSZ=640` or `960` for extra 8 m–10 m sharpness on RTX 3050).
- **Latest-frame consumer (no lag buildup):** Keep a frame reader that always discards stale buffered MJPEG frames and processes only the newest decoded frame so latency stays ~50–150 ms even if Wi-Fi jitters.
- **Fallback guard:** If `ultralytics` is not installed or fails to initialize, log a clear error into `last_error` and cleanly fall back to the existing OpenCV motion check only if explicitly enabled (`GESTURE_ALLOW_LEGACY_FALLBACK=false` by default so silent bad detections don't mask a missing package).
- **Status payload additions** (backward-compatible—all existing keys kept):
  - `engine`: `"yolo_pose"` (or `"legacy_cv"`)
  - `model`: e.g. `"yolo11s-pose.pt"`
  - `device`: `"cuda:0"` or `"cpu"`
  - `fps`: rolling inference FPS
  - `people_detected`: count of tracked people in latest frame
  - `last_summon_action`: `"raise_hand"` | `"wave_summon"` | `null`
  - `last_summon_distance_m`: float | `null`
  - `last_summon_track_id`: int | `null`
- **Existing callback:** Still invokes `self._on_summon(bearing_deg)` on summon with the existing `SUMMON_COOLDOWN_S = 8.0` cooldown.

### 3. Android Tablet Stream & CPU Relief
Minimal, targeted updates in the Android app so the tablet feeds clean frames to the backend without choking its RK3399 CPU:
- `TabletCameraStreamer.kt`: Keep MJPEG server at `:8090/video_feed`, bump JPEG quality slightly only if bandwidth is fine (stay around `70–75`), and avoid redundant encodes when no client is connected (already guarded by `activeClients.get() <= 0`).
- `HandGestureDetector.kt`:
  - Raise preferred `ImageAnalysis` target resolution from `640×480` to `1280×720` (with CameraX automatically falling back to the closest supported size on older Android 6.0 sensors).
  - Add an option/mode flag (e.g. `runOnDevicePose: Boolean`, default configurable) so when the backend PC is watching the stream, the tablet **only** captures & streams frames (and keeps `ObstacleFrameAnalyzer` if needed) instead of also burning RK3399 CPU on MoveNet + SSD MobileNet every frame.

### 4. Config & Dependencies
- Update `requirements.txt` to include notes / optional or direct entries for `opencv-python>=4.9.0` and `ultralytics>=8.3.0` (note: PyTorch with CUDA 12.x should be installed via the official PyTorch index URL on the RTX 3050 laptop so CUDA is active rather than CPU-only torch).
- Add env var defaults in `module_1_back_end/backend/core/config.py`:
  - `GESTURE_POSE_MODEL` (default `"yolo11s-pose.pt"`)
  - `GESTURE_IMGSZ` (default `960` on CUDA? — **my call:** default `640` first for lower VRAM/latency, document `960` as an easy accuracy boost for 8 m–10 m!)
  - `GESTURE_MIN_BOX_HEIGHT_PX` (default `40`)
  - `GESTURE_HFOV_DEG` (default `62.0`)
  - `GESTURE_DEVICE` (default `"auto"`)

### 5. What's Left to the Builder
- Exact wording of any status strings shown in logs or admin UI.
- Choosing between downloading `yolo11s-pose.pt` automatically via Ultralytics on first run vs. committing a helper download step in `scripts/setup/download_models.py` (prefer **not** committing `.pt` weights to git).
- Adding a small standalone webcam/video test script (optional) to visually verify detections and tune thresholds from 1 m to 10 m with the real robot camera.

## Calls Made (for user review)
- **`yolo11s-pose.pt` as default model** (with `yolo11n-pose.pt` documented if VRAM gets tight alongside Ollama + Whisper) — good accuracy/speed balance for 1 m–10 m on an RTX 3050 4 GB with FP16.
- **`GESTURE_IMGSZ = 640` default** (easily raised to `960` via env var if 8 m–10 m detections need extra pixels).
- **Drop-stale-frames reader** on the MJPEG stream so Wi-Fi lag never queues up old frames.
- **No silent fallback to the broken skin-motion detector** when `ultralytics` is missing, so setup issues surface loudly in `last_error`.
- **Keep existing `CameraGestureService` API** and `_handle_camera_summon(bearing_deg)` untouched.

## Testing Strategy
1. **Unit tests (`pytest`):** Test `pose_gesture_logic.py` thoroughly with synthetic COCO-17 keypoint sequences:
   - Stationary raised hand at 1 m, 5 m, and 10 m scales triggers `raise_hand`.
   - Waving hand **while the whole person shifts horizontally across the frame** (simulating robot turning/moving) triggers `wave_summon`.
   - Walking / hands-at-waist / person drifting laterally without waving produces **no** trigger.
   - Multi-person scene where a background person waves and a foreground person stands idle still detects the waving person.
   - Cooldown, confirmation window (`4/6` hits), and stale `track_id` cleanup work cleanly.
2. **Service tests (`pytest`):** Test `CameraGestureService` status fields, callback firing, and backward compatibility with a mocked detector.
3. **End-to-end check on laptop:** Verify CUDA is detected, VRAM usage stays comfortable alongside Ollama, and live/recorded test footage at 1 m–10 m triggers accurately while moving.
