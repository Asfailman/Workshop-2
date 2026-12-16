package com.example.aiguidance_bot.vision

import kotlin.math.hypot
import kotlin.math.max

data class PosePoint(
    val x: Float,
    val y: Float,
    val visibility: Float = 1.0f
)

data class PoseRaiseMatch(
    val side: String,
    val bearingDeg: Double,
    val estimatedDistanceCm: Double
)

/**
 * Pure geometry evaluator for MediaPipe Pose 33-landmark output.
 * Requires an intentional high arm raise (wrist above shoulder & near/above head level,
 * elbow lifted) so people walking past the robot with arms down never trigger a false summon.
 */
object PoseRaiseMath {
    private const val IDX_NOSE = 0
    private const val IDX_LEFT_SHOULDER = 11
    private const val IDX_RIGHT_SHOULDER = 12
    private const val IDX_LEFT_ELBOW = 13
    private const val IDX_RIGHT_ELBOW = 14
    private const val IDX_LEFT_WRIST = 15
    private const val IDX_RIGHT_WRIST = 16

    private const val MIN_VISIBILITY = 0.40f
    private const val MIN_SHOULDER_SPAN = 0.015f
    private const val HORIZONTAL_FOV_DEG = 60.0
    private const val SHOULDER_SPAN_AT_100CM = 0.36

    fun evaluateRaisedArm(
        landmarks: List<PosePoint>,
        cropLeft: Float = 0f,
        cropWidth: Float = 1f,
        cropHeight: Float = 1f
    ): PoseRaiseMatch? {
        if (landmarks.size <= IDX_RIGHT_WRIST) return null

        val nose = landmarks[IDX_NOSE]
        val leftShoulder = landmarks[IDX_LEFT_SHOULDER]
        val rightShoulder = landmarks[IDX_RIGHT_SHOULDER]
        if (leftShoulder.visibility < MIN_VISIBILITY || rightShoulder.visibility < MIN_VISIBILITY) {
            return null
        }

        val shoulderSpan = hypot(
            (leftShoulder.x - rightShoulder.x).toDouble(),
            (leftShoulder.y - rightShoulder.y).toDouble()
        ).toFloat()
        if (!shoulderSpan.isFinite() || shoulderSpan < MIN_SHOULDER_SPAN) return null

        val leftRaised = isArmRaised(
            wrist = landmarks[IDX_LEFT_WRIST],
            elbow = landmarks[IDX_LEFT_ELBOW],
            shoulder = leftShoulder,
            nose = nose,
            shoulderSpan = shoulderSpan
        )
        val rightRaised = isArmRaised(
            wrist = landmarks[IDX_RIGHT_WRIST],
            elbow = landmarks[IDX_RIGHT_ELBOW],
            shoulder = rightShoulder,
            nose = nose,
            shoulderSpan = shoulderSpan
        )
        if (!leftRaised && !rightRaised) return null

        val shoulderCenterX = (cropLeft + ((leftShoulder.x + rightShoulder.x) / 2.0) * cropWidth).coerceIn(0.0, 1.0)
        val normalizedOffset = ((0.5 - shoulderCenterX) / 0.5).coerceIn(-1.0, 1.0)
        val bearingDeg = normalizedOffset * (HORIZONTAL_FOV_DEG / 2.0)
        val fullShoulderSpan = hypot(
            ((leftShoulder.x - rightShoulder.x) * cropWidth).toDouble(),
            ((leftShoulder.y - rightShoulder.y) * cropHeight).toDouble()
        )
        val estimatedDistanceCm = ((SHOULDER_SPAN_AT_100CM / max(0.015, fullShoulderSpan)) * 100.0)
            .coerceIn(50.0, 1000.0)

        val side = when {
            leftRaised && rightRaised -> "both_hands"
            leftRaised -> "left_hand"
            else -> "right_hand"
        }
        return PoseRaiseMatch(
            side = side,
            bearingDeg = bearingDeg,
            estimatedDistanceCm = estimatedDistanceCm
        )
    }

    private fun isArmRaised(
        wrist: PosePoint,
        elbow: PosePoint,
        shoulder: PosePoint,
        nose: PosePoint,
        shoulderSpan: Float
    ): Boolean {
        if (wrist.visibility < MIN_VISIBILITY || elbow.visibility < MIN_VISIBILITY) return false
        val requiredLift = max(0.008f, shoulderSpan * 0.30f)
        // Wrist must be well above shoulder and above elbow
        if (wrist.y >= shoulder.y - requiredLift) return false
        if (wrist.y >= elbow.y) return false
        // Elbow must be lifted (not hanging at waist)
        if (elbow.y > shoulder.y + shoulderSpan * 0.20f) return false
        // Hand must be raised at least to head/face height (ignores chest/phone gestures)
        if (nose.visibility >= MIN_VISIBILITY && wrist.y > nose.y + shoulderSpan * 0.20f) return false
        return true
    }
}
