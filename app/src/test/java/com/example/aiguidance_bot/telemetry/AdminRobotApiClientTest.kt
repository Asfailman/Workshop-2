package com.example.aiguidance_bot.telemetry

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AdminRobotApiClientTest {

    @Test
    fun parseTelemetry_extractsBridgePatrolObstacleAndRecordingState() {
        val statusJson = """
            {
              "mode": "simulation",
              "bridge": { "reachable": true }
            }
        """.trimIndent()
        val patrolJson = """
            {
              "mode": "simulation",
              "state": "RUNNING",
              "active_patrol_name": "lobby_loop",
              "laps_completed": 3,
              "current_step_index": 4,
              "total_steps": 10,
              "last_error": null,
              "obstacle": {
                "blocked": true,
                "avoiding": true,
                "distance_cm": 42.5
              },
              "recording": {
                "recording": true,
                "name": "demo_path",
                "command_count": 7
              }
            }
        """.trimIndent()

        val snap = AdminRobotJsonParser.parseTelemetry(statusJson, patrolJson)

        assertTrue(snap.backendOnline)
        assertTrue(snap.bridgeOnline)
        assertEquals("simulation", snap.robotMode)
        assertEquals("RUNNING", snap.patrolState)
        assertEquals("lobby_loop", snap.activePatrolName)
        assertEquals(3, snap.lapsCompleted)
        assertEquals(4, snap.currentStepIndex)
        assertEquals(10, snap.totalSteps)
        assertTrue(snap.obstacleBlocked)
        assertTrue(snap.obstacleAvoiding)
        assertEquals(42.5, snap.obstacleDistanceCm ?: 0.0, 0.01)
        assertTrue(snap.isRecording)
        assertEquals("demo_path", snap.recordingName)
        assertEquals(7, snap.recordingCommandCount)
        assertNull(snap.lastError)
    }

    @Test
    fun parseTelemetry_handlesMissingResponsesGracefully() {
        val snap = AdminRobotJsonParser.parseTelemetry(null, null)

        assertFalse(snap.backendOnline)
        assertFalse(snap.bridgeOnline)
        assertEquals("IDLE", snap.patrolState)
        assertFalse(snap.isRecording)
    }

    @Test
    fun parsePatrolList_returnsSavedPatrolSummaries() {
        val listJson = """
            {
              "patrols": [
                { "name": "ftmk_lobby", "command_count": 14, "total_distance_m": 12.4 },
                { "name": "lab_tour", "command_count": 22, "total_distance_m": 18.0 }
              ]
            }
        """.trimIndent()

        val patrols = AdminRobotJsonParser.parsePatrolList(listJson)

        assertEquals(2, patrols.size)
        assertEquals("ftmk_lobby", patrols[0].name)
        assertEquals(14, patrols[0].commandCount)
        assertEquals(12.4, patrols[0].totalDistanceM, 0.01)
        assertEquals("lab_tour", patrols[1].name)
    }
}
