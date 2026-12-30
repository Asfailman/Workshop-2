package com.example.aiguidance_bot.telemetry

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class NamedSavePointsTest {

    @Test
    fun parseLoopSavePoints_parsesEntriesAndSkipsInvalid() {
        val arr = JSONArray()
            .put(
                JSONObject()
                    .put("id", "abc123")
                    .put("name", "Morning Patrol")
                    .put("updated_at", "2026-12-30T04:00:00+00:00")
                    .put(
                        "points",
                        JSONArray().put(
                            JSONObject()
                                .put("name", "W1")
                                .put("x", 1.5)
                                .put("y", 2.5)
                                .put("theta_deg", 90.0)
                        )
                    )
            )
            .put(JSONObject().put("id", "").put("name", "Missing Id"))
            .put(JSONObject().put("id", "xyz").put("name", "   "))

        val parsed = DamanRobotController.parseLoopSavePoints(arr)
        assertEquals(1, parsed.size)
        assertEquals("abc123", parsed[0].id)
        assertEquals("Morning Patrol", parsed[0].name)
        assertEquals("2026-12-30T04:00:00+00:00", parsed[0].updatedAt)
        assertEquals(1, parsed[0].points.size)
        assertEquals("W1", parsed[0].points[0].name)
        assertEquals(1.5, parsed[0].points[0].x, 1e-6)
    }

    @Test
    fun parseSpeakingTourSavePoints_parsesPathAndInfoPoints() {
        val arr = JSONArray().put(
            JSONObject()
                .put("id", "sp1")
                .put("name", "Lab Tour")
                .put("updated_at", "2026-12-30T05:00:00+00:00")
                .put(
                    "path_points",
                    JSONArray().put(
                        JSONObject().put("name", "P1").put("x", 0.0).put("y", 1.0).put("theta_deg", 0.0)
                    )
                )
                .put(
                    "info_points",
                    JSONArray().put(
                        JSONObject()
                            .put("name", "AI Lab")
                            .put("x", 2.0)
                            .put("y", 3.0)
                            .put("speech_text", "Welcome to AI Lab")
                            .put("trigger_radius_m", 1.5)
                    )
                )
        )

        val parsed = DamanRobotController.parseSpeakingTourSavePoints(arr)
        assertEquals(1, parsed.size)
        assertEquals("sp1", parsed[0].id)
        assertEquals("Lab Tour", parsed[0].name)
        assertEquals(1, parsed[0].pathPoints.size)
        assertEquals(1, parsed[0].infoPoints.size)
        assertEquals("Welcome to AI Lab", parsed[0].infoPoints[0].speechText)
        assertEquals(1.5, parsed[0].infoPoints[0].triggerRadiusM, 1e-6)
    }

    @Test
    fun parseSavePoints_handlesNullOrEmpty() {
        assertTrue(DamanRobotController.parseLoopSavePoints(null).isEmpty())
        assertTrue(DamanRobotController.parseLoopSavePoints(JSONArray()).isEmpty())
        assertTrue(DamanRobotController.parseSpeakingTourSavePoints(null).isEmpty())
        assertTrue(DamanRobotController.parseSpeakingTourSavePoints(JSONArray()).isEmpty())
    }
}
