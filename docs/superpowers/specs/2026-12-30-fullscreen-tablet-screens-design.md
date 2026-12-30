# Full-Screen Robot Tablet Screens Design

**Date:** 2026-12-30
**Size:** Project-sized small feature (Android chest tablet UI + backend status/stop refinement)

## Intent & Why
When the robot patrols, approaches a user who raised their hand, returns to its charger, or runs a speaking tour triggered from the admin device, the robot's chest tablet should display clear, full-screen animated feedback that visitors and operators can read from a distance.

Previously:
- `layoutRobotSplash` started below `cardGestureWatch` and `headerLayout`, so it was not truly full-screen and `RobotEyesView` was small (`240dp × 120dp`).
- The `"Coming to you!"` overlay closed before the robot physically stopped because the backend flipped `summon_state` to `"arrived"` as soon as the robot entered a `0.45m` radius (or hit the `25s` timeout).
- There was no dedicated full-screen charging/sleep animation with voice and repeating beep when returning to the charger.
- There was no dedicated full-screen speaking screen displaying live spoken text when the admin taps **Start Speak**.

## Goals
1. **True full-screen animations** for moving on path, approaching a user, returning to charger, and speaking tour:
   - Constrain `layoutRobotSplash` to `parent` on all four sides with elevation above `headerLayout` and `cardGestureWatch`.
   - Hide Android system bars (immersive sticky mode) while any full-screen overlay state is active.
   - Scale `RobotEyesView` responsively to fill ~60% of tablet width so expressions are large and expressive.
2. **Fix `"Coming to you!"` turning off too early:**
   - Update `_monitor_camera_summon_arrival` in `module_1_back_end/backend/api/v1/robot.py` so `summon_state` only becomes `"arrived"` when the robot is both within the arrival radius **and** actually stopped (near-zero speed / navigation goal reached or idle), rather than closing while still moving.
   - Keep the giant red `STOP` button immediate and responsive (dual-stop on hardware + backend).
3. **New `"Come back to charger"` full-screen state (`CHARGING`):**
   - Triggered from the admin device via `POST /api/v1/robot/charge`, which marks `returning_to_charge = true` on the backend.
   - Chest tablet polls the backend status, immediately shows full-screen sleepy amber eyes with floating `Zzz`, title `"Come to sleep"`, subtitle `"Returning to charger..."`, and a visual beep indicator.
   - Tablet speaks `"Come to sleep"` once on entering `CHARGING`, and plays a repeating beep using Android `ToneGenerator` (~1.2s interval) until docking completes (`chargeFlag != 0`) or the action is cancelled/stopped.
4. **New full-screen `"Speaking"` screen (`SPEAKING`):**
   - Triggered automatically on the chest tablet when the admin starts the speaking tour (`mode == "speaking"` in `/api/v1/robot/reeman/loop/status`).
   - Shows blinking eyes + `"Speaking Tour"` / `"Heading to the next info point..."` while walking between points.
   - When a `SpeakingEvent` arrives, switches to animated speaking eyes + glowing audio waveform bars + a large centered live text card showing the current stop label and spoken text.
   - Automatically closes back to the normal screen when the speaking tour stops.

## Non-Goals
- No WebSocket push channel (reuse existing HTTP polling).
- No changes to patrol pathfinding, gesture recognition, or speaking tour editing UI on the admin device.
- No bundled audio `.mp3`/`.wav` assets for the charging beep (use Android `ToneGenerator`).

## Anti-Goals
- Do not close `"Coming to you!"` while the robot is still rolling toward the user.
- Do not leave `ToneGenerator` beeping after the robot docks, after the admin cancels, or when `MainActivity` is paused/destroyed.
- Do not block or delay the physical `STOP` button behind a network round-trip.

## Constraints
- Admin triggers actions (**Start Speak**, **Return to Charger**) on a separate admin device; the robot's chest tablet must react automatically via backend state polling.
- Build on existing Android views/patterns: `RobotEyesView.kt`, `MainActivity.kt`, `activity_main.xml`, `DamanRobotController.kt`, and `ReemanMapModels.kt`.
- Mockup approved in Chrome visual companion (`tablet-screens.html`).

## Approaches Considered
1. **Approach A (Selected): Extend existing `layoutRobotSplash` + backend polling**
   - Make `layoutRobotSplash` full-screen with responsive `RobotEyesView`.
   - Extend `RobotScreenState` with `CHARGING` and `SPEAKING`, and extend `RobotEyesView.Expression` with `SLEEPY` and `SPEAKING`.
   - Reuse `reeman/loop/status` polling in `MainActivity.kt` for `SPEAKING`, and add a lightweight `returning_to_charge` state polled from backend status (cleared on `chargeFlag != 0` or stop/cancel).
   - **Why chosen:** Smallest, cleanest change that fits the existing admin-to-tablet architecture with zero new transport protocols; ~0.8s polling latency is imperceptible for robot movement/docking.
2. **Approach B: New WebSocket push channel**
   - Rejected because it adds a new backend WS route, Android OkHttp WS client, and reconnect logic for negligible (~0.5s) latency gain.

## Design Details (Approved)
- **Backend (`module_1_back_end/backend/api/v1/robot.py` & patrol/charge status):**
  - `_monitor_camera_summon_arrival`: check both arrival distance and stopped state (low/zero velocity or Reeman nav finished/idle) before setting `summon_state = "arrived"`. Extend or guard timeout behavior so it does not falsely claim `"arrived"` while still actively navigating.
  - Track `returning_to_charge` flag (set `True` on `POST /api/v1/robot/charge`, cleared on `POST /api/v1/robot/stop`, nav cancel, or when Reeman battery reports `chargeFlag != 0`). Expose `returning_to_charge` and `charge_flag` in a polled status response (e.g., `/api/v1/robot/reeman/loop/status` or `/api/v1/robot/camera_watch/status` so Android avoids adding a heavy extra poll).
- **Android UI (`activity_main.xml` & `RobotEyesView.kt`):**
  - Constrain `layoutRobotSplash` to `parent` (`top/bottom/start/end = parent`, higher elevation `24dp`).
  - Add `SLEEPY` (warm amber `#FBBF24` arched closed eyes with gentle breathing + floating `Zzz`) and `SPEAKING` (pulsing cyan eyes) expressions to `RobotEyesView.kt`.
  - Add lightweight speaking waveform view/bars, speech text card (`cardSplashSpeech`, `tvSplashSpeechLabel`, `tvSplashSpeechText`), and charging beep indicator pill (`tvSplashBeepStatus`) inside `layoutRobotSplash` (shown only in their respective states).
- **Android Logic (`MainActivity.kt` & `DamanRobotController.kt`):**
  - Extend `RobotScreenState`: `CHATBOT`, `PATROLLING`, `APPROACHING`, `RETURNING`, `CHARGING`, `SPEAKING`.
  - Add helper to enter/exit immersive sticky system bars when `layoutRobotSplash` is visible/hidden.
  - On `CHARGING`: speak `"Come to sleep"` once, start a coroutine using `ToneGenerator` (`TONE_PROP_BEEP`, ~1.2s interval) stopped cleanly on exit/`onPause`/`onDestroy`.
  - On `SPEAKING`: enter full-screen as soon as `loopJson` reports running `mode == "speaking"`. Show `"Walking to next info point..."` until a `SpeakingEvent` arrives, then show the speech card with `event.label` and `event.speechText`. Exit full-screen when `mode != "speaking"` or loop is no longer running.
- **Verification / Testing:**
  - Unit tests for backend `_monitor_camera_summon_arrival` stop-check logic and `returning_to_charge` state transitions.
  - Android unit tests for `RobotScreenState`/overlay mapping helpers if extracted, plus Gradle compile verification.

## Left to the Builder
- Exact dp/sp sizing, waveform bar animation timings, and `ToneGenerator` stream/volume (`STREAM_NOTIFICATION` or `STREAM_MUSIC`) so the beep is audible without being harsh.
- Exact field placement of `returning_to_charge` and `charge_flag` inside the existing polled status JSON to minimize redundant network calls.
