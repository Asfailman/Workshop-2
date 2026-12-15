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
                .setMinHandDetectionConfidence(0.35f)
                .setMinHandPresenceConfidence(0.35f)
                .setMinTrackingConfidence(0.35f)
                .build()
            GestureRecognizer.createFromOptions(context, options)
        } catch (_: Throwable) {
            null
        }
        return gestureRecognizer
    }

    private val mainExecutor by lazy { ContextCompat.getMainExecutor(context) }
    private var cameraProvider: ProcessCameraProvider? = null
    private var isRunning = false
    private var lastAnalyzedAtMs = 0L
    private var consecutiveHits = 0
    private var hasTriggeredCurrentHold = false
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
                    .setTargetResolution(Size(960, 720))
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
        hasTriggeredCurrentHold = false
        motionConsecutiveHits = 0
        prevLumaGrid = null
    }

    fun stop() {
        isRunning = false
        consecutiveHits = 0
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
                evaluateGesture(result)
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
        // Palm upright: middle MCP (9) above wrist (0)
        if (lm[9].y() >= lm[0].y()) return false
        // All 4 fingers extended: tip (8,12,16,20) above PIP joint (6,10,14,18)
        val fingersOpen =
            lm[8].y() < lm[6].y() &&
                lm[12].y() < lm[10].y() &&
                lm[16].y() < lm[14].y() &&
                lm[20].y() < lm[18].y()
        if (!fingersOpen) return false
        // Thumb spread away from palm center
        val palmWidth = max(0.03, hypot((lm[5].x() - lm[17].x()).toDouble(), (lm[5].y() - lm[17].y()).toDouble()))
        val thumbDist = hypot((lm[4].x() - lm[9].x()).toDouble(), (lm[4].y() - lm[9].y()).toDouble())
        return thumbDist > palmWidth * 0.55
    }

    /**
     * Android 6.0 (API 23) fallback when MediaPipe GestureRecognizer is unavailable.
     * Detects localized hand/arm waving motion in the upper-to-middle frame while ignoring
     * whole-frame camera shake when the robot itself moves.
     */
    private fun analyzeMotionFallback(bitmap: Bitmap) {
        val gridW = 16
        val gridH = 12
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

        // Upper rows (1..5) for raised/waving hand; lower rows (7..11) detect walking body
        for (y in 0 until gridH) {
            for (x in 0 until gridW) {
                val idx = y * gridW + x
                val diff = kotlin.math.abs(currLuma[idx] - prev[idx])
                if (diff >= 26) {
                    totalActive++
                    if (y in 1..5) {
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
                    } else if (y in 7..11) {
                        lowerActive++
                    }
                }
            }
        }

        // Require localized upper-frame hand motion with skin tone, and low lower-body motion (ignore walking)
        val isLocalizedWave = upperActive in 3..22 &&
            skinActive >= 2 &&
            lowerActive <= 6 &&
            totalActive < 36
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

    private fun evaluateGesture(result: GestureRecognizerResult) {
        val landmarksList = result.landmarks()
        val gesturesList = result.gestures()

        var matchedLandmarks: List<NormalizedLandmark>? = null
        var ignoredLabel: String? = null

        for (i in landmarksList.indices) {
            val lm = landmarksList[i]
            val topCategory = gesturesList.getOrNull(i)?.firstOrNull()
            val name = topCategory?.categoryName().orEmpty()
            val score = topCategory?.score() ?: 0f

            if (name == TARGET_GESTURE && score >= MIN_GESTURE_SCORE && isOpenPalmUpright(lm)) {
                matchedLandmarks = lm
                break
            } else if (name.isNotBlank() && name != "None") {
                ignoredLabel = name
            }
        }

        if (matchedLandmarks == null) {
            consecutiveHits = 0
            hasTriggeredCurrentHold = false
            val msg = if (ignoredLabel != null) {
                "Ignored $ignoredLabel — Show Open Palm 🖐️"
            } else {
                "Watching — Show Open Palm 🖐️"
            }
            mainExecutor.execute { onStatusUpdate(msg, false) }
            return
        }

        consecutiveHits += 1
        mainExecutor.execute { onStatusUpdate("Open Palm detected! Hold steady...", true) }
        if (consecutiveHits >= REQUIRED_CONSECUTIVE_FRAMES && !hasTriggeredCurrentHold) {
            hasTriggeredCurrentHold = true
            val palmCenterX = matchedLandmarks[9].x().toDouble()
            val normalizedOffset = ((0.5 - palmCenterX) / 0.5).coerceIn(-1.0, 1.0)
            val bearingDeg = normalizedOffset * (HORIZONTAL_FOV_DEG / 2.0)

            val handSpan = max(
                0.02,
                hypot(
                    (matchedLandmarks[0].x() - matchedLandmarks[12].x()).toDouble(),
                    (matchedLandmarks[0].y() - matchedLandmarks[12].y()).toDouble()
                )
            )
            val estimatedDistanceCm = ((HAND_SPAN_AT_100CM / handSpan) * 100.0).coerceIn(15.0, 600.0)

            val event = HandSummonEvent(
                bearingDeg = bearingDeg,
                estimatedDistanceCm = estimatedDistanceCm,
                raisedHand = "open_palm"
            )
            mainExecutor.execute { onHandRaised(event) }
        }
    }

    companion object {
        private const val MODEL_ASSET_PATH = "gesture_recognizer.task"
        private const val TARGET_GESTURE = "Open_Palm"
        private const val MIN_GESTURE_SCORE = 0.48f
        private const val ANALYSIS_INTERVAL_MS = 160L
        private const val REQUIRED_CONSECUTIVE_FRAMES = 3
        private const val HORIZONTAL_FOV_DEG = 60.0
        private const val HAND_SPAN_AT_100CM = 0.28
    }
}
