# Selective Import of Hand Gesture Detection from `origin/UI`

**Date:** 2026-12-23  
**Branch:** `v4.1/robotInfo`  
**Source:** `origin/UI` commits `df3be42` and `2b58fc7` (common base `d280a0b`)

## Intent & Why

Bring the newer hand gesture detection and vision features from `origin/UI` into `v4.1/robotInfo` because `origin/UI` has the more up-to-date detection stack (MoveNet Lightning + custom TFLite action classifier + SSD MobileNet human greeting and obstacle detection + tightened raise-hand detection).

## Goals

- Import the 11 new vision, asset, test, and training files from `origin/UI`.
- Replace `HandGestureDetector.kt`'s MediaPipe implementation with `origin/UI`'s MoveNet + SSD MobileNet implementation while keeping full compatibility with `v4.1/robotInfo`'s camera pipeline.
- Add `com.google.ai.edge.litert:litert:1.0.1` and `androidResources { noCompress += listOf("tflite", "task") }` to `app/build.gradle.kts`.
- Wire `onHumanDetected` and `onObstaclesDetected` callbacks in `MainActivity.kt` alongside the existing `onFrameBitmap` callback.
- Verify unit tests and Android compilation.

## Non-Goals

- Do **not** import `4f85a4d`'s `ftmk_map.html` 1080p kiosk layout or remove GeoJSON 3D.
- Do **not** remove or refactor `ObstacleFrameAnalyzer.kt` or `TabletCameraStreamer.kt`.
- Do **not** alter the existing uncommitted SLAM speaking/stand-in-front and point-list editing changes in the working tree.

## Anti-Goals

- Breaking `TabletCameraStreamer` (Admin live view) or `ObstacleFrameAnalyzer` by dropping `onFrameBitmap` from `HandGestureDetector`.
- Overwriting any of the uncommitted edits in `MainActivity.kt` or other SLAM files.

## Constraints

- `HandGestureDetector` must keep the optional `onFrameBitmap: ((Bitmap) -> Unit)? = null` constructor parameter and invoke it with the upright bitmap on each analyzed frame before returning.
- Retain `v4.1/robotInfo`'s safe `rowStride` bitmap extraction in `imageProxyToUprightBitmap` so padded camera buffers do not corrupt frames.
- Existing `app/build.gradle.kts` dependency `com.google.mediapipe:tasks-vision:0.10.14` may remain untouched to avoid unintended breakage (can be removed later in a separate cleanup if unused).
- `app/src/main/java/com/example/aiguidance_bot/ui/ChatViewModel.kt` already provides `appendAiGreeting(...)`.

## Approaches Considered

1. **Direct selective import from `origin/UI` (Picked)**
   - Checkout the 11 new files directly from `origin/UI`, merge `HandGestureDetector.kt` preserving `onFrameBitmap` and safe `rowStride` handling, update `app/build.gradle.kts`, and add the two new callbacks in `MainActivity.kt`.
   - *Trade-off:* Clean, minimal risk, skips `ftmk_map.html`, leaves uncommitted SLAM work untouched. Does not create a git merge commit linking `origin/UI`.
2. **`git cherry-pick df3be42 2b58fc7`**
   - Stash/commit SLAM edits first, cherry-pick both commits, and resolve conflicts in `HandGestureDetector.kt`, `MainActivity.kt`, and `app/build.gradle.kts`.
   - *Trade-off:* Preserves individual commit provenance, but requires stashing in-progress work and resolving full-file conflicts anyway.
3. **Full `git merge origin/UI` (Excluded)**
   - Brings in `4f85a4d`'s `ftmk_map.html` changes, which were explicitly excluded.

## Design / Exact Changes

### Files copied directly from `origin/UI`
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

### Files merged surgically
- `app/src/main/java/com/example/aiguidance_bot/vision/HandGestureDetector.kt`: adopt `origin/UI`'s MoveNet + SSD MobileNet detector, add back `onFrameBitmap: ((Bitmap) -> Unit)? = null` and call `onFrameBitmap?.invoke(bitmap)` in `analyzeFrame`, and preserve safe `rowStride` handling in `imageProxyToUprightBitmap`.
- `app/build.gradle.kts`: add `androidResources { noCompress += listOf("tflite", "task") }` and `implementation("com.google.ai.edge.litert:litert:1.0.1")`.
- `app/src/main/java/com/example/aiguidance_bot/MainActivity.kt`: add `onHumanDetected` and `onObstaclesDetected` callbacks inside `startRobotWatchMode()` alongside the existing `onFrameBitmap` callback; leave all uncommitted SLAM edits untouched.

## Left to the Builder

- Exact Gradle test task invocation (`./gradlew testDebugUnitTest` or flavor-specific variant, matching the project's product flavors).
- Confirming no duplicate/conflicting resource or import errors after building.
