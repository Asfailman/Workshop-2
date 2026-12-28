package com.example.aiguidance_bot.vision

import java.util.ArrayDeque
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max

/**
 * Single COCO body keypoint produced by MoveNet SinglePose Lightning.
 * Coordinates are normalized to [0f, 1f] in upright camera image space.
 */
data class PoseKeypoint(
    val y: Float,
    val x: Float,
    val score: Float
)

data class PoseActionFrameResult(
    val action: String,
    val confidence: Float,
    val triggered: Boolean,
    val bearingDeg: Double,
    val estimatedDistanceCm: Double,
    val statusText: String
)

/**
 * Pure-Kotlin pose normalization, sliding-window smoothing, and built-in
 * Wave / Raised-Hand / Stop recognition for MoveNet 17-keypoint output.
 *
 * The normalization math here intentionally mirrors `AI/action_training/train_daman_actions.ipynb`
 * so any custom `.tflite` classifier trained in the notebook plugs straight into Android.
 */
class PoseActionAnalyzer(
    private val sequenceLength: Int = SEQUENCE_LENGTH,
    private val windowSize: Int = HIT_WINDOW_SIZE,
    private val minHitsInWindow: Int = MIN_HITS_IN_WINDOW
) {
    private val normalizedSequence = ArrayDeque<FloatArray>(sequenceLength)
    private val leftWristXHistory = ArrayDeque<Float>(WAVE_HISTORY_SIZE)
    private val rightWristXHistory = ArrayDeque<Float>(WAVE_HISTORY_SIZE)
    private val recentActionHits = ArrayDeque<String>(windowSize)
    private var hasTriggeredCurrentAction = false
    private var lastTriggeredAction: String? = null

    fun reset() {
        normalizedSequence.clear()
        leftWristXHistory.clear()
        rightWristXHistory.clear()
        recentActionHits.clear()
        hasTriggeredCurrentAction = false
        lastTriggeredAction = null
    }

    /**
     * Pushes a new frame of 17 MoveNet keypoints and returns the normalized 34-float feature
     * vector (for optional custom `.tflite` classification).
     */
    fun pushFrameAndGetSequence(keypoints: List<PoseKeypoint>): Array<FloatArray>? {
        val norm = normalizeKeypoints(keypoints)
        if (normalizedSequence.size >= sequenceLength) {
            normalizedSequence.removeFirst()
        }
        normalizedSequence.addLast(norm)
        if (normalizedSequence.size < sequenceLength) return null
        return normalizedSequence.toTypedArray()
    }

    /**
     * Evaluates a frame using either an optional custom classifier prediction
     * (`customAction`, `customConfidence`) or the built-in MoveNet pose + wave rules.
     */
    fun evaluateFrame(
        keypoints: List<PoseKeypoint>,
        customAction: String? = null,
        customConfidence: Float = 0f
    ): PoseActionFrameResult {
        if (keypoints.size < NUM_KEYPOINTS || !hasValidPerson(keypoints)) {
            return recordHitAndBuild("idle", 0f, keypoints, "Watching — Wave or Raise Hand 👋")
        }

        val customValid = customAction != null &&
            customAction.lowercase() != "idle" &&
            customAction.lowercase() != "none" &&
            customConfidence >= CUSTOM_MIN_CONFIDENCE &&
            isActionPlausibleForPose(customAction, keypoints)

        val (detectedAction, confidence) = if (customValid) {
            customAction!! to customConfidence
        } else {
            detectBuiltInAction(keypoints)
        }

        val status = when (detectedAction) {
            ACTION_WAVE -> "Wave detected! Hold briefly... 👋"
            ACTION_RAISE_HAND -> "Raised hand detected! Coming... 🖐️"
            ACTION_BOTH_HANDS_STOP -> "Both hands raised (Stop) ✋"
            "idle" -> "Watching — Wave or Raise Hand 👋"
            else -> "Action '$detectedAction' (${(confidence * 100).toInt()}%)"
        }
        return recordHitAndBuild(detectedAction, confidence, keypoints, status)
    }

    private fun recordHitAndBuild(
        detectedAction: String,
        confidence: Float,
        keypoints: List<PoseKeypoint>,
        statusText: String
    ): PoseActionFrameResult {
        if (recentActionHits.size >= windowSize) {
            recentActionHits.removeFirst()
        }
        recentActionHits.addLast(detectedAction)

        if (detectedAction == "idle") {
            val nonIdleCount = recentActionHits.count { it != "idle" }
            if (nonIdleCount == 0) {
                hasTriggeredCurrentAction = false
                lastTriggeredAction = null
            }
            val (bearing, dist) = estimateGeometry(keypoints)
            return PoseActionFrameResult(
                action = "idle",
                confidence = 0f,
                triggered = false,
                bearingDeg = bearing,
                estimatedDistanceCm = dist,
                statusText = statusText
            )
        }

        // Count how many frames in the sliding window detected an active summon/action
        val hitsForAction = recentActionHits.count { it != "idle" }
        val shouldTrigger =
            hitsForAction >= minHitsInWindow &&
                (!hasTriggeredCurrentAction || lastTriggeredAction != detectedAction)

        if (shouldTrigger) {
            hasTriggeredCurrentAction = true
            lastTriggeredAction = detectedAction
        }

        val (bearing, dist) = estimateGeometry(keypoints)
        return PoseActionFrameResult(
            action = detectedAction,
            confidence = confidence,
            triggered = shouldTrigger,
            bearingDeg = bearing,
            estimatedDistanceCm = dist,
            statusText = statusText
        )
    }

    private fun detectBuiltInAction(kp: List<PoseKeypoint>): Pair<String, Float> {
        val leftShoulder = kp[KP_LEFT_SHOULDER]
        val rightShoulder = kp[KP_RIGHT_SHOULDER]
        val leftElbow = kp[KP_LEFT_ELBOW]
        val rightElbow = kp[KP_RIGHT_ELBOW]
        val leftWrist = kp[KP_LEFT_WRIST]
        val rightWrist = kp[KP_RIGHT_WRIST]

        val shoulderWidth = computeShoulderSpan(kp)
        if (shoulderWidth < 0.08f) return "idle" to 0f
        val hasLeftShoulder = leftShoulder.score >= MIN_KP_SCORE
        val hasRightShoulder = rightShoulder.score >= MIN_KP_SCORE

        val leftRaised = hasLeftShoulder &&
            leftWrist.score >= MIN_WRIST_SCORE &&
            leftWrist.y < leftShoulder.y - 0.06f &&
            (leftElbow.score < MIN_KP_SCORE || leftWrist.y < leftElbow.y + 0.01f)

        val rightRaised = hasRightShoulder &&
            rightWrist.score >= MIN_WRIST_SCORE &&
            rightWrist.y < rightShoulder.y - 0.06f &&
            (rightElbow.score < MIN_KP_SCORE || rightWrist.y < rightElbow.y + 0.01f)

        // Track wrist x-history while hand is raised or at shoulder level to catch waving motion
        val leftAtWaveHeight = hasLeftShoulder &&
            leftWrist.score >= MIN_KP_SCORE &&
            leftWrist.y < leftShoulder.y + 0.08f
        val rightAtWaveHeight = hasRightShoulder &&
            rightWrist.score >= MIN_KP_SCORE &&
            rightWrist.y < rightShoulder.y + 0.08f

        pushBounded(leftWristXHistory, if (leftAtWaveHeight) leftWrist.x else null)
        pushBounded(rightWristXHistory, if (rightAtWaveHeight) rightWrist.x else null)

        val waveThreshold = max(0.05f, shoulderWidth * 0.35f)
        val leftWaving = leftAtWaveHeight && isOscillating(leftWristXHistory, waveThreshold)
        val rightWaving = rightAtWaveHeight && isOscillating(rightWristXHistory, waveThreshold)

        if (leftWaving || rightWaving) {
            val conf = max(
                if (leftWaving) leftWrist.score else 0f,
                if (rightWaving) rightWrist.score else 0f
            )
            return ACTION_WAVE to conf
        }

        if (leftRaised && rightRaised) {
            return ACTION_BOTH_HANDS_STOP to ((leftWrist.score + rightWrist.score) * 0.5f)
        }

        if (leftRaised || rightRaised) {
            val conf = max(
                if (leftRaised) leftWrist.score else 0f,
                if (rightRaised) rightWrist.score else 0f
            )
            return ACTION_RAISE_HAND to conf
        }

        return "idle" to 0f
    }

    private fun pushBounded(queue: ArrayDeque<Float>, value: Float?) {
        if (value == null) {
            if (queue.isNotEmpty()) queue.removeFirst()
            return
        }
        if (queue.size >= WAVE_HISTORY_SIZE) {
            queue.removeFirst()
        }
        queue.addLast(value)
    }

    private fun isOscillating(history: ArrayDeque<Float>, minRange: Float): Boolean {
        if (history.size < 4) return false
        var minVal = Float.MAX_VALUE
        var maxVal = -Float.MAX_VALUE
        var totalPath = 0f
        var prev: Float? = null
        for (v in history) {
            if (v < minVal) minVal = v
            if (v > maxVal) maxVal = v
            if (prev != null) totalPath += abs(v - prev)
            prev = v
        }
        val span = maxVal - minVal
        // A wave moves back and forth, so total horizontal travel exceeds the span
        return span >= minRange && totalPath >= span * 1.25f
    }

    private fun hasValidPerson(kp: List<PoseKeypoint>): Boolean {
        val upperBodyHits = listOf(
            kp[KP_NOSE],
            kp[KP_LEFT_SHOULDER],
            kp[KP_RIGHT_SHOULDER]
        ).count { it.score >= MIN_PERSON_SCORE }
        return upperBodyHits >= 2
    }

    private fun isActionPlausibleForPose(action: String, kp: List<PoseKeypoint>): Boolean {
        val norm = action.lowercase()
        if (norm != ACTION_RAISE_HAND && norm != ACTION_WAVE && norm != ACTION_BOTH_HANDS_STOP) {
            return true
        }
        val ls = kp[KP_LEFT_SHOULDER]
        val rs = kp[KP_RIGHT_SHOULDER]
        val lw = kp[KP_LEFT_WRIST]
        val rw = kp[KP_RIGHT_WRIST]
        // For raise_hand / both_hands_up, wrist must be clearly ABOVE shoulder; for wave, at or above shoulder
        val margin = if (norm == ACTION_WAVE) 0.02f else -0.05f
        val leftUp = ls.score >= MIN_KP_SCORE && lw.score >= 0.32f && lw.y < ls.y + margin
        val rightUp = rs.score >= MIN_KP_SCORE && rw.score >= 0.32f && rw.y < rs.y + margin
        return if (norm == ACTION_BOTH_HANDS_STOP) (leftUp && rightUp) else (leftUp || rightUp)
    }

    companion object {
        const val NUM_KEYPOINTS = 17
        const val FEATURES_PER_FRAME = NUM_KEYPOINTS * 2 // 34 (x, y per keypoint)
        const val SEQUENCE_LENGTH = 15
        const val HIT_WINDOW_SIZE = 6
        const val MIN_HITS_IN_WINDOW = 4
        const val WAVE_HISTORY_SIZE = 8
        const val MIN_KP_SCORE = 0.30f
        const val MIN_PERSON_SCORE = 0.35f
        const val MIN_WRIST_SCORE = 0.38f
        const val CUSTOM_MIN_CONFIDENCE = 0.82f

        const val KP_NOSE = 0
        const val KP_LEFT_SHOULDER = 5
        const val KP_RIGHT_SHOULDER = 6
        const val KP_LEFT_ELBOW = 7
        const val KP_RIGHT_ELBOW = 8
        const val KP_LEFT_WRIST = 9
        const val KP_RIGHT_WRIST = 10
        const val KP_LEFT_HIP = 11
        const val KP_RIGHT_HIP = 12

        const val ACTION_WAVE = "wave_summon"
        const val ACTION_RAISE_HAND = "raise_hand"
        const val ACTION_BOTH_HANDS_STOP = "both_hands_up"

        private const val HORIZONTAL_FOV_DEG = 62.0
        // Average adult shoulder width (~40 cm) occupies ~36% of image width at 100 cm
        private const val SHOULDER_SPAN_AT_100CM = 0.36

        fun computeShoulderSpan(kp: List<PoseKeypoint>): Float {
            if (kp.size < NUM_KEYPOINTS) return 0.25f
            val ls = kp[KP_LEFT_SHOULDER]
            val rs = kp[KP_RIGHT_SHOULDER]
            if (ls.score >= MIN_KP_SCORE && rs.score >= MIN_KP_SCORE) {
                return max(0.06f, hypot((ls.x - rs.x).toDouble(), (ls.y - rs.y).toDouble()).toFloat())
            }
            return 0.25f
        }

        /**
         * Normalizes 17 MoveNet keypoints relative to the torso center and shoulder width.
         * Output layout: `[x0, y0, x1, y1, ..., x16, y16]` (34 floats).
         */
        fun normalizeKeypoints(kp: List<PoseKeypoint>): FloatArray {
            val out = FloatArray(FEATURES_PER_FRAME)
            if (kp.size < NUM_KEYPOINTS) return out

            val ls = kp[KP_LEFT_SHOULDER]
            val rs = kp[KP_RIGHT_SHOULDER]
            val lh = kp[KP_LEFT_HIP]
            val rh = kp[KP_RIGHT_HIP]

            var cx = 0.5f
            var cy = 0.5f
            var count = 0
            var sx = 0f
            var sy = 0f
            listOf(ls, rs, lh, rh).forEach { pt ->
                if (pt.score >= MIN_KP_SCORE) {
                    sx += pt.x
                    sy += pt.y
                    count += 1
                }
            }
            if (count > 0) {
                cx = sx / count
                cy = sy / count
            } else if (kp[KP_NOSE].score >= MIN_KP_SCORE) {
                cx = kp[KP_NOSE].x
                cy = kp[KP_NOSE].y
            }

            val scale = computeShoulderSpan(kp)
            for (i in 0 until NUM_KEYPOINTS) {
                val pt = kp[i]
                if (pt.score >= 0.15f) {
                    out[i * 2] = ((pt.x - cx) / scale).coerceIn(-3.0f, 3.0f)
                    out[i * 2 + 1] = ((pt.y - cy) / scale).coerceIn(-3.0f, 3.0f)
                } else {
                    out[i * 2] = 0f
                    out[i * 2 + 1] = 0f
                }
            }
            return out
        }

        fun estimateGeometry(kp: List<PoseKeypoint>): Pair<Double, Double> {
            if (kp.size < NUM_KEYPOINTS) return 0.0 to 150.0
            val ls = kp[KP_LEFT_SHOULDER]
            val rs = kp[KP_RIGHT_SHOULDER]
            val nose = kp[KP_NOSE]
            val centerX = when {
                ls.score >= MIN_KP_SCORE && rs.score >= MIN_KP_SCORE -> ((ls.x + rs.x) * 0.5).toDouble()
                nose.score >= MIN_KP_SCORE -> nose.x.toDouble()
                else -> 0.5
            }
            val normalizedOffset = ((0.5 - centerX) / 0.5).coerceIn(-1.0, 1.0)
            val bearingDeg = normalizedOffset * (HORIZONTAL_FOV_DEG / 2.0)

            val shoulderSpan = computeShoulderSpan(kp).toDouble()
            val estimatedDistanceCm = ((SHOULDER_SPAN_AT_100CM / shoulderSpan) * 100.0).coerceIn(30.0, 450.0)
            return bearingDeg to estimatedDistanceCm
        }
    }
}
