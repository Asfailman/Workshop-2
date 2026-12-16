package com.example.aiguidance_bot.vision

import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.max

data class HandPoint(val x: Float, val y: Float)

/**
 * Port of Kazuhito00/hand-gesture-recognition-using-mediapipe `pre_process_landmark`:
 * shifts 21 hand landmarks relative to the wrist (index 0) and normalizes by maxAbs
 * so classification is invariant to hand position, tilt, and camera distance.
 */
object KazuhitoLandmarkClassifier {

    fun preProcessLandmark(landmarks: List<HandPoint>): FloatArray {
        if (landmarks.isEmpty()) return FloatArray(0)
        val baseX = landmarks[0].x
        val baseY = landmarks[0].y
        val flat = FloatArray(landmarks.size * 2)
        var maxAbs = 0f
        for (i in landmarks.indices) {
            val dx = landmarks[i].x - baseX
            val dy = landmarks[i].y - baseY
            flat[i * 2] = dx
            flat[i * 2 + 1] = dy
            maxAbs = max(maxAbs, max(abs(dx), abs(dy)))
        }
        if (maxAbs > 1e-6f) {
            for (i in flat.indices) {
                flat[i] /= maxAbs
            }
        }
        return flat
    }

    /**
     * Rotation- and scale-invariant open-hand check on normalized Kazuhito00 landmarks:
     * requires at least 3 of 4 fingers to have tip farther from wrist than PIP joint,
     * rejecting closed fists at any tilt angle or distance.
     */
    fun isOpenHand(landmarks: List<HandPoint>): Boolean {
        if (landmarks.size < 21) return false
        val norm = preProcessLandmark(landmarks)

        fun distFromWrist(idx: Int): Double {
            val x = norm[idx * 2].toDouble()
            val y = norm[idx * 2 + 1].toDouble()
            return hypot(x, y)
        }

        var extendedFingers = 0
        val fingerPairs = arrayOf(
            8 to 6,   // index tip vs PIP
            12 to 10, // middle tip vs PIP
            16 to 14, // ring tip vs PIP
            20 to 18  // pinky tip vs PIP
        )
        for ((tip, pip) in fingerPairs) {
            if (distFromWrist(tip) > distFromWrist(pip) * 1.12) {
                extendedFingers++
            }
        }
        if (extendedFingers < 3) return false

        // Thumb also reasonably extended from wrist compared to MCP (2)
        return distFromWrist(4) > distFromWrist(2) * 1.05
    }
}
