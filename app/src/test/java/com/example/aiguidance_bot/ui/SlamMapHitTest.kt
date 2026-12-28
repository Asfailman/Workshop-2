package com.example.aiguidance_bot.ui

import com.example.aiguidance_bot.telemetry.ReemanSavedPosition
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SlamMapHitTest {

    @Test
    fun `isSingleTap returns true when movement is within slop and false for drags`() {
        assertTrue(SlamMapGestureMath.isSingleTap(0f, 0f))
        assertTrue(SlamMapGestureMath.isSingleTap(6f, 8f)) // hypot = 10 <= 12
        assertTrue(SlamMapGestureMath.isSingleTap(12f, 0f)) // boundary = 12
        assertTrue(SlamMapGestureMath.isSingleTap(-6f, -8f))

        assertFalse(SlamMapGestureMath.isSingleTap(9f, 9f)) // hypot ~ 12.73 > 12
        assertFalse(SlamMapGestureMath.isSingleTap(25f, 0f))
        assertFalse(SlamMapGestureMath.isSingleTap(0f, -13f))

        assertTrue(SlamMapGestureMath.isSingleTap(3f, 4f, slopPx = 5f))
        assertFalse(SlamMapGestureMath.isSingleTap(4f, 4f, slopPx = 5f))
    }

    @Test
    fun `findNearestPosition returns null when screenPins is empty or all pins are outside hitRadius`() {
        assertNull(SlamMapGestureMath.findNearestPosition(100f, 100f, emptyList()))

        val farPin = ReemanSavedPosition("charging_pile", 0.0, 0.0, 0.0)
        val pins = listOf(farPin to (150f to 100f)) // distance 50 > 36
        assertNull(SlamMapGestureMath.findNearestPosition(100f, 100f, pins))
    }

    @Test
    fun `findNearestPosition returns closest saved position within hitRadius`() {
        val charging = ReemanSavedPosition("charging_pile", 0.0, 0.0, 0.0)
        val pointA = ReemanSavedPosition("Point_A", 2.0, 1.0, 90.0)
        val pointB = ReemanSavedPosition("Point_B", 4.0, -1.0, 180.0)

        val pins = listOf(
            charging to (130f to 100f), // distance = 30
            pointA to (108f to 106f),   // distance = 10
            pointB to (200f to 200f)    // outside radius
        )

        val hit = SlamMapGestureMath.findNearestPosition(100f, 100f, pins)
        assertEquals(pointA, hit)

        // Exact boundary distance = 36f
        val boundaryPin = ReemanSavedPosition("Boundary", 1.0, 1.0, 0.0)
        val boundaryHit = SlamMapGestureMath.findNearestPosition(
            100f,
            100f,
            listOf(boundaryPin to (136f to 100f)),
            hitRadiusPx = 36f
        )
        assertEquals(boundaryPin, boundaryHit)
    }

    @Test
    fun `gesture math rejects non-finite inputs safely`() {
        assertFalse(SlamMapGestureMath.isSingleTap(Float.NaN, 0f))
        assertFalse(SlamMapGestureMath.isSingleTap(0f, Float.POSITIVE_INFINITY))
        assertFalse(SlamMapGestureMath.isSingleTap(0f, 0f, slopPx = -1f))

        val validPin = ReemanSavedPosition("Point_A", 1.0, 2.0, 0.0)
        val nanPin = ReemanSavedPosition("Bad", 0.0, 0.0, 0.0)
        assertNull(SlamMapGestureMath.findNearestPosition(Float.NaN, 100f, listOf(validPin to (100f to 100f))))
        assertEquals(
            validPin,
            SlamMapGestureMath.findNearestPosition(
                100f,
                100f,
                listOf(nanPin to (Float.NaN to 100f), validPin to (105f to 100f))
            )
        )
    }

    @Test
    fun `normalizeAngleRad wraps angles and guards non-finite values`() {
        assertEquals(0.0, SlamMapGestureMath.normalizeAngleRad(0.0), 1e-6)
        assertEquals(0.0, SlamMapGestureMath.normalizeAngleRad(Math.PI * 2.0), 1e-6)
        assertEquals(Math.PI / 2.0, SlamMapGestureMath.normalizeAngleRad(-Math.PI * 1.5), 1e-6)
        assertEquals(Math.PI, SlamMapGestureMath.normalizeAngleRad(-Math.PI), 1e-6)
        assertEquals(0.0, SlamMapGestureMath.normalizeAngleRad(Double.NaN), 1e-6)
        assertEquals(0.0, SlamMapGestureMath.normalizeAngleRad(Double.POSITIVE_INFINITY), 1e-6)
    }

    @Test
    fun `bearingRad computes world heading and guards zero distance or NaN`() {
        assertEquals(0.0, SlamMapGestureMath.bearingRad(0f, 0f, 1f, 0f), 1e-6)
        assertEquals(Math.PI / 2.0, SlamMapGestureMath.bearingRad(0f, 0f, 0f, 1f), 1e-6)
        assertEquals(Math.PI, kotlin.math.abs(SlamMapGestureMath.bearingRad(0f, 0f, -1f, 0f)), 1e-6)
        assertEquals(0.0, SlamMapGestureMath.bearingRad(1f, 1f, 1f, 1f), 1e-6)
        assertEquals(0.0, SlamMapGestureMath.bearingRad(Float.NaN, 0f, 1f, 1f), 1e-6)
    }
}
