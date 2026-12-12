package com.example.aiguidance_bot.vision

import android.graphics.Bitmap
import kotlin.math.abs

data class ObstacleAssessment(
    val blocked: Boolean,
    val leftClear: Boolean,
    val rightClear: Boolean,
    val reason: String
)

/**
 * Lightweight camera-frame obstacle detector for the robot's chest tablet.
 * Samples center/left/right regions of CameraX Bitmaps to detect sudden close
 * obstructions (humans, staff, tables, walls) during patrol without competing
 * with [HandGestureDetector] for the camera.
 */
class ObstacleFrameAnalyzer(
    private val onObstacleChanged: (ObstacleAssessment) -> Unit
) {
    private var previousCenterLuma: IntArray? = null
    private var consecutiveBlockedHits = 0
    private var lastReportedBlocked = false

    fun reset() {
        previousCenterLuma = null
        consecutiveBlockedHits = 0
        lastReportedBlocked = false
    }

    fun analyzeBitmap(bitmap: Bitmap) {
        val w = bitmap.width
        val h = bitmap.height
        if (w < 24 || h < 24) return

        val step = 12
        val yStart = h / 4
        val yEnd = (h * 3) / 4
        val xLeftEnd = w / 3
        val xRightStart = (w * 2) / 3

        val centerValues = ArrayList<Int>(64)
        var leftEdgeSum = 0L
        var leftCount = 0
        var rightEdgeSum = 0L
        var rightCount = 0
        var centerEdgeSum = 0L
        var centerCount = 0

        var y = yStart
        while (y < yEnd) {
            var prevLuma = -1
            var x = 0
            while (x < w) {
                val px = bitmap.getPixel(x, y)
                val r = (px shr 16) and 0xFF
                val g = (px shr 8) and 0xFF
                val b = px and 0xFF
                val luma = (r * 30 + g * 59 + b * 11) / 100
                val edge = if (prevLuma >= 0) abs(luma - prevLuma) else 0
                prevLuma = luma

                when {
                    x < xLeftEnd -> {
                        leftEdgeSum += edge
                        leftCount++
                    }
                    x < xRightStart -> {
                        centerValues.add(luma)
                        centerEdgeSum += edge
                        centerCount++
                    }
                    else -> {
                        rightEdgeSum += edge
                        rightCount++
                    }
                }
                x += step
            }
            y += step
        }

        val centerArray = centerValues.toIntArray()
        val prev = previousCenterLuma
        previousCenterLuma = centerArray
        if (prev == null || prev.size != centerArray.size || centerCount == 0) return

        var diffSum = 0L
        for (i in centerArray.indices) {
            diffSum += abs(centerArray[i] - prev[i])
        }
        val meanCenterDiff = diffSum.toDouble() / centerArray.size
        val centerEdgeAvg = centerEdgeSum.toDouble() / centerCount
        val leftEdgeAvg = if (leftCount > 0) leftEdgeSum.toDouble() / leftCount else 0.0
        val rightEdgeAvg = if (rightCount > 0) rightEdgeSum.toDouble() / rightCount else 0.0

        val rawAssessment = evaluateMetrics(
            meanCenterDiff = meanCenterDiff,
            centerEdgeAvg = centerEdgeAvg,
            leftEdgeAvg = leftEdgeAvg,
            rightEdgeAvg = rightEdgeAvg
        )

        if (rawAssessment.blocked) {
            consecutiveBlockedHits++
        } else {
            consecutiveBlockedHits = 0
        }

        val confirmedBlocked = consecutiveBlockedHits >= REQUIRED_CONSECUTIVE_HITS
        if (confirmedBlocked != lastReportedBlocked) {
            lastReportedBlocked = confirmedBlocked
            onObstacleChanged(
                rawAssessment.copy(blocked = confirmedBlocked)
            )
        }
    }

    companion object {
        const val REQUIRED_CONSECUTIVE_HITS = 3
        const val CENTER_MOTION_DIFF_THRESHOLD = 28.0
        const val CLOSE_UNIFORM_SURFACE_EDGE_THRESHOLD = 4.5

        fun evaluateMetrics(
            meanCenterDiff: Double,
            centerEdgeAvg: Double,
            leftEdgeAvg: Double,
            rightEdgeAvg: Double
        ): ObstacleAssessment {
            val suddenCenterApproach = meanCenterDiff >= CENTER_MOTION_DIFF_THRESHOLD
            val closeWallOrSurface = centerEdgeAvg <= CLOSE_UNIFORM_SURFACE_EDGE_THRESHOLD
            val blocked = suddenCenterApproach || closeWallOrSurface
            val leftClear = leftEdgeAvg >= rightEdgeAvg * 0.85
            val rightClear = !leftClear || rightEdgeAvg > CLOSE_UNIFORM_SURFACE_EDGE_THRESHOLD
            val reason = when {
                suddenCenterApproach -> "center_motion_approach"
                closeWallOrSurface -> "close_uniform_obstacle"
                else -> "clear"
            }
            return ObstacleAssessment(
                blocked = blocked,
                leftClear = leftClear,
                rightClear = rightClear,
                reason = reason
            )
        }
    }
}
