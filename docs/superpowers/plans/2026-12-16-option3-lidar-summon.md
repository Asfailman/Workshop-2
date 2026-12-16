# Option 3: Voice Wake-Word + PC Vision + Reeman 2D LiDAR Summon Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** Enable reliable robot summoning on the Android 6.0 chest tablet using Voice Wake-Word + PC MJPEG Vision + Reeman 2D LiDAR exact-distance approach, staying stopped until the 30s idle countdown finishes.

**Spec:** [2026-12-16-option3-lidar-summon-design.md](file:///c:/UTeM/Workshop-2/docs/superpowers/specs/2026-12-16-option3-lidar-summon-design.md)

## Global Constraints
- Android `minSdk = 23` (must work on Android 6.0 without MediaPipe).
- Backend runs on Python 3.15 (`venv`); avoid requiring packages without Python 3.15 wheels.
- `/reeman/laser` coordinates `(wx, wy)` are in Reeman map coordinates; convert to robot-local `(dx, dy)` using `(pose.x, pose.y, pose.theta)`.
- Never trigger summon on casual speech or people walking past without a wake phrase or high raised hand.

---

### Task 1: Reeman 2D LiDAR Person Finder & `/summon` Integration
- Modify `module_1_back_end/backend/services/robot_motion_service.py`: add `find_nearest_person_from_laser(laser_coords, pose, bearing_deg=0.0, half_fov_deg=25.0, min_dist_m=0.6, max_dist_m=8.0)`.
- Modify `module_1_back_end/backend/api/v1/robot.py`: add `use_lidar: bool = True` to `RobotSummonRequest`; in `/summon` (`ROBOT_PROTOCOL == "reeman"`), query `get_reeman_laser()` + `get_reeman_pose()` and approach `0.65m` in front of the nearest LiDAR target within `±25°` of `bearing_deg` (falling back to `estimated_distance_cm` if no cluster is found).
- Test: `tests/test_reeman_lidar_summon.py`.

### Task 2: Tablet Camera Auto-Registration & PC Vision Stream Watcher
- Create `module_1_back_end/backend/services/camera_gesture_service.py`: stores registered tablet MJPEG stream URL, parses MJPEG `--frame` JPEG chunks, and runs lightweight upper-frame raised-hand motion/skin detection (or OpenCV if installed) to detect intentional raised hands and trigger Reeman LiDAR summon.
- Modify `module_1_back_end/backend/api/v1/robot.py`: add `POST /api/v1/robot/camera/register`, `GET /api/v1/robot/camera/status`, `POST /api/v1/robot/camera/watch/start`, `POST /api/v1/robot/camera/watch/stop`.
- Test: `tests/test_camera_gesture_service.py`.

### Task 3: Android 6.0 Wake-Word Matcher & Tablet Camera Auto-Registration
- Create `app/src/main/java/com/example/aiguidance_bot/vision/WakeWordMatcher.kt` + `app/src/test/java/com/example/aiguidance_bot/vision/WakeWordMatcherTest.kt`.
- Modify `app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt`: add `registerTabletCamera(streamUrl)` and `useLidar: Boolean = true` in `summonRobotToUser`.
- Modify `app/src/main/java/com/example/aiguidance_bot/MainActivity.kt`: register `:8090/video_feed` on `startRobotWatchMode`, run lightweight `SpeechRecognizer` wake-word listener during `PATROLLING` (ignoring casual speech, triggering `handleHandSummon` only on wake phrases), and poll `/api/v1/robot/camera/status` so PC-vision summons also transition the tablet to `CHATBOT` + 30s idle countdown.
