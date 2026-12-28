# Selective Import of Hand Gesture Detection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Import the MoveNet Lightning + custom TFLite action classifier + SSD MobileNet human greeting and obstacle detection updates from `origin/UI` into `v4.1/robotInfo` without touching `ftmk_map.html`, `ObstacleFrameAnalyzer`, `TabletCameraStreamer`, or the uncommitted SLAM work.

**Architecture:** Directly copy the 11 new files from `origin/UI` (`df3be42` / `2b58fc7`), add LiteRT + `noCompress` config to `app/build.gradle.kts`, replace `HandGestureDetector.kt` with `origin/UI`'s LiteRT implementation while preserving `onFrameBitmap` and safe `rowStride` bitmap extraction, and add `onHumanDetected` / `onObstaclesDetected` callbacks in `MainActivity.kt` right alongside `onFrameBitmap`.

**Tech Stack:** Kotlin, Android CameraX, Google AI Edge LiteRT (`litert:1.0.1`), MoveNet Lightning (`.tflite`), SSD MobileNet v1 (`.tflite`), JUnit 4, Gradle.

**Spec:** [2026-12-23-ui-hand-gesture-import-design.md](file:///c:/UTeM/Workshop-2/docs/superpowers/specs/2026-12-23-ui-hand-gesture-import-design.md)

## Global Constraints

- Do **not** import `4f85a4d`'s `ftmk_map.html` changes or remove GeoJSON 3D.
- Do **not** remove or modify `ObstacleFrameAnalyzer.kt` or `TabletCameraStreamer.kt`.
- Do **not** overwrite or discard uncommitted SLAM edits in `MainActivity.kt` or any other file in the working tree.
- `HandGestureDetector` must keep the optional `onFrameBitmap: ((Bitmap) -> Unit)? = null` constructor parameter and invoke it with a non-recycled upright `Bitmap` on each analyzed frame.
- `HandGestureDetector.imageProxyToUprightBitmap` must preserve `v4.1/robotInfo`'s safe `rowStride` copy/crop logic for padded camera buffers.
- Keep `com.google.mediapipe:tasks-vision:0.10.14` in `app/build.gradle.kts` for now to avoid unintended breakage.

## Review Focus

- **`bitmap.recycle()` timing with `onFrameBitmap`:** `origin/UI` calls `bitmap.recycle()` immediately after inference in `finally`; invoking `onFrameBitmap?.invoke(bitmap)` must happen **before** `bitmap.recycle()` (and synchronously) so `TabletCameraStreamer` and `ObstacleFrameAnalyzer` never read a recycled bitmap.
- **Padded RGBA camera buffers (`rowStride > width * pixelStride`):** Devices whose `ImageProxy` plane includes row padding must copy tightly without distorting or crashing `copyPixelsFromBuffer`.
- **Uncommitted SLAM edits in `MainActivity.kt`:** Only insert `onHumanDetected` and `onObstaclesDetected` inside `startRobotWatchMode()` — leave `speakingTourPollJob`, `lastSpokenEventId`, `ReemanBodyController`, and all other local diffs untouched.
- **Model asset compression:** `.tflite` and `.task` assets must be listed in `androidResources { noCompress += listOf("tflite", "task") }` so LiteRT can memory-map them at runtime.
- **Gradle product flavors / unit tests:** Verify which unit test task (`testDebugUnitTest` or flavor-specific e.g. `testUserDebugUnitTest`) actually exists and runs the imported `MoveNetActionLogicTest` and `ObstacleObjectDetectorTest`.

---

### Task 1: Import New Vision Files, Assets, Tests, and Notebook from `origin/UI`

**Files:**
- Create (from `origin/UI`):
  - `AI/action_training/train_daman_actions.ipynb`
  - `app/src/main/assets/coco_labelmap.txt`
  - `app/src/main/assets/custom_action_classifier.tflite`
  - `app/src/main/assets/custom_action_labels.txt`
  - `app/src/main/assets/movenet_lightning.tflite`
  - `app/src/main/assets/ssd_mobilenet_v1.tflite`
  - `app/src/main/java/com/example/aiguidance_bot/vision/MoveNetActionDetector.kt`
  - `app/src/main/java/com/example/aiguidance_bot/vision/MoveNetActionLogic.kt`
  - `app/src/main/java/com/example/aiguidance_bot/vision/ObstacleObjectDetector.kt`
  - `app/src/test/java/com/example/aiguidance_bot/vision/MoveNetActionLogicTest.kt`
  - `app/src/test/java/com/example/aiguidance_bot/vision/ObstacleObjectDetectorTest.kt`

**Interfaces:**
- Produces: `MoveNetActionDetector`, `MoveNetActionLogic`, `PoseActionFrameResult`, `ObstacleObjectDetector`, `DetectedObstacle`, `SceneObstacleSummary` in package `com.example.aiguidance_bot.vision`.

- [ ] **Step 1: Checkout the 11 new files from `origin/UI`**

Run:
```powershell
git checkout origin/UI -- `
  AI/action_training/train_daman_actions.ipynb `
  app/src/main/assets/coco_labelmap.txt `
  app/src/main/assets/custom_action_classifier.tflite `
  app/src/main/assets/custom_action_labels.txt `
  app/src/main/assets/movenet_lightning.tflite `
  app/src/main/assets/ssd_mobilenet_v1.tflite `
  app/src/main/java/com/example/aiguidance_bot/vision/MoveNetActionDetector.kt `
  app/src/main/java/com/example/aiguidance_bot/vision/MoveNetActionLogic.kt `
  app/src/main/java/com/example/aiguidance_bot/vision/ObstacleObjectDetector.kt `
  app/src/test/java/com/example/aiguidance_bot/vision/MoveNetActionLogicTest.kt `
  app/src/test/java/com/example/aiguidance_bot/vision/ObstacleObjectDetectorTest.kt
```
Expected: exit code 0, all 11 files present in the working tree.

- [ ] **Step 2: Confirm none of the excluded files were touched**

Run: `git status --short app/src/main/assets/ftmk_map.html app/src/main/java/com/example/aiguidance_bot/vision/ObstacleFrameAnalyzer.kt app/src/main/java/com/example/aiguidance_bot/vision/TabletCameraStreamer.kt`
Expected: empty output (no changes).

---

### Task 2: Add LiteRT Dependency and Uncompressed Asset Config to `app/build.gradle.kts`

**Files:**
- Modify: `app/build.gradle.kts:72-104`

**Interfaces:**
- Produces: `com.google.ai.edge.litert:litert:1.0.1` on the compile/runtime classpath and uncompressed `.tflite`/`.task` asset packaging.

- [ ] **Step 1: Add `androidResources` block inside `android { ... }` in `app/build.gradle.kts`**

Add right after `kotlinOptions { ... }`:
```kotlin
    androidResources {
        noCompress += listOf("tflite", "task")
    }
```

- [ ] **Step 2: Add LiteRT dependency inside `dependencies { ... }` in `app/build.gradle.kts`**

Add right after `implementation("com.google.mediapipe:tasks-vision:0.10.14")`:
```kotlin
    implementation("com.google.ai.edge.litert:litert:1.0.1")
```

- [ ] **Step 3: Check `git diff app/build.gradle.kts`**

Run: `git diff app/build.gradle.kts`
Expected: only the `androidResources` block and `litert:1.0.1` line added; `tasks-vision:0.10.14` still present.

---

### Task 3: Merge `HandGestureDetector.kt` (Preserve `onFrameBitmap` + Safe `rowStride`)

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/vision/HandGestureDetector.kt`

**Interfaces:**
- Consumes: `MoveNetActionDetector`, `ObstacleObjectDetector`, `DetectedObstacle`, `SceneObstacleSummary`, `PoseActionFrameResult` (from Task 1).
- Produces:
```kotlin
class HandGestureDetector(
    private val context: Context,
    private val onHandRaised: (HandSummonEvent) -> Unit,
    private val onStatusUpdate: (statusText: String, handDetected: Boolean) -> Unit = { _, _ -> },
    private val onError: (Throwable) -> Unit = {},
    private val onFrameBitmap: ((Bitmap) -> Unit)? = null,
    private val onHumanDetected: (DetectedObstacle) -> Unit = {},
    private val onObstaclesDetected: (SceneObstacleSummary) -> Unit = {}
)
```

- [ ] **Step 1: Save `HEAD`'s `imageProxyToUprightBitmap` implementation**

Read the `imageProxyToUprightBitmap` function from `HEAD:app/src/main/java/com/example/aiguidance_bot/vision/HandGestureDetector.kt` so we keep its exact safe `rowStride` / `tight` buffer fallback.

- [ ] **Step 2: Replace `HandGestureDetector.kt` with `origin/UI`'s MoveNet + SSD MobileNet version**

Run: `git checkout origin/UI -- app/src/main/java/com/example/aiguidance_bot/vision/HandGestureDetector.kt`

- [ ] **Step 3: Add `onFrameBitmap` parameter and invocation before `bitmap.recycle()`**

- Add `private val onFrameBitmap: ((Bitmap) -> Unit)? = null,` to the constructor (keeping default `= null` so callers omitting it still compile).
- In `analyzeFrame`, inside the `try` block right after `val bitmap = imageProxyToUprightBitmap(imageProxy)` (and before `bitmap.recycle()` in `finally`), call:
  ```kotlin
  onFrameBitmap?.invoke(bitmap)
  ```
- Restore `HEAD`'s safe `imageProxyToUprightBitmap` body so padded RGBA buffers (`rowStride > width * pixelStride`) are copied cleanly.

- [ ] **Step 4: Confirm the constructor and callback call site**

Run: `git diff app/src/main/java/com/example/aiguidance_bot/vision/HandGestureDetector.kt` (or verify lines with `Select-String`) confirming `onFrameBitmap`, `onHumanDetected`, `onObstaclesDetected`, and `bitmap.recycle()` ordering.

---

### Task 4: Wire `onHumanDetected` and `onObstaclesDetected` into `MainActivity.kt`

**Files:**
- Modify: `app/src/main/java/com/example/aiguidance_bot/MainActivity.kt:1157-1186`

**Interfaces:**
- Consumes: `HandGestureDetector` (from Task 3) and existing `chatViewModel.appendAiGreeting(String)` and `speakText(String, String)`.

- [ ] **Step 1: Add `onHumanDetected` and `onObstaclesDetected` inside `startRobotWatchMode()`**

Insert right after `onFrameBitmap = { ... }` in `HandGestureDetector(...)` instantiation in `app/src/main/java/com/example/aiguidance_bot/MainActivity.kt`:
```kotlin
            onHumanDetected = { human ->
                runOnUiThread {
                    if (!isHandlingSummon && !isInSummonedConversation) {
                        val distM = String.format("%.1fm", human.estimatedDistanceCm / 100.0)
                        if (::tvGestureWatchStatus.isInitialized) {
                            tvGestureWatchStatus.text = "👤 Human scanned ($distM) — What can I help you?"
                            tvGestureWatchStatus.setTextColor(Color.parseColor("#38BDF8"))
                        }
                        chatViewModel.appendAiGreeting("👋 Hello! What can I help you?")
                        speakText("What can I help you?", "human_scan_greeting_${System.currentTimeMillis()}")
                    }
                }
            },
            onObstaclesDetected = { summary ->
                runOnUiThread {
                    val closeObs = summary.obstacles.firstOrNull { it.estimatedDistanceCm <= 35.0 }
                    if (closeObs != null && ::tvGestureWatchStatus.isInitialized) {
                        tvGestureWatchStatus.text = "🛑 Close obstacle: ${closeObs.label} (${closeObs.sector})"
                        tvGestureWatchStatus.setTextColor(Color.parseColor("#F87171"))
                    }
                }
            }
```

- [ ] **Step 2: Confirm uncommitted SLAM edits in `MainActivity.kt` are intact**

Run: `git diff app/src/main/java/com/example/aiguidance_bot/MainActivity.kt`
Expected: `speakingTourPollJob`, `lastSpokenEventId`, `ReemanBodyController`, and `onFrameBitmap` are all still present alongside the newly added `onHumanDetected` and `onObstaclesDetected`.

---

### Task 5: Verify Unit Tests and Compilation

**Files:**
- Verify (no edits expected unless a compile/test issue appears).

- [ ] **Step 1: Run the Android unit tests (including `MoveNetActionLogicTest` and `ObstacleObjectDetectorTest`)**

Run: `./gradlew.bat testDebugUnitTest` (if flavor-specific, check available test tasks with `./gradlew.bat :app:tasks --group=verification` and run the matching `test<Flavor>DebugUnitTest`).
Expected: `BUILD SUCCESSFUL`, all vision unit tests pass.

- [ ] **Step 2: Inspect final `git status` and review scope**

Run: `git status --short`
Expected:
- The 11 imported files from `origin/UI` added/staged.
- `app/build.gradle.kts`, `HandGestureDetector.kt`, and `MainActivity.kt` modified.
- `ftmk_map.html`, `ObstacleFrameAnalyzer.kt`, and `TabletCameraStreamer.kt` untouched.
- Existing uncommitted SLAM files untouched.

- [ ] **Step 3: Report results clearly**

Summarize what was imported, what tests passed, and remind the user that changes are left uncommitted alongside their in-progress SLAM work (unless they ask to commit).
