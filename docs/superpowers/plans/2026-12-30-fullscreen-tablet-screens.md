# Full-Screen Robot Tablet Screens Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make robot chest-tablet animations truly full-screen, fix `"Coming to you!"` closing before the robot stops, add a full-screen `"Come to sleep"` charging screen with repeating beep until docked, and add a full-screen `"Speaking Tour"` screen with live spoken text when triggered from the admin device.

**Architecture:** Reuse the existing `layoutRobotSplash` overlay in `MainActivity.kt` and existing HTTP polling (`/api/v1/robot/reeman/loop/status` and `/api/v1/robot/camera_watch/status`). Add backend `returning_to_charge` + `charge_flag` fields into the existing `/reeman/loop/status` payload so the chest tablet needs no extra polling loop, and refine `_monitor_camera_summon_arrival` to check both `movebase_status` and pose stability before reporting `"arrived"`.

**Tech Stack:** Python / FastAPI (`module_1_back_end`), Kotlin / Android (`app`), JUnit 4, pytest, Android `ToneGenerator`, Android `Canvas` + `ValueAnimator`.

**Spec:** [2026-12-30-fullscreen-tablet-screens-design.md](../specs/2026-12-30-fullscreen-tablet-screens-design.md)

## Global Constraints
- Admin triggers actions (**Start Speak**, **Return to Charger**) from the admin device; the robot's chest tablet reacts via backend HTTP polling (no WebSocket push).
- No bundled `.mp3`/`.wav` assets for the charging beep; use Android `ToneGenerator`.
- Do not delay or block the giant red `STOP` button on a backend round-trip.
- Do not leave `ToneGenerator` beeping after docking, cancel/stop, `onPause`, or `onDestroy`.
- Reuse `layoutRobotSplash` and `RobotEyesView` with no new third-party animation dependencies.

## Review Focus
1. **Robot enters `0.45m` goal radius while still rolling:** `_monitor_camera_summon_arrival` must wait until `move_base` is no longer active (`status not in (0, 1)`) or pose stops moving before setting `summon_state = "arrived"`.
2. **Backend unreachable during `CHARGING`:** `ToneGenerator` beep loop must stop cleanly if the admin stops/cancels, if `onPause`/`onDestroy` fires, or if `charge_flag != 0` is reported.
3. **`POST /api/v1/robot/charge` followed by `POST /api/v1/robot/stop` or `POST /api/v1/robot/nav/cancel`:** `returning_to_charge` must clear immediately so the tablet does not get stuck on the sleep/beep screen.
4. **Admin starts Speaking Tour before the robot reaches the first info point:** tablet must immediately show full-screen `SPEAKING` (walking view) and switch to the live spoken text card once a `SpeakingEvent` arrives.
5. **Reeman base status unavailable (`None`) during charging poll:** backend must keep `returning_to_charge = True` instead of falsely marking docking complete.

---

### Task 1: Backend Stop Verification & `returning_to_charge` Status

**Files:**
- Modify: `module_1_back_end/backend/api/v1/robot.py:126-160, 574-595, 1240-1270`
- Test: `tests/test_tablet_screen_states.py`

**Interfaces:**
- Produces:
  - `_returning_to_charge: bool` module state (thread-safe via `_charge_state_lock`) with helpers:
    - `set_returning_to_charge(active: bool) -> None`
    - `get_charge_screen_status() -> dict` returning `{"returning_to_charge": bool, "charge_flag": int}`
  - `GET /api/v1/robot/reeman/loop/status` includes `"returning_to_charge": bool` and `"charge_flag": int` alongside existing fields.
  - `POST /api/v1/robot/charge` calls `set_returning_to_charge(True)`.
  - `POST /api/v1/robot/stop` and `POST /api/v1/robot/nav/cancel` call `set_returning_to_charge(False)`.
  - `_monitor_camera_summon_arrival(...)` checks `robot_motion_service.get_reeman_movebase_status()` (`status not in (0, 1)`) and/or pose movement (`delta < 0.03m` over consecutive polls) before setting `summon_state = "arrived"`.

- [ ] **Step 1: Write failing unit tests in `tests/test_tablet_screen_states.py`**
  - Test `test_summon_arrival_waits_until_stopped`: stub `get_reeman_pose` to return coordinates inside `0.45m` radius while `get_reeman_movebase_status` returns `{"status": 1}` (active) for 2 polls, then `{"status": 3}` (reached); assert `set_summon_state("arrived")` is NOT called while `status == 1`, and IS called once `status == 3`.
  - Test `test_returning_to_charge_clears_when_docked`: set `set_returning_to_charge(True)`, stub `get_reeman_base_status` to return `{"chargeFlag": 1}`; assert `get_charge_screen_status()` returns `{"returning_to_charge": False, "charge_flag": 1}`.
  - Test `test_returning_to_charge_stays_true_when_base_status_none`: set `set_returning_to_charge(True)`, stub `get_reeman_base_status` to return `None`; assert `get_charge_screen_status()` returns `{"returning_to_charge": True, "charge_flag": 0}`.
  - Test `test_stop_and_cancel_clear_returning_to_charge`: verify `set_returning_to_charge(False)` resets state cleanly.

- [ ] **Step 2: Run pytest to confirm failure**
  Run: `pytest tests/test_tablet_screen_states.py -v`
  Expected: FAIL (missing helpers / old arrival logic).

- [ ] **Step 3: Implement helpers and endpoint updates in `module_1_back_end/backend/api/v1/robot.py`**
  - Add `_charge_state_lock = threading.Lock()`, `_returning_to_charge = False`, `set_returning_to_charge(active: bool)`, and `get_charge_screen_status() -> Dict[str, Any]`.
  - Call `set_returning_to_charge(True)` in `return_robot_to_charge` (`POST /charge`).
  - Call `set_returning_to_charge(False)` in `stop_robot` (`POST /stop`) and `cancel_reeman_navigation` (`POST /nav/cancel`).
  - Merge `get_charge_screen_status()` into the dict returned by `get_reeman_waypoint_loop_status` (`GET /reeman/loop/status`).
  - In `_monitor_camera_summon_arrival`, require `is_stopped` (either `mb_status is not None and mb_status not in (0, 1)` OR consecutive pose delta `< 0.03m` for 2 consecutive polls when `mb_status` is unavailable) in addition to `dist <= arrival_radius_m` before transitioning to `"arrived"`.

- [ ] **Step 4: Run pytest to confirm tests pass**
  Run: `pytest tests/test_tablet_screen_states.py -v`
  Expected: PASS.

- [ ] **Step 5: Commit**
  `git add module_1_back_end/backend/api/v1/robot.py tests/test_tablet_screen_states.py && git commit -m "feat(backend): add charge screen state and wait for robot stop on summon"`

---

### Task 2: Android Full-Screen Splash Layout & `RobotEyesView` Expressions

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/ui/RobotEyesView.kt`
- Modify: `app/src/main/res/layout/activity_main.xml:735-817`

**Interfaces:**
- Produces:
  - `RobotEyesView.Expression` enum values: `BLINK`, `HAPPY`, `SLEEPY`, `SPEAKING`
  - New view IDs inside `layoutRobotSplash` in `activity_main.xml`:
    - `tvSplashZzz` (`TextView`, visible only in `CHARGING`)
    - `tvSplashBeepStatus` (`TextView` pill: `"Beep sound repeating until docked"`, visible only in `CHARGING`)
    - `layoutSplashWaveform` (`LinearLayout` containing animated bars, visible only in `SPEAKING` when talking)
    - `cardSplashSpeech` (`MaterialCardView` with `tvSplashSpeechLabel` and `tvSplashSpeechText`, visible only in `SPEAKING` when talking)
  - `layoutRobotSplash` constrained to `parent` (`top`, `bottom`, `start`, `end`) with `android:elevation="24dp"`.
  - `robotEyesView` sized responsively (e.g., `layout_width="0dp"`, `app:layout_constraintWidth_percent="0.62"`, or weighted/match-parent with `maxHeight` inside `LinearLayout` using generous dimensions such as `420dp` width / `200dp` height weighted for landscape tablet).

- [ ] **Step 1: Extend `RobotEyesView.kt` with `SLEEPY` and `SPEAKING` expressions**
  - Add `SLEEPY` (amber `#FBBF24` curved closed eyes with gentle breathing pulse via `ValueAnimator`, soft amber glow `#33FBBF24`).
  - Add `SPEAKING` (cyan `#38BDF8` rounded eyes with subtle rhythmic vertical scale pulse).
  - Ensure `updateAnimatorState()` runs the animator for `BLINK`, `SLEEPY`, and `SPEAKING`, and cancels cleanly in `onDetachedFromWindow()` / visibility change.

- [ ] **Step 2: Update `layoutRobotSplash` in `activity_main.xml`**
  - Change top constraint from `app:layout_constraintTop_toBottomOf="@id/cardGestureWatch"` to `app:layout_constraintTop_toTopOf="parent"`, and raise `android:elevation="24dp"`.
  - Make `robotEyesView` significantly larger (`layout_width="match_parent"`, `layout_height="0dp"`, `layout_weight="1"` capped nicely with `minHeight="140dp"` / generous side margins, or `layout_width="420dp"` / `layout_height="190dp"` centered cleanly).
  - Add `tvSplashZzz`, `tvSplashBeepStatus`, `layoutSplashWaveform`, and `cardSplashSpeech` (`tvSplashSpeechLabel`, `tvSplashSpeechText`), all defaulting to `android:visibility="gone"`.

- [ ] **Step 3: Compile check**
  Run: `.\gradlew.bat :app:compileUserDebugKotlin`
  Expected: BUILD SUCCESSFUL.

- [ ] **Step 4: Commit**
  `git add app/src/main/java/com/example/aiguidance_bot/ui/RobotEyesView.kt app/src/main/res/layout/activity_main.xml && git commit -m "feat(android): make robot splash full-screen and add sleepy/speaking eyes"`

---

### Task 3: Pure State-Mapping Helper for Tablet Screen States

**Files:**
- Create: `app/src/main/java/com/example/aiguidance_bot/ui/RobotScreenStateHelper.kt`
- Create: `app/src/test/java/com/example/aiguidance_bot/ui/RobotScreenStateHelperTest.kt`

**Interfaces:**
- Produces:
  - `enum class RobotScreenState { CHATBOT, PATROLLING, APPROACHING, RETURNING, CHARGING, SPEAKING }`
  - `data class LoopScreenSnapshot(val running: Boolean, val mode: String, val returningToCharge: Boolean, val chargeFlag: Int)`
  - `fun resolveOverlayStateFromLoop(snapshot: LoopScreenSnapshot, currentState: RobotScreenState, isInSummonedConversation: Boolean): RobotScreenState?`
    - Priority:
      1. If `snapshot.returningToCharge && snapshot.chargeFlag == 0` -> `CHARGING`
      2. Else if `snapshot.running && snapshot.mode == "speaking"` -> `SPEAKING` (unless `isInSummonedConversation`)
      3. Else if `currentState == CHARGING` (docked or cancelled) -> `PATROLLING` or `CHATBOT` (return `CHATBOT` if `!snapshot.running`, or `null` when no change needed).
      4. Else if `currentState == SPEAKING` (tour stopped) -> `CHATBOT`.
  - `fun parseLoopScreenSnapshot(json: JSONObject): LoopScreenSnapshot`

- [ ] **Step 1: Write failing unit tests in `RobotScreenStateHelperTest.kt`**
  - Test `returningToCharge=true, chargeFlag=0` -> `CHARGING`.
  - Test `returningToCharge=true, chargeFlag=1` while currently `CHARGING` -> exits `CHARGING` (`CHATBOT`).
  - Test `running=true, mode="speaking"` -> `SPEAKING`.
  - Test `running=false` while currently `SPEAKING` -> exits `SPEAKING` (`CHATBOT`).
  - Test `isInSummonedConversation=true` with `mode="speaking"` -> does not override chat.

- [ ] **Step 2: Run unit tests to verify failure**
  Run: `.\gradlew.bat :app:testUserDebugUnitTest --tests "com.example.aiguidance_bot.ui.RobotScreenStateHelperTest"`
  Expected: FAIL (class not found).

- [ ] **Step 3: Implement `RobotScreenStateHelper.kt`**
  - Pure Kotlin with zero Android UI dependencies so JUnit tests run fast.

- [ ] **Step 4: Run unit tests to verify pass**
  Run: `.\gradlew.bat :app:testUserDebugUnitTest --tests "com.example.aiguidance_bot.ui.RobotScreenStateHelperTest"`
  Expected: PASS.

- [ ] **Step 5: Commit**
  `git add app/src/main/java/com/example/aiguidance_bot/ui/RobotScreenStateHelper.kt app/src/test/java/com/example/aiguidance_bot/ui/RobotScreenStateHelperTest.kt && git commit -m "feat(android): add RobotScreenStateHelper for charging and speaking transitions"`

---

### Task 4: Wire `MainActivity.kt` (Immersive Mode, `CHARGING` Voice & Beep, `SPEAKING` Live Text)

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/MainActivity.kt`

**Interfaces:**
- Consumes: `RobotScreenState`, `LoopScreenSnapshot`, `resolveOverlayStateFromLoop`, `parseLoopScreenSnapshot` (Task 3); `RobotEyesView.Expression.{BLINK,HAPPY,SLEEPY,SPEAKING}` and new view IDs (Task 2); `returning_to_charge` and `charge_flag` from `/reeman/loop/status` (Task 1).

- [ ] **Step 1: Wire view bindings & state tracking in `MainActivity.kt`**
  - Bind `tvSplashZzz`, `tvSplashBeepStatus`, `layoutSplashWaveform`, `cardSplashSpeech`, `tvSplashSpeechLabel`, `tvSplashSpeechText`.
  - Track `currentScreenState: RobotScreenState`, `chargeBeepJob: Job?`, `chargeToneGenerator: ToneGenerator?`, `hasSpokenChargePrompt: Boolean`, `activeSpeakingEvent: SpeakingEvent?`, and `waveformAnimator: ValueAnimator?`.
  - Replace local `private enum class RobotScreenState` with the shared enum from `RobotScreenStateHelper.kt`.

- [ ] **Step 2: Add immersive sticky full-screen helper**
  - `setSplashImmersiveMode(enabled: Boolean)` using `WindowInsetsControllerCompat` (`BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE`, hide/show `systemBars()`).
  - Call `setSplashImmersiveMode(true)` for every overlay state (`PATROLLING`, `APPROACHING`, `RETURNING`, `CHARGING`, `SPEAKING`), and `false` for `CHATBOT`.

- [ ] **Step 3: Implement `CHARGING` beep loop & `"Come to sleep"` speech**
  - On entering `CHARGING`: speak `"Come to sleep"` once (guarded by `hasSpokenChargePrompt`), start `chargeBeepJob` looping every `1200L` ms calling `chargeToneGenerator?.startTone(ToneGenerator.TONE_PROP_BEEP, 180)`.
  - Create helper `stopChargeBeep()` that cancels `chargeBeepJob`, releases `chargeToneGenerator`, resets `hasSpokenChargePrompt = false`, and call it whenever leaving `CHARGING`, in `onPause()`, and in `onDestroy()`.

- [ ] **Step 4: Implement `SPEAKING` live text & waveform animation**
  - Update `speakingTourPollJob` (every `800L` ms):
    - Parse `LoopScreenSnapshot` via `parseLoopScreenSnapshot(loopJson)`.
    - Call `resolveOverlayStateFromLoop(...)` and transition via `updateRobotSplash(nextState)`.
    - When a `SpeakingEvent` arrives while `mode == "speaking"`, store `activeSpeakingEvent`, update `tvSplashSpeechLabel` (`"Speaking • ${event.label}"`) and `tvSplashSpeechText` (`event.speechText`), show `layoutSplashWaveform` and `cardSplashSpeech`, and switch `robotEyesView.expression = RobotEyesView.Expression.SPEAKING`.
    - When leaving `SPEAKING`, clear `activeSpeakingEvent` and stop waveform animation.

- [ ] **Step 5: Compile & run Android unit tests**
  Run: `.\gradlew.bat :app:testUserDebugUnitTest`
  Expected: BUILD SUCCESSFUL, all tests pass.

- [ ] **Step 6: Commit**
  `git add app/src/main/java/com/example/aiguidance_bot/MainActivity.kt && git commit -m "feat(android): add full-screen immersive charging beep and speaking text screens"`

---

### Task 5: End-to-End Verification

- [ ] **Step 1: Run backend pytest suite**
  Run: `pytest tests/test_tablet_screen_states.py -v`
  Expected: PASS.
- [ ] **Step 2: Run Android unit test & compile both flavors**
  Run: `.\gradlew.bat :app:testUserDebugUnitTest :app:compileAdminDebugKotlin`
  Expected: BUILD SUCCESSFUL.
- [ ] **Step 3: Note manual hardware checklist for the robot**
  - Confirm `PATROLLING` / `APPROACHING` fill the entire tablet screen (no top bar or camera card).
  - Confirm `"Coming to you!"` stays visible until the robot physically stops.
  - Tap **Return to Charger** on admin device → verify chest tablet shows sleepy amber eyes + `Zzz`, speaks `"Come to sleep"`, and beeps until docked (`chargeFlag != 0`).
  - Tap **Start Speak** on admin device → verify chest tablet goes full-screen immediately and displays each stop's spoken text live.
