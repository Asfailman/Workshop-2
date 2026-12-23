package com.example.aiguidance_bot.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MiniMapMathTest {

    @Test
    fun computeBounds_createsSquarePaddedViewportAroundPathAndRobot() {
        val path = listOf(MiniMapPoint(0f, 0f), MiniMapPoint(4f, 0f), MiniMapPoint(4f, 2f))
        val bounds = MiniMapProjection.computeBounds(path, emptyList(), MiniMapPoint(0f, 0f))

        assertTrue(bounds.span >= 4f)
        assertTrue(bounds.minX < 0f)
        assertTrue(bounds.maxX > 4f)
    }

    @Test
    fun toScreen_flipsYAxisAndCentersInsideView() {
        val bounds = MiniMapBounds(-1f, 1f, -1f, 1f)
        val (cx, cy) = MiniMapProjection.toScreen(MiniMapPoint(0f, 0f), bounds, 200f, 200f, paddingPx = 20f)
        assertEquals(100f, cx, 0.5f)
        assertEquals(100f, cy, 0.5f)

        val (_, topY) = MiniMapProjection.toScreen(MiniMapPoint(0f, 1f), bounds, 200f, 200f, paddingPx = 20f)
        val (_, botY) = MiniMapProjection.toScreen(MiniMapPoint(0f, -1f), bounds, 200f, 200f, paddingPx = 20f)
        assertTrue(topY < botY)
    }
}
