package com.example.aiguidance_bot.vision

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Matrix
import android.os.Build
import android.util.Size
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleOwner
import com.google.mediapipe.framework.image.BitmapImageBuilder
import com.google.mediapipe.tasks.components.containers.NormalizedLandmark
import com.google.mediapipe.tasks.core.BaseOptions
import com.google.mediapipe.tasks.vision.core.RunningMode
import com.google.mediapipe.tasks.vision.gesturerecognizer.GestureRecognizer
import com.google.mediapipe.tasks.vision.gesturerecognizer.GestureRecognizerResult
import com.google.mediapipe.tasks.vision.poselandmarker.PoseLandmarker
import com.google.mediapipe.tasks.vision.poselandmarker.PoseLandmarkerResult
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import kotlin.math.hypot
import kotlin.math.max

data class HandSummonEvent(
    val bearingDeg: Double,
    val estimatedDistanceCm: Double,
    val raisedHand: String
)

/**
 * Uses CameraX + MediaPipe GestureRecognizer to watch specifically for an upright
 * Open Palm (5 fingers spread open / wave) while ignoring closed fists, thumbs-up,
 * peace signs, and other hand gestures.
 */
class HandGestureDetector(
    private val context: Context,
    private val onHandRaised: (HandSummonEvent) -> Unit,
    private val onStatusUpdate: (statusText: String, handDetected: Boolean) -> Unit = { _, _ -> },
    private val onError: (Throwable) -> Unit = {},
    private val onFrameBitmap: ((Bitmap) -> Unit)? = null
) {
    private val cameraExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private var gestureRecognizerInitAttempted = false
    private var gestureRecognizer: GestureRecognizer? = null
    private var poseLandmarkerInitAttempted = false
    private var poseLandmarker: PoseLandmarker? = null

    private fun getOrCreateGestureRecognizer(): GestureRecognizer? {
        if (gestureRecognizerInitAttempted) return gestureRecognizer
        gestureRecognizerInitAttempted = true
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return null
        gestureRecognizer = try {
            val baseOptions = BaseOptions.builder()
                .setModelAssetPath(MODEL_ASSET_PATH)
                .build()
            val options = GestureRecognizer.GestureRecognizerOptions.builder()
                .setBaseOptions(baseOptions)
                .setRunningMode(RunningMode.IMAGE)
                .setNumHands(2)
                .setMinHandDetectionConfidence(0.22f)
                .setMinHandPresenceConfidence(0.22f)
                .setMinTrackingConfidence(0.22f)
                .build()
            GestureRecognizer.createFromOptions(context, options)
        } catch (_: Throwable) {
            null
        }
        return gestureRecognizer
    }

    private fun getOrCreatePoseLandmarker(): PoseLandmarker? {
        if (poseLandmarkerInitAttempted) return poseLandmarker
        poseLandmarkerInitAttempted = true
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return null
        poseLandmarker = try {
            val baseOptions = BaseOptions.builder()
                .setModelAssetPath(POSE_MODEL_ASSET_PATH)
                .build()
            val options = PoseLandmarker.PoseLandmarkerOptions.builder()
                .setBaseOptions(baseOptions)
                .setRunningMode(RunningMode.IMAGE)
                .setNumPoses(2)
                .setMinPoseDetectionConfidence(0.35f)
                .setMinPosePresenceConfidence(0.35f)
                .setMinTrackingConfidence(0.35f)
                .build()
            PoseLandmarker.createFromOptions(context, options)
        } catch (_: Throwable) {
            null
        }
        return poseLandmarker
    }

    private val mainExecutor by lazy { ContextCompat.getMainExecutor(context) }
    private var cameraProvider: ProcessCameraProvider? = null
    private var isRunning = false
    private var lastAnalyzedAtMs = 0L
    private var consecutiveHits = 0
    private var poseConsecutiveHits = 0
    private var hasTriggeredCurrentHold = false
    private var zoomCropPhase = 0
    private var prevLumaGrid: IntArray? = null
    private var motionConsecutiveHits = 0
    private var motionCooldownUntilMs = 0L

    fun start(
        lifecycleOwner: LifecycleOwner,
        lensFacing: Int = CameraSelector.LENS_FACING_FRONT,
        previewView: PreviewView? = null
    ) {
        if (isRunning) return
        isRunning = true
        consecutiveHits = 0
        hasTriggeredCurrentHold = false

        val providerFuture = ProcessCameraProvider.getInstance(context)
        providerFuture.addListener({
            if (!isRunning) return@addListener
            try {
                val provider = providerFuture.get()
                cameraProvider = provider

                val analysis = ImageAnalysis.Builder()
                    .setTargetResolution(Size(1920, 1080))
                    .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888)
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build()
                    .also {
                        it.setAnalyzer(cameraExecutor) { proxy -> analyzeFrame(proxy) }
                    }

                val preferredSelector = CameraSelector.Builder()
                    .requireLensFacing(lensFacing)
                    .build()
                val selector = when {
                    provider.hasCamera(preferredSelector) -> preferredSelector
                    provider.hasCamera(CameraSelector.DEFAULT_BACK_CAMERA) -> CameraSelector.DEFAULT_BACK_CAMERA
                    provider.hasCamera(CameraSelector.DEFAULT_FRONT_CAMERA) -> CameraSelector.DEFAULT_FRONT_CAMERA
                    else -> throw IllegalStateException("No camera available on this device")
                }

                provider.unbindAll()
                if (previewView != null) {
                    val preview = Preview.Builder().build().also {
                        it.setSurfaceProvider(previewView.surfaceProvider)
                    }
                    provider.bindToLifecycle(lifecycleOwner, selector, preview, analysis)
                } else {
                    provider.bindToLifecycle(lifecycleOwner, selector, analysis)
                }
                val hasGesture = getOrCreateGestureRecognizer() != null
                if (hasGesture) {
                    onStatusUpdate("Watching — Show Open Palm 🖐️", false)
                } else {
                    onStatusUpdate("Watching — Wave / Raise Hand 🖐️ (Android 6.0 mode)", false)
                }
            } catch (t: Throwable) {
                isRunning = false
                mainExecutor.execute { onError(t) }
            }
        }, mainExecutor)
    }

    fun resetTrigger() {
        consecutiveHits = 0
        poseConsecutiveHits = 0
        hasTriggeredCurrentHold = false
        motionConsecutiveHits = 0
        prevLumaGrid = null
    }

    fun stop() {
        isRunning = false
        consecutiveHits = 0
        poseConsecutiveHits = 0
        hasTriggeredCurrentHold = false
        motionConsecutiveHits = 0
        prevLumaGrid = null
        mainExecutor.execute {
            try {
                cameraProvider?.unbindAll()
            } catch (_: Throwable) {
            }
        }
    }

    fun release() {
        stop()
        try {
            gestureRecognizer?.close()
        } catch (_: Throwable) {
        }
        gestureRecognizer = null
        try {
            poseLandmarker?.close()
        } catch (_: Throwable) {
        }
        poseLandmarker = null
        cameraExecutor.shutdown()
    }

    private fun analyzeFrame(imageProxy: ImageProxy) {
        try {
            val now = System.currentTimeMillis()
            if (!isRunning || now - lastAnalyzedAtMs < ANALYSIS_INTERVAL_MS) {
                return
            }
            lastAnalyzedAtMs = now

            val bitmap = imageProxyToUprightBitmap(imageProxy)
            onFrameBitmap?.invoke(bitmap)
            val recognizer = getOrCreateGestureRecognizer()
            if (recognizer == null) {
                analyzeMotionFallback(bitmap)
                return
            }
            val mpImage = BitmapImageBuilder(bitmap).build()
            val result = recognizer.recognize(mpImage)
            if (isRunning) {
                var matched = evaluateGesture(result, cropLeft = 0f, cropWidth = 1f, cropHeight = 1f)
                if (!matched && bitmap.width >= 200 && bitmap.height >= 200) {
                    // Sweep left-upper, center-upper, right-upper crops across frames for moving turns & distance
                    val cropLeftFrac = when (zoomCropPhase % 3) {
                        0 -> 0.20f
                        1 -> 0.02f
                        else -> 0.38f
                    }
                    zoomCropPhase = (zoomCropPhase + 1) % 3
                    val cropX = (bitmap.width * cropLeftFrac).toInt()
                    val cropY = (bitmap.height * 0.05f).toInt()
                    val cropW = (bitmap.width * 0.60f).toInt().coerceAtLeast(1)
                    val cropH = (bitmap.height * 0.72f).toInt().coerceAtLeast(1)
                    val zoomed = Bitmap.createBitmap(bitmap, cropX, cropY, cropW, cropH)
                    val zoomResult = recognizer.recognize(BitmapImageBuilder(zoomed).build())
                    if (zoomed !== bitmap) zoomed.recycle()
                    if (isRunning) {
                        matched = evaluateGesture(zoomResult, cropLeft = cropLeftFrac, cropWidth = 0.60f, cropHeight = 0.72f, isFinalPass = true)
                    }
                }
                if (!matched && isRunning) {
                    getOrCreatePoseLandmarker()?.let { poseDetector ->
                        val poseResult = poseDetector.detect(mpImage)
                        var poseMatched = false
                        if (isRunning) {
                            poseMatched = evaluatePoseRaise(poseResult, cropLeft = 0f, cropWidth = 1f, cropHeight = 1f, isFinalPass = false)
                        }
                        if (!poseMatched && isRunning && bitmap.width >= 200 && bitmap.height >= 200) {
                            // 10m long-distance pose pass: zoom into center-horizon band
                            val cropX = (bitmap.width * 0.15f).toInt()
                            val cropY = (bitmap.height * 0.10f).toInt()
                            val cropW = (bitmap.width * 0.70f).toInt().coerceAtLeast(1)
                            val cropH = (bitmap.height * 0.75f).toInt().coerceAtLeast(1)
                            val poseZoom = Bitmap.createBitmap(bitmap, cropX, cropY, cropW, cropH)
                            val zoomPoseResult = poseDetector.detect(BitmapImageBuilder(poseZoom).build())
                            if (poseZoom !== bitmap) poseZoom.recycle()
                            if (isRunning) {
                                evaluatePoseRaise(zoomPoseResult, cropLeft = 0.15f, cropWidth = 0.70f, cropHeight = 0.75f, isFinalPass = true)
                            }
                        } else if (!poseMatched && isRunning) {
                            poseConsecutiveHits = 0
                        }
                    }
                } else if (matched) {
                    poseConsecutiveHits = 0
                }
            }
        } catch (t: Throwable) {
            if (isRunning) mainExecutor.execute { onError(t) }
        } finally {
            imageProxy.close()
        }
    }

    private fun imageProxyToUprightBitmap(imageProxy: ImageProxy): Bitmap {
        val plane = imageProxy.planes[0]
        val buffer = plane.buffer
        buffer.rewind()
        val width = imageProxy.width
        val height = imageProxy.height
        val pixelStride = plane.pixelStride.coerceAtLeast(4)
        val rowStride = plane.rowStride
        val rowBytes = width * pixelStride

        val raw: Bitmap = if (rowStride == rowBytes) {
            Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888).apply {
                copyPixelsFromBuffer(buffer)
            }
        } else if (rowStride > rowBytes && (rowStride - rowBytes) % pixelStride == 0) {
            val paddedWidth = rowStride / pixelStride
            val padded = Bitmap.createBitmap(paddedWidth, height, Bitmap.Config.ARGB_8888)
            padded.copyPixelsFromBuffer(buffer)
            val cropped = Bitmap.createBitmap(padded, 0, 0, width, height)
            padded.recycle()
            cropped
        } else {
            val tight = java.nio.ByteBuffer.allocateDirect(rowBytes * height)
            val rowBuf = ByteArray(rowBytes)
            for (row in 0 until height) {
                buffer.position(row * rowStride)
                buffer.get(rowBuf, 0, rowBytes)
                tight.put(rowBuf)
            }
            tight.rewind()
            Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888).apply {
                copyPixelsFromBuffer(tight)
            }
        }

        val rotation = imageProxy.imageInfo.rotationDegrees
        if (rotation == 0) return raw

        val matrix = Matrix().apply { postRotate(rotation.toFloat()) }
        val rotated = Bitmap.createBitmap(raw, 0, 0, raw.width, raw.height, matrix, true)
        if (rotated !== raw) raw.recycle()
        return rotated
    }

    private fun isOpenPalmUpright(lm: List<NormalizedLandmark>): Boolean {
        if (lm.size < 21) return false
        val pts = lm.map { HandPoint(it.x(), it.y()) }
        return KazuhitoLandmarkClassifier.isOpenHand(pts)
    }

    /**
     * Android 6.0 (API 23) fallback when MediaPipe GestureRecognizer is unavailable.
     * Detects localized hand/arm waving motion in the upper-to-middle frame while ignoring
     * whole-frame camera shake when the robot itself moves.
     */
    private fun analyzeMotionFallback(bitmap: Bitmap) {
        val gridW = 32
        val gridH = 24
        val small = Bitmap.createScaledBitmap(bitmap, gridW, gridH, true)
        val pixels = IntArray(gridW * gridH)
        small.getPixels(pixels, 0, gridW, 0, 0, gridW, gridH)
        if (small !== bitmap) small.recycle()

        val currLuma = IntArray(gridW * gridH) { idx ->
            val p = pixels[idx]
            val r = (p shr 16) and 0xFF
            val g = (p shr 8) and 0xFF
            val b = p and 0xFF
            (r * 30 + g * 59 + b * 11) / 100
        }

        val prev = prevLumaGrid
        prevLumaGrid = currLuma
        if (prev == null || !isRunning) return

        val now = System.currentTimeMillis()
        if (now < motionCooldownUntilMs) return

        var totalActive = 0
        var upperActive = 0
        var lowerActive = 0
        var skinActive = 0
        var upperSumX = 0.0

        // Upper rows (1..12) for raised/waving hand; lower rows (15..23) detect walking body
        for (y in 0 until gridH) {
            for (x in 0 until gridW) {
                val idx = y * gridW + x
                val diff = kotlin.math.abs(currLuma[idx] - prev[idx])
                if (diff >= 18) {
                    totalActive++
                    if (y in 1..12) {
                        upperActive++
                        upperSumX += (x + 0.5) / gridW
                        val p = pixels[idx]
                        val r = (p shr 16) and 0xFF
                        val g = (p shr 8) and 0xFF
                        val b = p and 0xFF
                        val cb = 128 + (-0.1687 * r - 0.3313 * g + 0.5 * b).toInt()
                        val cr = 128 + (0.5 * r - 0.4187 * g - 0.0813 * b).toInt()
                        if (cb in 77..127 && cr in 133..175) {
                            skinActive++
                        }
                    } else if (y in 15..23) {
                        lowerActive++
                    }
                }
            }
        }

        // Require localized upper-frame hand motion with skin tone, and low lower-body motion (ignore walking)
        val isLocalizedWave = upperActive in 2..60 &&
            skinActive >= 1 &&
            lowerActive <= 18 &&
            totalActive < 110
        if (!isLocalizedWave) {
            motionConsecutiveHits = 0
            mainExecutor.execute { onStatusUpdate("Watching — Wave / Raise Hand 🖐️ (Android 6.0 mode)", false) }
            return
        }

        motionConsecutiveHits++
        mainExecutor.execute { onStatusUpdate("Hand wave detected! Hold...", true) }
        if (motionConsecutiveHits >= 4) {
            motionConsecutiveHits = 0
            motionCooldownUntilMs = now + 4_000L
            val avgX = (upperSumX / upperActive).coerceIn(0.0, 1.0)
            val normalizedOffset = ((0.5 - avgX) / 0.5).coerceIn(-1.0, 1.0)
            val bearingDeg = normalizedOffset * (HORIZONTAL_FOV_DEG / 2.0)
            val event = HandSummonEvent(
                bearingDeg = bearingDeg,
                estimatedDistanceCm = 140.0,
                raisedHand = "wave_motion"
            )
            mainExecutor.execute { onHandRaised(event) }
        }
    }

    private fun evaluateGesture(
        result: GestureRecognizerResult,
        cropLeft: Float = 0f,
        cropWidth: Float = 1f,
        cropHeight: Float = 1f,
        isFinalPass: Boolean = false
    ): Boolean {
        val landmarksList = result.landmarks()
        val gesturesList = result.gestures()

        var matchedLandmarks: List<NormalizedLandmark>? = null
        var matchedScore = 0f
        var ignoredLabel: String? = null

        for (i in landmarksList.indices) {
            val lm = landmarksList[i]
            val topCategory = gesturesList.getOrNull(i)?.firstOrNull()
            val name = topCategory?.categoryName().orEmpty()
            val score = topCategory?.score() ?: 0f

            val isAcceptedLabel = name == TARGET_GESTURE ||
                name == "Victory" ||
                name == "Pointing_Up" ||
                name == "ILoveYou" ||
                name == "None" ||
                name.isBlank()
            if (isOpenPalmUpright(lm) && isAcceptedLabel) {
                matchedLandmarks = lm
                matchedScore = if (name == TARGET_GESTURE) score else 0f
                break
            } else if (name.isNotBlank() && name != "None") {
                ignoredLabel = name
            }
        }

        if (matchedLandmarks == null) {
            if (isFinalPass || landmarksList.isNotEmpty()) {
                consecutiveHits = (consecutiveHits - 1).coerceAtLeast(0)
                if (consecutiveHits == 0) {
                    hasTriggeredCurrentHold = false
                }
                val msg = if (ignoredLabel != null) {
                    "Ignored $ignoredLabel — Raise Hand 🖐️"
                } else {
                    "Watching — Raise Hand 🖐️"
                }
                mainExecutor.execute { onStatusUpdate(msg, false) }
            }
            return false
        }

        consecutiveHits += 1
        mainExecutor.execute { onStatusUpdate("Hand detected! Summoning...", true) }
        val instantTrigger = matchedScore >= INSTANT_OPEN_PALM_SCORE
        if ((instantTrigger || consecutiveHits >= REQUIRED_CONSECUTIVE_FRAMES) && !hasTriggeredCurrentHold) {
            hasTriggeredCurrentHold = true
            val palmCenterX = (cropLeft + matchedLandmarks[9].x() * cropWidth).toDouble().coerceIn(0.0, 1.0)
            val normalizedOffset = ((0.5 - palmCenterX) / 0.5).coerceIn(-1.0, 1.0)
            val bearingDeg = normalizedOffset * (HORIZONTAL_FOV_DEG / 2.0)

            val dx = (matchedLandmarks[0].x() - matchedLandmarks[12].x()) * cropWidth
            val dy = (matchedLandmarks[0].y() - matchedLandmarks[12].y()) * cropHeight
            val handSpan = max(0.015, hypot(dx.toDouble(), dy.toDouble()))
            val estimatedDistanceCm = ((HAND_SPAN_AT_100CM / handSpan) * 100.0).coerceIn(15.0, 600.0)

            val event = HandSummonEvent(
                bearingDeg = bearingDeg,
                estimatedDistanceCm = estimatedDistanceCm,
                raisedHand = "open_palm"
            )
            mainExecutor.execute { onHandRaised(event) }
        }
        return true
    }

    private fun evaluatePoseRaise(
        poseResult: PoseLandmarkerResult,
        cropLeft: Float = 0f,
        cropWidth: Float = 1f,
        cropHeight: Float = 1f,
        isFinalPass: Boolean = true
    ): Boolean {
        val poses = poseResult.landmarks()
        var bestMatch: PoseRaiseMatch? = null
        for (lmList in poses) {
            val pts = lmList.map { lm ->
                PosePoint(
                    x = lm.x(),
                    y = lm.y(),
                    visibility = lm.visibility().orElse(1.0f)
                )
            }
            val match = PoseRaiseMath.evaluateRaisedArm(
                landmarks = pts,
                cropLeft = cropLeft,
                cropWidth = cropWidth,
                cropHeight = cropHeight
            )
            if (match != null) {
                bestMatch = match
                break
            }
        }

        if (bestMatch == null) {
            if (isFinalPass) {
                // Strict reset: brief arm swings while walking past never accumulate hits
                poseConsecutiveHits = 0
            }
            return false
        }

        poseConsecutiveHits += 1
        mainExecutor.execute { onStatusUpdate("Raised hand seen — hold briefly...", true) }
        if (poseConsecutiveHits >= REQUIRED_POSE_FRAMES && !hasTriggeredCurrentHold) {
            hasTriggeredCurrentHold = true
            val event = HandSummonEvent(
                bearingDeg = bestMatch.bearingDeg,
                estimatedDistanceCm = bestMatch.estimatedDistanceCm,
                raisedHand = "pose_${bestMatch.side}"
            )
            mainExecutor.execute { onHandRaised(event) }
        }
        return true
    }

    companion object {
        private const val MODEL_ASSET_PATH = "gesture_recognizer.task"
        private const val POSE_MODEL_ASSET_PATH = "pose_landmarker_lite.task"
        private const val TARGET_GESTURE = "Open_Palm"
        private const val INSTANT_OPEN_PALM_SCORE = 0.42f
        private const val ANALYSIS_INTERVAL_MS = 120L
        private const val REQUIRED_CONSECUTIVE_FRAMES = 2
        private const val REQUIRED_POSE_FRAMES = 2
        private const val HORIZONTAL_FOV_DEG = 60.0
        private const val HAND_SPAN_AT_100CM = 0.28
    }
}
