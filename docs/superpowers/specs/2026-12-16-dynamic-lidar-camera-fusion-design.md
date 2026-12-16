# Dynamic-LiDAR + Camera-Strip Fusion Design (Approach 3)

**Date:** 2026-12-16
**Goal:** Allow the robot to keep moving along its multi-point loop in crowded spaces while accurately identifying **which** nearby person is raising/waving their hand and navigating `65 cm` in front of that specific person.

## Approaches Considered
1. **Camera-First → LiDAR Lock** — Scans full camera frame, then matches angle to LiDAR. Simple, but wastes checks on background clutter.
2. **Nearest LiDAR Obstacle → Turn & Check** — Turns robot toward every nearby passerby. Causes jittery stops in busy hallways.
3. **Dynamic-LiDAR + Camera-Strip Fusion (Chosen)** — Uses the saved SLAM map (`/reeman/map`) to subtract static walls from live LiDAR (`/reeman/laser`), clusters dynamic human obstacles, projects each person's angle onto a narrow vertical camera strip in `camera_gesture_service.py`, and locks onto the exact `(x, y)` of the person whose strip shows a raised/waving hand.

## Architecture & Data Flow

1. **Static Wall Subtraction (`LidarDynamicClusterer`)**
   - Load the active SLAM occupancy grid (`/reeman/map`: `width`, `height`, `resolution`, `origin_x`, `origin_y`, `image_url` PNG) once and cache a binary obstacle mask (dark/occupied pixels dilated by ~`0.25m` / ~5 px so minor localization jitter on walls is ignored).
   - For each live `/reeman/laser` scan (`[[wx, wy], ...]`), discard points that fall on the dilated static wall mask.
   - Convert remaining **dynamic points** to robot-local `(distance_m, bearing_deg)` using `/reeman/pose`, filter to `0.6m .. 8.0m` within the camera's `±30°` horizontal FOV, and group adjacent points (gap `< 0.35m`, cluster width `0.15m .. 0.90m`) into **human candidate clusters**:
     `[{"bearing_deg": float, "distance_m": float, "x": float, "y": float}]`.

2. **Dynamic Cluster → Camera Vertical Strip (ROI) Projection**
   - Map each candidate's `bearing_deg` (`-30° .. +30°`) to normalized camera X: `cx = 0.5 - (bearing_deg / 60.0)`.
   - Extract a vertical strip around `cx` (half-width scaled by distance, e.g., `±0.12` at 2m, `±0.07` at 6m) in the upper `0.05 .. 0.65` height band of the tablet's `:8090/video_feed` frame.
   - Run raised-hand / wave detection (`analyze_frame_for_raised_hand`) **only** inside each candidate's strip, tracking per-candidate hit counters (`2` consecutive hits triggers). Background walls and non-human areas are completely ignored.

3. **Keep Moving + Slow-Down Window**
   - `reeman_loop_service` keeps the robot moving continuously along its multi-point loop.
   - When a dynamic human cluster is detected within `< 2.5m` inside the camera FOV, the watcher briefly increases frame-check rate and applies a short stabilization window (or gentle speed reduction if supported without interrupting `move_base`) so hand-wave detection stays crisp while moving.

4. **Lock & Approach (`65 cm` in front of the right person)**
   - The moment a candidate strip confirms a raised/waving hand, `camera_gesture_service` pauses `reeman_loop_service`, computes `(target_x, target_y, target_theta)` **`0.65m` in front of that exact cluster's `(x, y)`**, and sends `POST /cmd/nav`.
   - The robot waits in front of that user until the 30s idle countdown finishes (or *"thank you"*), then resumes the loop.
