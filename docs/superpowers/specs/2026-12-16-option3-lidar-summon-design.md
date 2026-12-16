# Option 3 Design: Voice Wake-Word + PC Vision + Reeman 2D LiDAR Summon

**Date:** 2026-12-16
**Hardware:** Reeman Bigman (`192.168.0.238`, 2D LiDAR `/reeman/laser`), Android 6.0 chest tablet (`user` APK, front camera streaming at `:8090/video_feed` + mic), PC Backend (`module_1_back_end`, Python 3.15 + RTX 3050 GPU).

## Goal
Reliably summon the robot to drive **65 cm in front of a specific user** and stay stopped there until the 30-second idle countdown finishes (then return and resume the multi-point loop), **without** false-triggering on people walking past or talking casually.

## Approaches Considered
1. **PC GPU Vision + Reeman LiDAR** — Offload raised-arm detection from the Android 6.0 tablet to the PC backend reading `:8090/video_feed`, paired with Reeman 2D LiDAR for exact distance.
2. **Voice Wake-Word + Reeman LiDAR** — Trigger only when someone says a wake phrase (*"hey robot"*, *"come here"*, *"help me"*), then use 2D LiDAR to locate and stop 65 cm in front of them.
3. **Combined Option 1 + Option 2 (Chosen)** — Either an intentional raised arm (via PC vision) **or** a wake phrase triggers `/api/v1/robot/summon`, and Reeman 2D LiDAR computes the exact stopping pose in front of the user.

## Architecture & Data Flow

1. **Tablet Camera Auto-Registration (`user` APK → Backend)**
   - When `TabletCameraStreamer` starts on the Android 6.0 chest tablet (`http://<TABLET_IP>:8090/video_feed`), it posts its stream URL to `POST /api/v1/robot/camera/register` so the PC backend automatically knows where to read video without manual IP config.
2. **PC Vision Raised-Arm Watcher (`backend/services/camera_gesture_service.py`)**
   - Reads frames from the tablet's `:8090/video_feed` stream on the PC backend.
   - Detects a high raised arm/hand (via OpenCV/ONNX pose on PC GPU/CPU, ignoring walkers with arms down) and computes `bearing_deg`, calling `summon` internally when held for 2+ frames.
3. **Voice Wake-Word Listener (`MainActivity.kt` in `user` APK)**
   - While in `PATROLLING` watch mode (and NOT during `APPROACHING`/`CHATBOT`/`RETURNING`), listens for specific wake phrases (`"hey robot"`, `"come here"`, `"help me"`, `"excuse me"`).
   - Casual conversation without a wake phrase is ignored. On match, calls `POST /api/v1/robot/summon` with `bearing_deg = 0.0` and `use_lidar = true`.
4. **Reeman 2D LiDAR Exact Person Approach (`robot_motion_service.py` & `robot.py`)**
   - `/api/v1/robot/summon` pauses `reeman_loop_service.pause_for_summon()`.
   - Reads `GET /reeman/laser` (`{"coordinates": [[x, y], ...]}`) and finds the nearest person-like point cluster within `±25°` of `bearing_deg` between `0.6m` and `8.0m`.
   - Computes `(target_x, target_y, target_theta)` stopping `0.65m` in front of that cluster and sends `POST /cmd/nav`.
5. **Hold Still Until Idle Countdown Finishes**
   - `MainActivity.kt` keeps `isInSummonedConversation = true` and runs the 30s `ConversationIdleManager` countdown. The robot stays stopped until the countdown reaches `0` (or the user says *"thank you"*), then calls `POST /api/v1/robot/return` to resume `reeman_loop_service`.
