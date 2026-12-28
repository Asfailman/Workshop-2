package com.example.aiguidance_bot.vision

import android.content.Context
import android.graphics.Bitmap
import android.util.Log
import org.tensorflow.lite.Interpreter
import java.io.FileInputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.MappedByteBuffer
import java.nio.channels.FileChannel
import kotlin.math.max

data class DetectedObstacle(
    val label: String,
    val confidence: Float,
    val isHuman: Boolean,
    val sector: String,
    val bearingDeg: Double,
    val estimatedDistanceCm: Double
)

data class SceneObstacleSummary(
    val humanDetected: Boolean,
    val closestHuman: DetectedObstacle?,
    val obstacles: List<DetectedObstacle>,
    val statusSummary: String
)

/**
 * Pure-Kotlin helper that turns raw COCO bounding-box detections into structured
 * human vs. obstacle distance/sector summaries.
 */
object ObstacleSummaryBuilder {
    private const val HORIZONTAL_FOV_DEG = 62.0

    fun summarizeDetections(detections: List<DetectedObstacle>): SceneObstacleSummary {
        val humans = detections.filter { it.isHuman }.sortedBy { it.estimatedDistanceCm }
        val nonHumanObstacles = detections.filter { !it.isHuman }.sortedBy { it.estimatedDistanceCm }
        val closestHuman = humans.firstOrNull()

        val statusSummary = when {
            closestHuman != null && nonHumanObstacles.isNotEmpty() -> {
                val obs = nonHumanObstacles.first()
                "Human (${formatMeters(closestHuman.estimatedDistanceCm)}) & ${obs.label} (${obs.sector}, ${formatMeters(obs.estimatedDistanceCm)})"
            }
            closestHuman != null -> {
                "Human detected (${closestHuman.sector}, ${formatMeters(closestHuman.estimatedDistanceCm)})"
            }
            nonHumanObstacles.isNotEmpty() -> {
                val obs = nonHumanObstacles.first()
                "⚠️ Obstacle: ${obs.label} (${obs.sector}, ${formatMeters(obs.estimatedDistanceCm)})"
            }
            else -> "Clear"
        }

        return SceneObstacleSummary(
            humanDetected = closestHuman != null,
            closestHuman = closestHuman,
            obstacles = nonHumanObstacles,
            statusSummary = statusSummary
        )
    }

    fun buildDetection(
        label: String,
        confidence: Float,
        top: Float,
        left: Float,
        bottom: Float,
        right: Float
    ): DetectedObstacle {
        val centerX = ((left + right) * 0.5f).coerceIn(0f, 1f).toDouble()
        val boxHeight = max(0.05f, bottom - top).toDouble()
        val boxWidth = max(0.05f, right - left).toDouble()
        val isHuman = label.equals("person", ignoreCase = true)

        val sector = when {
            centerX < 0.36 -> "Left"
            centerX > 0.64 -> "Right"
            else -> "Center"
        }
        val bearingDeg = ((0.5 - centerX) / 0.5).coerceIn(-1.0, 1.0) * (HORIZONTAL_FOV_DEG / 2.0)

        // Approximate monocular distance from bounding-box height (humans ~165cm, generic obstacles ~75cm)
        val estimatedDistanceCm = if (isHuman) {
            (115.0 / boxHeight).coerceIn(25.0, 450.0)
        } else {
            val sizeProxy = max(boxHeight, boxWidth * 0.85)
            (70.0 / sizeProxy).coerceIn(12.0, 400.0)
        }

        return DetectedObstacle(
            label = label,
            confidence = confidence,
            isHuman = isHuman,
            sector = sector,
            bearingDeg = bearingDeg,
            estimatedDistanceCm = estimatedDistanceCm
        )
    }

    private fun formatMeters(cm: Double): String {
        val meters = cm / 100.0
        return String.format("%.1fm", meters)
    }
}

/**
 * On-device TensorFlow Lite object detector (`ssd_mobilenet_v1.tflite` + `coco_labelmap.txt`)
 * that detects humans (`person`) and 79 other obstacle types (chairs, tables, bags, etc.)
 * on Android 6.0 (API 23+).
 */
class ObstacleObjectDetector(
    private val context: Context,
    private val numThreads: Int = 2
) {
    private var interpreter: Interpreter? = null
    private var labels: List<String> = emptyList()
    private var initialized = false

    private val pixelsBuffer = IntArray(INPUT_SIZE * INPUT_SIZE)
    private var inputBuffer: ByteBuffer? = null

    private val outputLocations = Array(1) { Array(MAX_RESULTS) { FloatArray(4) } }
    private val outputClasses = Array(1) { FloatArray(MAX_RESULTS) }
    private val outputScores = Array(1) { FloatArray(MAX_RESULTS) }
    private val outputNumDetections = FloatArray(1)

    fun detectBitmap(uprightBitmap: Bitmap): SceneObstacleSummary {
        ensureLoaded()
        val interp = interpreter ?: return ObstacleSummaryBuilder.summarizeDetections(emptyList())

        val scaled = if (uprightBitmap.width == INPUT_SIZE && uprightBitmap.height == INPUT_SIZE) {
            uprightBitmap
        } else {
            Bitmap.createScaledBitmap(uprightBitmap, INPUT_SIZE, INPUT_SIZE, true)
        }
        scaled.getPixels(pixelsBuffer, 0, INPUT_SIZE, 0, 0, INPUT_SIZE, INPUT_SIZE)
        if (scaled !== uprightBitmap) {
            scaled.recycle()
        }

        val buf = inputBuffer ?: ByteBuffer.allocateDirect(INPUT_SIZE * INPUT_SIZE * 3)
            .order(ByteOrder.nativeOrder())
            .also { inputBuffer = it }
        buf.rewind()
        for (px in pixelsBuffer) {
            buf.put(((px shr 16) and 0xFF).toByte())
            buf.put(((px shr 8) and 0xFF).toByte())
            buf.put((px and 0xFF).toByte())
        }
        buf.rewind()

        val inputs = arrayOf<Any>(buf)
        val outputs = HashMap<Int, Any>(4).apply {
            put(0, outputLocations)
            put(1, outputClasses)
            put(2, outputScores)
            put(3, outputNumDetections)
        }

        return try {
            interp.runForMultipleInputsOutputs(inputs, outputs)
            val count = outputNumDetections[0].toInt().coerceIn(0, MAX_RESULTS)
            val detected = ArrayList<DetectedObstacle>(count)
            for (i in 0 until count) {
                val score = outputScores[0][i]
                if (score < MIN_SCORE) continue
                // COCO quantized labelmap.txt has "???" at line 0, so classId 0 maps to index 1
                val labelIdx = outputClasses[0][i].toInt() + 1
                val label = labels.getOrNull(labelIdx)?.trim().orEmpty()
                if (label.isEmpty() || label == "???") continue

                val box = outputLocations[0][i]
                detected.add(
                    ObstacleSummaryBuilder.buildDetection(
                        label = label,
                        confidence = score,
                        top = box[0],
                        left = box[1],
                        bottom = box[2],
                        right = box[3]
                    )
                )
            }
            ObstacleSummaryBuilder.summarizeDetections(detected)
        } catch (t: Throwable) {
            Log.w(TAG, "Obstacle object detection failed: ${t.message}")
            ObstacleSummaryBuilder.summarizeDetections(emptyList())
        }
    }

    private fun ensureLoaded() {
        if (initialized) return
        initialized = true
        try {
            val assetList = context.assets.list("")?.toSet().orEmpty()
            if (MODEL_ASSET_PATH !in assetList || LABELS_ASSET_PATH !in assetList) {
                Log.w(TAG, "Missing $MODEL_ASSET_PATH or $LABELS_ASSET_PATH in assets")
                return
            }
            labels = context.assets.open(LABELS_ASSET_PATH).bufferedReader().useLines { lines ->
                lines.map { it.trim() }.toList()
            }
            val options = Interpreter.Options().apply { setNumThreads(numThreads) }
            interpreter = Interpreter(loadAssetModel(MODEL_ASSET_PATH), options)
            Log.i(TAG, "Loaded $MODEL_ASSET_PATH (${labels.size} labels)")
        } catch (t: Throwable) {
            Log.w(TAG, "Failed to load $MODEL_ASSET_PATH: ${t.message}")
            interpreter = null
        }
    }

    private fun loadAssetModel(assetName: String): MappedByteBuffer {
        context.assets.openFd(assetName).use { fd ->
            FileInputStream(fd.fileDescriptor).use { fis ->
                return fis.channel.map(
                    FileChannel.MapMode.READ_ONLY,
                    fd.startOffset,
                    fd.declaredLength
                )
            }
        }
    }

    fun close() {
        try {
            interpreter?.close()
        } catch (_: Throwable) {
        }
        interpreter = null
    }

    companion object {
        private const val TAG = "ObstacleObjectDetector"
        private const val INPUT_SIZE = 300
        private const val MAX_RESULTS = 10
        private const val MIN_SCORE = 0.52f
        const val MODEL_ASSET_PATH = "ssd_mobilenet_v1.tflite"
        const val LABELS_ASSET_PATH = "coco_labelmap.txt"
    }
}
