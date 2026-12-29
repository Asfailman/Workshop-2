# Splash Eyes & Immediate Stop Design

**Date:** 2026-12-29
**Target branch:** `ai/nlp` (after updating from `main`)
**Size:** Small change (Android UI + robot stop flow)

## Intent & Why
While the robot is patrolling and approaches a user who raised their hand, users need:
1. A friendlier, cuter chest-tablet idle screen using glowing blinking eyes instead of a static icon and small text.
2. An easy-to-read **Coming to you!** screen with a large **STOP** button so the user can halt the robot immediately if it is already close enough, without letting it keep moving or repositioning in front of them.

## Goals
- Replace the patrol/idle splash visuals in `layoutRobotSplash` with an animated eyes-only view (**A: Glowing Blinking Eyes** on `#0B1220`, minimal `"Raise your hand 👋"` hint, subtle `"Chat"` button).
- Redesign the `APPROACHING` state (**1: Happy Eyes + Giant STOP**) with happy arched cyan eyes, large readable `"Coming to you!"` headline, `"Tap STOP if I'm close enough"` subtitle, and a giant full-width red `STOP` button.
- On tapping `STOP`: halt the robot immediately using both direct hardware stop and backend stop, clear any active camera summon state, and transition straight into the chatbot greeting (`"How can I help you?"`) with the normal idle/thank-you return timer.
- Keep `RETURNING` consistent with the new eyes-only visual style (calm blinking eyes + readable status text, no `STOP` button).

## Non-Goals
- No separate "Chat" or "Resume Patrol" buttons after pressing `STOP`.
- No changes to the backend patrol/summon pathfinding or gesture recognition algorithms.
- No third-party animation dependencies (use native Android `Canvas` + `ValueAnimator`).

## Anti-Goals
- Do not wait on a slow backend round-trip before canceling robot motion on hardware.
- Do not allow stale `cameraSummonPollJob` or `summonJob` callbacks to override the UI back to `APPROACHING` after the user taps `STOP`.

## Constraints
- Preserve existing uncommitted work in `module_1_back_end/backend/services/robot_patrol_service.py` on `main` (stash safely before switching branches).
- Keep local `ai/nlp` commit (`56c7ef7`) intact when merging/updating from `main`.
- Must work with the robot plugged in on the existing Android app (`MainActivity.kt`, `activity_main.xml`, `DamanRobotController.kt`).

## Approaches Considered
1. **Dual-stop + custom `RobotEyesView` (Selected):**
   - Native Canvas `RobotEyesView` with `BLINK` (patrol/returning) and `HAPPY` (approaching) expressions.
   - Tapping `btnSplashStop` cancels active summon/poll jobs, triggers `robotController.stop()` (direct Reeman `/cmd/cancel_goal` + stop command) **and** backend `POST /api/v1/robot/stop` + `acknowledgeCameraSummon()` in parallel, and opens chat immediately with greeting.
   - **Why chosen:** Lowest latency to physically stop the robot while ensuring backend polling never restarts or gets stuck in `approaching`.
2. **Backend-only stop (`POST /api/v1/robot/stop`):**
   - Rejected because the extra network hop can make the robot roll further after tapping `STOP`, and fails if the tablet is connected directly to the robot bridge without the backend.

## Decided Design Details
- **New view:** `app/src/main/java/com/example/aiguidance_bot/ui/RobotEyesView.kt`
  - Supports modes: `BLINK` (rounded glowing cyan `#38BDF8` eyes that blink naturally every ~4–5 s) and `HAPPY` (arched smiling cyan eyes).
  - Properly starts/cancels its `ValueAnimator` in `onAttachedToWindow` / `onDetachedFromWindow` and when visibility changes.
- **Layout (`activity_main.xml`):**
  - Update `layoutRobotSplash` background to `#0B1220`.
  - Replace `ivSplashBot` with `RobotEyesView` (`id/robotEyesView`).
  - Keep `tvSplashTitle`, `tvSplashSubtitle`, `pbSplash`, and `btnSplashOpenChat` (styled subtly as `"Chat"` in `PATROLLING`).
  - Add large full-width red `btnSplashStop` (`STOP`, min height ~68–72 dp, bold `22sp` text, `#EF4444` background, rounded corners) visible **only** in `APPROACHING`.
- **State & stop logic (`MainActivity.kt` & `DamanRobotController.kt`):**
  - Track `summonApproachJob: Job?` in `MainActivity.kt` for the on-device `handleHandSummon` coroutine so tapping `STOP` cancels it immediately.
  - Add `stopBackendRobot(): Result<JSONObject>` to `DamanRobotController.kt` calling `POST /api/v1/robot/stop` (or reuse `stopBackendPatrol` if preferred; `POST /api/v1/robot/stop` is preferred because it also sends Reeman speed `0,0` and cancels nav).
  - Extract a small `enterSummonedChat()` helper used by arrival and `STOP` to avoid duplicating greeting/timer setup.
  - On `btnSplashStop` click:
    1. Immediately cancel `cameraSummonPollJob` and `summonApproachJob`, stop splash speech, and guard against double taps.
    2. Immediately switch UI to chatbot (`updateRobotSplash(RobotScreenState.CHATBOT)`), call `enterSummonedChat()` (shows `"👋 Hello! How can I help you?"`, speaks greeting, focuses input, starts idle return timer).
    3. Fire-and-forget in `lifecycleScope` (with non-blocking error toast/log only if unreachable): `robotController.stop()`, `robotController.stopBackendRobot()`, and `robotController.acknowledgeCameraSummon()`.
- **Unit tests:** Add a lightweight unit/state check where practical and verify Gradle compiles cleanly (plus install/test on the connected robot if the user wants).

## Left to the Builder
- Exact eye dimensions, blink timing, glow radius, and text spacing inside `layoutRobotSplash` so it looks crisp on the robot's chest tablet.
- Whether `btnSplashStop` uses a subtle pulse animation during `APPROACHING`.
