# Dynamic-LiDAR + Camera-Strip Fusion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** Subtract static map walls from live `/reeman/laser` scans to isolate dynamic human obstacles, project each person onto a vertical strip of the tablet's `:8090/video_feed` camera stream, and lock onto the exact `(x, y)` of the person raising/waving their hand while keeping the loop moving until summoned.

**Spec:** [2026-12-16-dynamic-lidar-camera-fusion-design.md](file:///c:/UTeM/Workshop-2/docs/superpowers/specs/2026-12-16-dynamic-lidar-camera-fusion-design.md)

---

### Task 1: `LidarDynamicClusterer` (Static Wall Subtraction + Human Candidate Clustering)
- Create `module_1_back_end/backend/services/lidar_dynamic_clusterer.py`
- Test: `tests/test_lidar_dynamic_clusterer.py`

### Task 2: Camera-Strip (ROI) Fusion in `CameraGestureService` & `robot.py`
- Modify `module_1_back_end/backend/services/camera_gesture_service.py`
- Modify `module_1_back_end/backend/api/v1/robot.py`
- Test: `tests/test_camera_lidar_fusion.py`
