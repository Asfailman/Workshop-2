package com.example.aiguidance_bot.vision

import android.content.Context
import android.graphics.Bitmap
import android.util.Log
import org.tensorflow.lite.DataType
import org.tensorflow.lite.Interpreter
import java.io.FileInputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.MappedByteBuffer
import java.nio.channels.FileChannel

/**
 * On-device TensorFlow Lite runner for:
 *  1. MoveNet SinglePose Lightning (`assets/movenet_lightning.tflite`) — 17 COCO body keypoints
 *     at 192x192, fast on Android 6.0 (API 23+) ARM CPUs.
 *  2. Optional custom action classifier (`assets/custom_action_classifier.tflite` +
 *     `assets/custom_action_labels.txt`) trained in `AI/action_training/train_daman_actions.ipynb`.
 *
 * When no custom classifier asset is bundled, automatically uses [PoseActionAnalyzer]'s built-in
 * Wave / Raised-Hand / Stop detection so it works out of the box.
 */
class MoveNetActionDetector(
    private val context: Context,
    private val numThreads: Int = 4
) {
    private val analyzer = PoseActionAnalyzer()

    private val moveNetInterpreter: Interpreter by lazy {
        val options = Interpreter.Options().apply {
            setNumThreads(numThreads)
        }
        Interpreter(loadAssetModel(MOVENET_ASSET_PATH), options)
    }

    private var customInterpreter: Interpreter? = null
    private var customLabels: List<String> = emptyList()
    private var customInitialized = false

    // Reusable buffers to avoid per-frame allocations on RK3399
    private val pixelsBuffer = IntArray(INPUT_SIZE * INPUT_SIZE)
    private var uint8InputBuffer: ByteBuffer? = null
    private var float32InputBuffer: ByteBuffer? = null
    private val moveNetOutput = Array(1) { Array(1) { Array(PoseActionAnalyzer.NUM_KEYPOINTS) { FloatArray(3) } } }

    val hasCustomClassifier: Boolean
        get() {
            ensureCustomClassifierLoaded()
            return customInterpreter != null && customLabels.isNotEmpty()
        }

    fun reset() {
        analyzer.reset()
    }

    fun analyzeBitmap(uprightBitmap: Bitmap): PoseActionFrameResult {
        ensureCustomClassifierLoaded()
        val keypoints = runMoveNet(uprightBitmap)
        val seq = analyzer.pushFrameAndGetSequence(keypoints)

        var customAction: String? = null
        var customConfidence = 0f
        if (seq != null && customInterpreter != null && customLabels.isNotEmpty()) {
            val pred = runCustomClassifier(seq)
            if (pred != null) {
                customAction = pred.first
                customConfidence = pred.second
            }
        }
        return analyzer.evaluateFrame(keypoints, customAction, customConfidence)
    }

    private fun runMoveNet(source: Bitmap): List<PoseKeypoint> {
        val scaled = if (source.width == INPUT_SIZE && source.height == INPUT_SIZE) {
            source
        } else {
            Bitmap.createScaledBitmap(source, INPUT_SIZE, INPUT_SIZE, true)
        }
        scaled.getPixels(pixelsBuffer, 0, INPUT_SIZE, 0, 0, INPUT_SIZE, INPUT_SIZE)
        if (scaled !== source) {
            scaled.recycle()
        }

        val inputType = moveNetInterpreter.getInputTensor(0).dataType()
        val inputBuffer: ByteBuffer = if (inputType == DataType.FLOAT32) {
            val buf = float32InputBuffer ?: ByteBuffer.allocateDirect(INPUT_SIZE * INPUT_SIZE * 3 * 4)
                .order(ByteOrder.nativeOrder())
                .also { float32InputBuffer = it }
            buf.rewind()
            for (px in pixelsBuffer) {
                buf.putFloat(((px shr 16) and 0xFF).toFloat())
                buf.putFloat(((px shr 8) and 0xFF).toFloat())
                buf.putFloat((px and 0xFF).toFloat())
            }
            buf.rewind()
            buf
        } else {
            val buf = uint8InputBuffer ?: ByteBuffer.allocateDirect(INPUT_SIZE * INPUT_SIZE * 3)
                .order(ByteOrder.nativeOrder())
                .also { uint8InputBuffer = it }
            buf.rewind()
            for (px in pixelsBuffer) {
                buf.put(((px shr 16) and 0xFF).toByte())
                buf.put(((px shr 8) and 0xFF).toByte())
                buf.put((px and 0xFF).toByte())
            }
            buf.rewind()
            buf
        }

        moveNetInterpreter.run(inputBuffer, moveNetOutput)

        val keypoints = ArrayList<PoseKeypoint>(PoseActionAnalyzer.NUM_KEYPOINTS)
        val raw = moveNetOutput[0][0]
        for (i in 0 until PoseActionAnalyzer.NUM_KEYPOINTS) {
            keypoints.add(PoseKeypoint(y = raw[i][0], x = raw[i][1], score = raw[i][2]))
        }
        return keypoints
    }

    private fun runCustomClassifier(sequence: Array<FloatArray>): Pair<String, Float>? {
        val interpreter = customInterpreter ?: return null
        val labels = customLabels
        if (labels.isEmpty()) return null

        val input = Array(1) { sequence }
        val output = Array(1) { FloatArray(labels.size) }
        return try {
            interpreter.run(input, output)
            val probs = output[0]
            var bestIdx = 0
            var bestProb = -1f
            for (i in probs.indices) {
                if (probs[i] > bestProb) {
                    bestProb = probs[i]
                    bestIdx = i
                }
            }
            if (bestIdx in labels.indices) labels[bestIdx] to bestProb else null
        } catch (t: Throwable) {
            Log.w(TAG, "Custom TFLite classifier inference failed: ${t.message}")
            null
        }
    }

    private fun ensureCustomClassifierLoaded() {
        if (customInitialized) return
        customInitialized = true
        try {
            val assetList = context.assets.list("")?.toSet().orEmpty()
            if (CUSTOM_MODEL_ASSET_PATH !in assetList || CUSTOM_LABELS_ASSET_PATH !in assetList) {
                return
            }
            val labels = context.assets.open(CUSTOM_LABELS_ASSET_PATH).bufferedReader().useLines { lines ->
                lines.map { it.trim() }.filter { it.isNotEmpty() }.toList()
            }
            if (labels.isEmpty()) return
            val options = Interpreter.Options().apply { setNumThreads(2) }
            customInterpreter = Interpreter(loadAssetModel(CUSTOM_MODEL_ASSET_PATH), options)
            customLabels = labels
            Log.i(TAG, "Loaded custom TFLite action classifier (${labels.size} classes: $labels)")
        } catch (t: Throwable) {
            Log.w(TAG, "Custom action classifier not loaded (using MoveNet rules): ${t.message}")
            customInterpreter = null
            customLabels = emptyList()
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
            moveNetInterpreter.close()
        } catch (_: Throwable) {
        }
        try {
            customInterpreter?.close()
        } catch (_: Throwable) {
        }
        customInterpreter = null
    }

    companion object {
        private const val TAG = "MoveNetActionDetector"
        private const val INPUT_SIZE = 192
        const val MOVENET_ASSET_PATH = "movenet_lightning.tflite"
        const val CUSTOM_MODEL_ASSET_PATH = "custom_action_classifier.tflite"
        const val CUSTOM_LABELS_ASSET_PATH = "custom_action_labels.txt"
    }
}
