package com.example.aiguidance_bot.telemetry

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DamanWaypointPlannerTest {

    @Test
    fun chunkForward_avoidsSubMinimumTailAndRespectsMax() {
        val cmds = DamanWaypointPlanner.chunkForward(1.01, speed = 250)
        assertEquals(101, cmds.sumOf { it.amount })
        assertTrue(cmds.all { it.command == "forward" && it.amount in 2..50 && it.speed == 250 })
    }

    @Test
    fun chunkTurn_splitsLargeAnglesWithinNinetyDegrees() {
        val cmds = DamanWaypointPlanner.chunkTurn(-135.0, speed = 200)
        assertEquals(listOf("left", "left"), cmds.map { it.command })
        assertEquals(135, cmds.sumOf { it.amount })
        assertTrue(cmds.all { it.amount in 1..90 })
    }

    @Test
    fun plan_convertsWaypointsAndEndsWithStop() {
        val waypoints = listOf(
            WaypointSegment("N1", segmentDistanceM = 1.2, headingDeg = 0.0),
            WaypointSegment("N2", segmentDistanceM = 0.8, headingDeg = 90.0)
        )
        val commands = DamanWaypointPlanner.plan(waypoints)
        assertEquals("stop", commands.last().command)
        assertTrue(commands.any { it.command == "right" && it.amount == 90 })
        val totalForwardCm = commands.filter { it.command == "forward" }.sumOf { it.amount }
        assertEquals(200, totalForwardCm)
    }

    @Test
    fun planClosedLoop_closesSquareAndRealignsHeading() {
        val points = listOf(
            PatrolMapPoint("A", xPct = 0.0, yPct = 0.0, floor = 1),
            PatrolMapPoint("B", xPct = 1.0, yPct = 0.0, floor = 1),
            PatrolMapPoint("C", xPct = 1.0, yPct = 1.0, floor = 1),
            PatrolMapPoint("D", xPct = 0.0, yPct = 1.0, floor = 1)
        )
        val cmds = DamanWaypointPlanner.planClosedLoop(points, pctToMeters = 1.0)
        val totalForwardCm = cmds.filter { it.command == "forward" }.sumOf { it.amount }
        assertEquals(400, totalForwardCm)

        // Four 90-degree right turns (A->B->C->D->A + final realignment back to 0 deg) = 360 deg
        val netRightDeg = cmds.sumOf {
            when (it.command) {
                "right" -> it.amount
                "left" -> -it.amount
                else -> 0
            }
        }
        assertEquals(360, netRightDeg)
    }

    @Test(expected = IllegalArgumentException::class)
    fun planClosedLoop_rejectsMultiFloorPoints() {
        val points = listOf(
            PatrolMapPoint("A", xPct = 0.0, yPct = 0.0, floor = 1),
            PatrolMapPoint("B", xPct = 1.0, yPct = 0.0, floor = 2)
        )
        DamanWaypointPlanner.planClosedLoop(points)
    }
}
