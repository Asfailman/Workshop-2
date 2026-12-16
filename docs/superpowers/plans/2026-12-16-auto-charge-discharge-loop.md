# Auto-Charge (< 20%) & Auto-Discharge/Resume (>= 80%) Loop Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** Automatically send the Reeman robot to `charging_pile` (`type: 1`) when battery drops below `20%` during a repeating loop, wait while charging, and automatically leave the charger (`POST /cmd/nav`) to resume the loop at `>= 80%` — plus let Admin relocate `charging_pile` on the map or to the robot's current pose.

---

### Task 1: Backend Auto-Charge (< 20%) & Auto-Resume (>= 80%) in `reeman_loop_service.py` & `robot.py`
- Modify `module_1_back_end/backend/services/reeman_loop_service.py`
- Modify `module_1_back_end/backend/api/v1/robot.py`
- Test: `tests/test_reeman_auto_charge_loop.py`

### Task 2: Fix Charge `type` (`1`=Nav&Dock, `0`=DirectDock) & Relocate `charging_pile` in Admin App
- Modify `app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt`
- Modify `app/src/main/java/com/example/aiguidance_bot/ui/RobotCameraActivity.kt`
- Modify `app/src/main/java/com/example/aiguidance_bot/ui/SlamMapActivity.kt`
- Verify: `.\gradlew.bat testAdminDebugUnitTest assembleAdminDebug`
