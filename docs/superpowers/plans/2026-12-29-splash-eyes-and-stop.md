# Splash Eyes & Immediate Stop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Redesign the robot splash overlay with cute animated blinking cyan eyes, add a large readable `APPROACHING` state with a giant red `STOP` button, and make tapping `STOP` immediately halt the robot (direct + backend + clear summon state) and open the chatbot greeting on branch `ai/nlp`.

**Architecture:** Sync branch `ai/nlp` with `main` first while stashing the uncommitted edit in `robot_patrol_service.py`. Add a lightweight Canvas-based `RobotEyesView` for `BLINK`/`HAPPY` expressions, add `stopBackendRobot()` to `DamanRobotController`, update `layoutRobotSplash` in `activity_main.xml`, and wire immediate dual-stop + `enterSummonedChat()` in `MainActivity.kt`.

**Tech Stack:** Kotlin, Android Views/Canvas (`ValueAnimator`), Coroutines, JUnit4, Gradle, Git.

**Spec:** `docs/superpowers/specs/2026-12-29-splash-eyes-and-stop-design.md`

## Global Constraints
- Target branch: `ai/nlp` after pulling/merging the latest `main`, keeping local `ai/nlp` commit `56c7ef7` intact.
- Preserve existing uncommitted changes in `module_1_back_end/backend/services/robot_patrol_service.py` on `main` (stash safely before switching branches).
- No third-party animation dependencies — use native Android `Canvas` + `ValueAnimator`.
- Do not add separate "Chat" or "Resume Patrol" buttons after tapping `STOP`.
- Tapping `STOP` must send both direct hardware stop and backend stop without blocking the UI transition into the chatbot greeting.
- Keep `RETURNING` consistent with the new eyes-only visual style (no `STOP` button).

## Review Focus
1. Double-tapping `STOP` during `APPROACHING` should trigger the stop + chat transition only once (no duplicate greetings or timers).
2. A slow or unreachable backend should not prevent direct `robotController.stop()` from firing or keep the user stuck on the `APPROACHING` screen.
3. A late-arriving `summonApproachJob` or `cameraSummonPollJob` response after `STOP` must not switch the UI back to `APPROACHING` or append a second greeting.
4. `RobotEyesView` animator must pause/cancel when detached or `GONE`/`INVISIBLE` so it does not leak or keep drawing in the background.
5. Returning from `PATROLLING` / `APPROACHING` / `RETURNING` must keep `btnSplashStop` hidden except in `APPROACHING`.

---

### Task 1: Sync `ai/nlp` with `main` safely

**Files:**
- Preserve: `module_1_back_end/backend/services/robot_patrol_service.py` (stash on `main`)
- Branch: `ai/nlp`

- [ ] **Step 1: Stash uncommitted changes on `main` and fetch latest `origin`**

Run: `git stash push -m "wip: robot_patrol_service obstacle fields" -- module_1_back_end/backend/services/robot_patrol_service.py; git fetch origin`
Expected: Working tree clean; `origin/main` fetched.

- [ ] **Step 2: Pull `main` and switch to `ai/nlp`, merging `main`**

Run: `git pull --ff-only origin main; git checkout ai/nlp; git merge --no-edit main`
Expected: `ai/nlp` contains both commit `56c7ef7` and the latest `main` commits with no unresolved conflicts (if conflicts appear, resolve and report before continuing).

- [ ] **Step 3: Verify branch state and stash intact**

Run: `git status -sb; git log -n 5 --oneline; git stash list`
Expected: On `ai/nlp`, clean working tree, stash entry present.

---

### Task 2: Add `stopBackendRobot()` to `DamanRobotController`

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt:1177-1180`
- Test: `app/src/test/java/com/example/aiguidance_bot/telemetry/DamanRobotControllerTest.kt`

**Interfaces:**
- Produces: `suspend fun stopBackendRobot(): Result<JSONObject>` calling `POST /api/v1/robot/stop` via `postBackendJson("stop", JSONObject())`.

- [ ] **Step 1: Write the failing unit test**

Add `stopBackendRobot_postsToBackendStopEndpoint()` to `DamanRobotControllerTest.kt` using the existing `ServerSocket` pattern: point `backendBaseUrl` at `http://127.0.0.1:${server.localPort}`, call `controller.stopBackendRobot()`, and assert `res.isSuccess` and `hitPaths == listOf("/api/v1/robot/stop")`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\gradlew.bat :app:testDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.DamanRobotControllerTest"`
Expected: Compilation failure (`Unresolved reference: stopBackendRobot`).

- [ ] **Step 3: Implement `stopBackendRobot()` in `DamanRobotController.kt`**

Add right after `stopBackendPatrol()`:
```kotlin
suspend fun stopBackendRobot(): Result<JSONObject> =
    postBackendJson("stop", JSONObject())
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\gradlew.bat :app:testDebugUnitTest --tests "com.example.aiguidance_bot.telemetry.DamanRobotControllerTest"`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/telemetry/DamanRobotController.kt app/src/test/java/com/example/aiguidance_bot/telemetry/DamanRobotControllerTest.kt
git commit -m "feat(android): add stopBackendRobot helper"
```

---

### Task 3: Create animated `RobotEyesView`

**Files:**
- Create: `app/src/main/java/com/example/aiguidance_bot/ui/RobotEyesView.kt`

**Interfaces:**
- Produces: `class RobotEyesView @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null, defStyleAttr: Int = 0) : View(context, attrs, defStyleAttr)`
- Produces: `enum class Expression { BLINK, HAPPY }`
- Produces: `var expression: Expression` (updates drawn eyes and invalidates; restarts/stops animator cleanly)

- [ ] **Step 1: Implement `RobotEyesView.kt`**

Draw two symmetric glowing cyan (`#38BDF8`) eyes centered horizontally/vertically:
- `Expression.BLINK`: rounded vertical rectangles whose height smoothly scales down to ~10% and back using a repeating `ValueAnimator` (brief blink every ~4.5 s).
- `Expression.HAPPY`: upward-curving thick cyan arches (`drawArc`, round stroke caps).
- Respect lifecycle: start animator only when attached AND `visibility == VISIBLE`; cancel in `onDetachedFromWindow()` and `onVisibilityChanged()`.

- [ ] **Step 2: Compile check**

Run: `.\gradlew.bat :app:compileDebugKotlin`
Expected: BUILD SUCCESSFUL.

- [ ] **Step 3: Commit**

```bash
git add app/src/main/java/com/example/aiguidance_bot/ui/RobotEyesView.kt
git commit -m "feat(android): add animated RobotEyesView for splash overlay"
```

---

### Task 4: Update `activity_main.xml` and `MainActivity.kt` with eyes splash & giant `STOP` button

**Files:**
- Modify: `app/src/main/res/layout/activity_main.xml:735-803`
- Modify: `app/src/main/java/com/example/aiguidance_bot/MainActivity.kt`

**Interfaces:**
- Consumes: `RobotEyesView`, `RobotEyesView.Expression` (Task 3), `DamanRobotController.stopBackendRobot()` (Task 2).

- [ ] **Step 1: Update `layoutRobotSplash` in `activity_main.xml`**
  - Background `#0B1220`.
  - Replace `ivSplashBot` with `com.example.aiguidance_bot.ui.RobotEyesView` (`@+id/robotEyesView`, e.g., `240dp` × `120dp`).
  - Make `tvSplashTitle` large and easy to read (`34sp` bold in `APPROACHING`, `#38BDF8`), `tvSplashSubtitle` clear (`18sp`, `#CBD5E1`).
  - Style `btnSplashOpenChat` subtly (`"Chat"`).
  - Add giant full-width red `Button` `@+id/btnSplashStop` (`minHeight="72dp"`, `text="STOP"`, `textSize="22sp"`, `textStyle="bold"`, `#FFFFFF` text, `#EF4444` tint, `visibility="gone"`).

- [ ] **Step 2: Wire `robotEyesView`, `btnSplashStop`, `summonApproachJob`, and `enterSummonedChat()` in `MainActivity.kt`**
  - Add fields: `private lateinit var robotEyesView: RobotEyesView`, `private lateinit var btnSplashStop: Button`, `private var summonApproachJob: Job? = null`.
  - Bind views in `onCreate()` and set `btnSplashStop.setOnClickListener { handleUserStopDuringApproach() }`.
  - Update `updateRobotSplash(state)`:
    - `CHATBOT`: stop splash speech, `layoutRobotSplash.visibility = View.GONE`, `btnSplashStop.visibility = View.GONE`.
    - `PATROLLING`: `robotEyesView.expression = RobotEyesView.Expression.BLINK`, hide `tvSplashTitle` (or minimal), `tvSplashSubtitle.text = "Raise your hand 👋"`, `pbSplash.visibility = View.GONE`, `btnSplashOpenChat.visibility = View.VISIBLE` (`"Chat"`), `btnSplashStop.visibility = View.GONE`, start splash welcome loop.
    - `APPROACHING`: stop splash speech, `robotEyesView.expression = RobotEyesView.Expression.HAPPY`, `tvSplashTitle.text = "Coming to you!"` (`34sp`), `tvSplashSubtitle.text = "Tap STOP if I'm close enough"`, `pbSplash.visibility = View.GONE`, `btnSplashOpenChat.visibility = View.GONE`, `btnSplashStop.visibility = View.VISIBLE`.
    - `RETURNING`: stop splash speech, `robotEyesView.expression = RobotEyesView.Expression.BLINK`, `tvSplashTitle.text = "Returning to patrol"`, `tvSplashSubtitle.text = "Heading back to the recorded path..."`, `pbSplash.visibility = View.VISIBLE`, `btnSplashOpenChat.visibility = View.GONE`, `btnSplashStop.visibility = View.GONE`.
  - Extract `enterSummonedChat()` to guard `if (isInSummonedConversation) return`, set `isInSummonedConversation = true`, `hasAskedQuestionInSummon = false`, append `"👋 Hello! How can I help you?"`, speak `"How can I help you?"`, focus `etMessageInput`, and call `resetConversationIdleTimer(forceSimPing = true)`.
  - Implement `handleUserStopDuringApproach()`:
    - Return early if `isInSummonedConversation`.
    - Cancel `cameraSummonPollJob` and `summonApproachJob`, stop splash speech, set `isHandlingSummon = false`.
    - Immediately call `updateRobotSplash(RobotScreenState.CHATBOT)` and `enterSummonedChat()`.
    - Launch parallel fire-and-forget calls in `lifecycleScope` (`Dispatchers.IO` or default) for `robotController.stop()`, `robotController.stopBackendRobot()`, and `robotController.acknowledgeCameraSummon()`.
  - Track `summonApproachJob = lifecycleScope.launch { ... }` inside `handleHandSummon()` and check `if (!isActive || isInSummonedConversation) return@launch` before updating UI or calling `enterSummonedChat()`.
  - Reuse `enterSummonedChat()` in `handleBackendCameraSummonArrived()`.

- [ ] **Step 3: Build & run all Android unit tests**

Run: `.\gradlew.bat :app:testDebugUnitTest :app:assembleDebug`
Expected: PASS and debug APK built cleanly.

- [ ] **Step 4: Commit**

```bash
git add app/src/main/res/layout/activity_main.xml app/src/main/java/com/example/aiguidance_bot/MainActivity.kt
git commit -m "feat(android): add glowing eyes splash and giant STOP button"
```

---

### Task 5: Optional install check on the connected robot

- [ ] **Step 1: Verify connected device via `adb devices`**

Run: `adb devices`
Expected: Shows connected robot tablet device (if authorized, we can offer/run `.\gradlew.bat :app:installDebug`).
