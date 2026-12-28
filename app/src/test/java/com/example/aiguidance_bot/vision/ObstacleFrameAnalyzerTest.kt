package com.example.aiguidance_bot.vision

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ObstacleFrameAnalyzerTest {

    @Test
    fun detectsSuddenCenterApproachAndPrefersClearerSide() {
        val result = ObstacleFrameAnalyzer.evaluateMetrics(
            meanCenterDiff = 35.0,
            centerEdgeAvg = 14.0,
            leftEdgeAvg = 22.0,
            rightEdgeAvg = 8.0
        )
        assertTrue(result.blocked)
        assertTrue(result.leftClear)
        assertEquals("center_motion_approach", result.reason)
    }

    @Test
    fun detectsCloseUniformWallSurface() {
        val result = ObstacleFrameAnalyzer.evaluateMetrics(
            meanCenterDiff = 2.0,
            centerEdgeAvg = 2.0,
            leftEdgeAvg = 3.0,
            rightEdgeAvg = 18.0
        )
        assertTrue(result.blocked)
        assertFalse(result.leftClear)
        assertTrue(result.rightClear)
        assertEquals("close_uniform_obstacle", result.reason)
    }

    @Test
    fun reportsClearWhenHallwayIsOpen() {
        val result = ObstacleFrameAnalyzer.evaluateMetrics(
            meanCenterDiff = 4.0,
            centerEdgeAvg = 16.0,
            leftEdgeAvg = 15.0,
            rightEdgeAvg = 14.0
        )
        assertFalse(result.blocked)
        assertEquals("clear", result.reason)
    }
}
