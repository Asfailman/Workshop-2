package com.example.aiguidance_bot.telemetry

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ReemanSpeedControlTest {

    @Test
    fun clampSpeedMps_clampsBoundsAndHandlesNaN() {
        assertEquals(0.1f, ReemanSpeedMath.clampSpeedMps(0.01f, 0.3f), 0.001f)
        assertEquals(0.8f, ReemanSpeedMath.clampSpeedMps(2.5f, 0.4f), 0.001f)
        assertEquals(0.3f, ReemanSpeedMath.clampSpeedMps(Float.NaN, 0.3f), 0.001f)
        assertEquals(0.4f, ReemanSpeedMath.clampSpeedMps(Float.POSITIVE_INFINITY, 0.4f), 0.001f)
    }

    @Test
    fun computeTeleopVelocity_autoScalesAngularAndZeroesStop() {
        val fwd = ReemanSpeedMath.computeTeleopVelocity("forward", 0.5f)
        assertEquals(0.5, fwd.first, 0.001)
        assertEquals(0.0, fwd.second, 0.001)

        val bwd = ReemanSpeedMath.computeTeleopVelocity("backward", 0.3f)
        assertEquals(-0.3, bwd.first, 0.001)
        assertEquals(0.0, bwd.second, 0.001)

        val leftFast = ReemanSpeedMath.computeTeleopVelocity("left", 0.6f)
        assertEquals(0.0, leftFast.first, 0.001)
        assertEquals(1.0, leftFast.second, 0.001)

        val rightSlow = ReemanSpeedMath.computeTeleopVelocity("right", 0.1f)
        assertEquals(0.0, rightSlow.first, 0.001)
        assertEquals(-0.2, rightSlow.second, 0.001)

        val stop = ReemanSpeedMath.computeTeleopVelocity("stop", 0.8f)
        assertEquals(0.0, stop.first, 0.001)
        assertEquals(0.0, stop.second, 0.001)
    }

    @Test
    fun buildNavMaxVelPayload_clampsAndSetsMaxVel() {
        val normal = ReemanSpeedMath.buildNavMaxVelPayload(0.55f)
        assertEquals(0.55, normal.getDouble("max_vel"), 0.001)

        val low = ReemanSpeedMath.buildNavMaxVelPayload(0.01f)
        assertEquals(0.1, low.getDouble("max_vel"), 0.001)

        val high = ReemanSpeedMath.buildNavMaxVelPayload(2.0f)
        assertEquals(0.8, high.getDouble("max_vel"), 0.001)
    }

    @Test
    fun buildUpdatedSpeedPolygons_preservesExistingAndReplacesGlobal() {
        val existing = JSONArray().apply {
            put(JSONObject().put("name", "laju").put("speed", 0.8).put("polygon", JSONArray()))
            put(
                JSONObject()
                    .put("name", ReemanSpeedMath.RESERVED_SPEED_POLYGON_NAME)
                    .put("speed", 0.25)
                    .put("polygon", JSONArray())
            )
        }

        val updated = ReemanSpeedMath.buildUpdatedSpeedPolygons(existing, 0.55)
        assertEquals(2, updated.length())

        val names = (0 until updated.length()).map { updated.getJSONObject(it).getString("name") }
        assertTrue(names.contains("laju"))
        assertTrue(names.contains(ReemanSpeedMath.RESERVED_SPEED_POLYGON_NAME))

        val globalPoly = (0 until updated.length())
            .map { updated.getJSONObject(it) }
            .first { it.getString("name") == ReemanSpeedMath.RESERVED_SPEED_POLYGON_NAME }
        assertEquals(0.55, globalPoly.getDouble("speed"), 0.001)
    }

    @Test
    fun buildUpdatedSpeedPolygons_handlesNullInput() {
        val updated = ReemanSpeedMath.buildUpdatedSpeedPolygons(null, 0.45)
        assertEquals(1, updated.length())
        val poly = updated.getJSONObject(0)
        assertEquals(ReemanSpeedMath.RESERVED_SPEED_POLYGON_NAME, poly.getString("name"))
        assertEquals(0.45, poly.getDouble("speed"), 0.001)
    }
}
