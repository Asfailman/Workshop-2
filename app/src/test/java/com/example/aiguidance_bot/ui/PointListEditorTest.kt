package com.example.aiguidance_bot.ui

import com.example.aiguidance_bot.telemetry.ReemanSavedPosition
import com.example.aiguidance_bot.telemetry.SpeakingInfoPoint
import org.junit.Assert.assertEquals
import org.junit.Test

class PointListEditorTest {

    @Test
    fun deleteFirstDefaultPoint_renumbersRemaining() {
        val list = listOf(
            ReemanSavedPosition("W1", 1.0, 1.0, 0.0),
            ReemanSavedPosition("W2", 2.0, 2.0, 90.0),
            ReemanSavedPosition("W3", 3.0, 3.0, 180.0)
        )
        val result = PointListEditor.deleteAndRenumberPositions(list, 0, "W")
        assertEquals(2, result.size)
        assertEquals("W1", result[0].name)
        assertEquals(2.0, result[0].x, 1e-6)
        assertEquals("W2", result[1].name)
        assertEquals(3.0, result[1].x, 1e-6)
    }

    @Test
    fun deleteFirstPoint_preservesCustomName() {
        val list = listOf(
            ReemanSavedPosition("W1", 1.0, 1.0, 0.0),
            ReemanSavedPosition("Printer", 2.0, 2.0, 0.0),
            ReemanSavedPosition("W3", 3.0, 3.0, 0.0)
        )
        val result = PointListEditor.deleteAndRenumberPositions(list, 0, "W")
        assertEquals(listOf("Printer", "W2"), result.map { it.name })
    }

    @Test
    fun movePosition_swapsAndRenumbersDefaultNames() {
        val list = listOf(
            ReemanSavedPosition("P1", 0.0, 0.0, 0.0),
            ReemanSavedPosition("P2", 4.0, 0.0, 0.0),
            ReemanSavedPosition("P3", 8.0, 0.0, 0.0)
        )
        val moved = PointListEditor.movePosition(list, 0, 1, "P")
        assertEquals(listOf("P1", "P2", "P3"), moved.map { it.name })
        assertEquals(4.0, moved[0].x, 1e-6)
        assertEquals(0.0, moved[1].x, 1e-6)

        // Out-of-bounds returns unchanged
        assertEquals(list, PointListEditor.movePosition(list, -1, 0, "P"))
        assertEquals(list, PointListEditor.movePosition(list, 0, 5, "P"))
    }

    @Test
    fun repositionAndInfoPointOperations_preserveMetadata() {
        val posList = listOf(ReemanSavedPosition("Door", 1.0, 2.0, 45.0))
        val movedPos = PointListEditor.reposition(posList, 0, 5.5, 6.5)
        assertEquals("Door", movedPos[0].name)
        assertEquals(5.5, movedPos[0].x, 1e-6)
        assertEquals(6.5, movedPos[0].y, 1e-6)
        assertEquals(45.0, movedPos[0].thetaDeg, 1e-6)

        val infoList = listOf(
            SpeakingInfoPoint("I1", 1.0, 1.0, "First"),
            SpeakingInfoPoint("I2", 2.0, 2.0, "Second"),
            SpeakingInfoPoint("CNC", 3.0, 3.0, "Third")
        )
        val deletedInfo = PointListEditor.deleteAndRenumberInfoPoints(infoList, 0, "I")
        assertEquals(listOf("I1", "CNC"), deletedInfo.map { it.name })
        assertEquals("Second", deletedInfo[0].speechText)

        val movedInfo = PointListEditor.moveInfoPoint(deletedInfo, 0, 1, "I")
        assertEquals(listOf("CNC", "I2"), movedInfo.map { it.name })

        val repoInfo = PointListEditor.repositionInfo(movedInfo, 0, 9.0, 8.0)
        assertEquals(9.0, repoInfo[0].x, 1e-6)
        assertEquals(8.0, repoInfo[0].y, 1e-6)
        assertEquals("Third", repoInfo[0].speechText)
    }
}
