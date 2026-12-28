package com.example.aiguidance_bot.vision

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Matrix
import android.util.Size
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleOwner
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

data class HandSummonEvent(
    val bearingDeg: Double,
    val estimatedDistanceCm: Double,
    val raisedHand: String
)

/**
 * Watches the robot camera using TensorFlow Lite + MoveNet Lightning (17 body keypoints)
 * with optional custom `.tflite` action classifier trained via `train_daman_actions.ipynb`.
 *
 * Fully compatible with Android 6.0 (API 23+) and detects waving / raised-hand / custom
 * actions reliably from 0.5m to 5.0m away.
 */
class HandGestureDetector(
    private val context: Context,
    private val onHandRaised: (HandSummonEvent) -> Unit,
    private val onStatusUpdate: (statusText: String, handDetected: Boolean) -> Unit = { _, _ -> },
    private val onError: (Throwable) -> Unit = {},
    private val onFrameBitmap: ((Bitmap) -> Unit)? = null,
    private val onHumanDetected: (DetectedObstacle) -> Unit = {},
    private val onObstaclesDetected: (SceneObstacleSummary) -> Unit = {},
    private val runOnDevicePose: Boolean = true
) {
    private val cameraExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val actionDetector: MoveNetActionDetector by lazy { MoveNetActionDetector(context) }
    private val obstacleDetector: ObstacleObjectDetector by lazy { ObstacleObjectDetector(context) }

    private val mainExecutor by lazy { ContextCompat.getMainExecutor(context) }
    private var cameraProvider: ProcessCameraProvider? = null
    private var isRunning = false
    private var lastAnalyzedAtMs = 0L
    private var analyzedFrameCount = 0
    private var consecutiveHumanScans = 0
    private var lastHumanGreetAtMs = 0L
    private var lastObstacleSummary: SceneObstacleSummary? = null

    fun start(
        lifecycleOwner: LifecycleOwner,
        lensFacing: Int = CameraSelector.LENS_FACING_FRONT,
        previewView: PreviewView? = null
    ) {
        if (isRunning) return
        isRunning = true
        actionDetector.reset()

        val providerFuture = ProcessCameraProvider.getInstance(context)
        providerFuture.addListener({
            if (!isRunning) return@addListener
            try {
                val provider = providerFuture.get()
                cameraProvider = provider

                @Suppress("DEPRECATION")
                val analysis = ImageAnalysis.Builder()
                    .setTargetResolution(Size(1280, 720))
                    .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888)
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build()
                    .also {
                        it.setAnalyzer(cameraExecutor) { proxy -> analyzeFrame(proxy) }
                    }

                val selector = resolveAvailableCamera(provider, lensFacing)
                if (selector == null) {
                    throw IllegalStateException("No camera found on this device (tried front, back, external)")
                }

                provider.unbindAll()
                var boundWithPreview = false
                if (previewView != null) {
                    try {
                        val preview = Preview.Builder().build().also {
                            it.setSurfaceProvider(previewView.surfaceProvider)
                        }
                        provider.bindToLifecycle(lifecycleOwner, selector, preview, analysis)
                        boundWithPreview = true
                    } catch (_: Throwable) {
                        // Some Android 6.0 LEGACY cameras cannot open Preview + ImageAnalysis together
                        provider.unbindAll()
                    }
                }
                if (!boundWithPreview) {
                    provider.bindToLifecycle(lifecycleOwner, selector, analysis)
                }
                val modeTag = when {
                    !runOnDevicePose -> "Backend AI Stream"
                    actionDetector.hasCustomClassifier -> "Custom ML"
                    else -> "MoveNet Pose"
                }
                val statusMsg = if (!runOnDevicePose) {
                    "Streaming to backend AI camera ($modeTag)"
                } else {
                    "Watching ($modeTag) — Wave or Raise Hand 👋"
                }
                onStatusUpdate(statusMsg, false)
            } catch (t: Throwable) {
                isRunning = false
                val msg = t.message ?: t.javaClass.simpleName
                onStatusUpdate("Camera failed: $msg", false)
                mainExecutor.execute { onError(t) }
            }
        }, mainExecutor)
    }

    private fun resolveAvailableCamera(
        provider: ProcessCameraProvider,
        preferredLensFacing: Int
    ): CameraSelector? {
        val candidates = listOf(
            CameraSelector.Builder().requireLensFacing(preferredLensFacing).build(),
            CameraSelector.DEFAULT_BACK_CAMERA,
            CameraSelector.DEFAULT_FRONT_CAMERA,
            CameraSelector.Builder().build()
        )
        for (candidate in candidates) {
            try {
                if (provider.hasCamera(candidate)) {
                    return candidate
                }
            } catch (_: Throwable) {
            }
        }
        return null
    }

    fun resetTrigger() {
        actionDetector.reset()
    }

    fun stop() {
        isRunning = false
        actionDetector.reset()
        mainExecutor.execute {
            try {
                cameraProvider?.unbindAll()
            } catch (_: Throwable) {
            }
        }
    }

    fun release() {
        stop()
        actionDetector.close()
        obstacleDetector.close()
        cameraExecutor.shutdown()
    }

    private fun analyzeFrame(imageProxy: ImageProxy) {
        try {
            val now = System.currentTimeMillis()
            if (!isRunning || now - lastAnalyzedAtMs < ANALYSIS_INTERVAL_MS) {
                return
            }
            lastAnalyzedAtMs = now
            analyzedFrameCount += 1

            val bitmap = imageProxyToUprightBitmap(imageProxy)
            if (!runOnDevicePose) {
                try {
                    onFrameBitmap?.invoke(bitmap)
                } finally {
                    bitmap.recycle()
                }
                return
            }

            val result: PoseActionFrameResult
            var sceneSummary: SceneObstacleSummary? = null
            try {
                onFrameBitmap?.invoke(bitmap)
                result = actionDetector.analyzeBitmap(bitmap)
                if (analyzedFrameCount % OBSTACLE_SCAN_STRIDE == 0) {
                    sceneSummary = obstacleDetector.detectBitmap(bitmap)
                    lastObstacleSummary = sceneSummary
                }
            } finally {
                bitmap.recycle()
            }

            if (!isRunning) return

            if (sceneSummary != null) {
                mainExecutor.execute { onObstaclesDetected(sceneSummary) }
                val human = sceneSummary.closestHuman
                if (human != null && human.estimatedDistanceCm <= HUMAN_GREET_MAX_DISTANCE_CM) {
                    consecutiveHumanScans += 1
                    if (
                        consecutiveHumanScans >= REQUIRED_HUMAN_SCANS &&
                        now - lastHumanGreetAtMs >= HUMAN_GREET_COOLDOWN_MS &&
                        !result.triggered
                    ) {
                        lastHumanGreetAtMs = now
                        consecutiveHumanScans = 0
                        mainExecutor.execute { onHumanDetected(human) }
                    }
                } else {
                    consecutiveHumanScans = 0
                }
            }

            val active = result.action != "idle"
            val obs = lastObstacleSummary?.obstacles?.firstOrNull()
            val statusText = if (!active && obs != null) {
                "${result.statusText} • ⚠️ ${obs.label} (${obs.sector})"
            } else {
                result.statusText
            }
            mainExecutor.execute { onStatusUpdate(statusText, active) }

            if (result.triggered) {
                val event = HandSummonEvent(
                    bearingDeg = result.bearingDeg,
                    estimatedDistanceCm = result.estimatedDistanceCm,
                    raisedHand = result.action
                )
                mainExecutor.execute { onHandRaised(event) }
            }
        } catch (t: Throwable) {
            if (isRunning) mainExecutor.execute { onError(t) }
        } finally {
            imageProxy.close()
        }
    }

    /**
     * Converts an RGBA_8888 [ImageProxy] to an upright [Bitmap] safely even when hardware
     * cameras pad `rowStride > width * pixelStride` (common on Android 6.0 RK3399 tablets).
     */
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

    companion object {
        private const val ANALYSIS_INTERVAL_MS = 100L // ~10 FPS on RK3399 CPU
        private const val OBSTACLE_SCAN_STRIDE = 3 // ~3.3 FPS for SSD MobileNet obstacle & human scan
        private const val REQUIRED_HUMAN_SCANS = 3
        private const val HUMAN_GREET_MAX_DISTANCE_CM = 230.0
        private const val HUMAN_GREET_COOLDOWN_MS = 20_000L
    }
}
