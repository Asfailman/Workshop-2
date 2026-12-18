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
    private val onError: (Throwable) -> Unit = {}
) {
    private val cameraExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val actionDetector: MoveNetActionDetector by lazy { MoveNetActionDetector(context) }

    private val mainExecutor by lazy { ContextCompat.getMainExecutor(context) }
    private var cameraProvider: ProcessCameraProvider? = null
    private var isRunning = false
    private var lastAnalyzedAtMs = 0L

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
                    .setTargetResolution(Size(640, 480))
                    .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888)
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build()
                    .also {
                        it.setAnalyzer(cameraExecutor) { proxy -> analyzeFrame(proxy) }
                    }

                val selector = CameraSelector.Builder()
                    .requireLensFacing(lensFacing)
                    .build()

                provider.unbindAll()
                if (previewView != null) {
                    val preview = Preview.Builder().build().also {
                        it.setSurfaceProvider(previewView.surfaceProvider)
                    }
                    provider.bindToLifecycle(lifecycleOwner, selector, preview, analysis)
                } else {
                    provider.bindToLifecycle(lifecycleOwner, selector, analysis)
                }
                val modeTag = if (actionDetector.hasCustomClassifier) "Custom ML" else "MoveNet Pose"
                onStatusUpdate("Watching ($modeTag) — Wave or Raise Hand 👋", false)
            } catch (t: Throwable) {
                isRunning = false
                mainExecutor.execute { onError(t) }
            }
        }, mainExecutor)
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
            val result = try {
                actionDetector.analyzeBitmap(bitmap)
            } finally {
                bitmap.recycle()
            }

            if (!isRunning) return

            val active = result.action != "idle"
            mainExecutor.execute { onStatusUpdate(result.statusText, active) }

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
        val pixelStride = plane.pixelStride
        val rowStride = plane.rowStride
        val rowPadding = rowStride - pixelStride * width

        val raw = if (rowPadding <= 0) {
            Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888).also {
                it.copyPixelsFromBuffer(buffer)
            }
        } else {
            val paddedWidth = width + rowPadding / pixelStride
            val padded = Bitmap.createBitmap(paddedWidth, height, Bitmap.Config.ARGB_8888)
            padded.copyPixelsFromBuffer(buffer)
            val cropped = Bitmap.createBitmap(padded, 0, 0, width, height)
            padded.recycle()
            cropped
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
    }
}
