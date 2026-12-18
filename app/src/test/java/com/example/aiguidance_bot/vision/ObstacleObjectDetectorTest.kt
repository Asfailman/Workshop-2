package com.example.aiguidance_bot.vision

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ObstacleObjectDetectorTest {

    @Test
    fun `summarizes human and non-human obstacle separately`() {
        val person = ObstacleSummaryBuilder.buildDetection(
            label = "person",
            confidence = 0.88f,
            top = 0.15f,
            left = 0.35f,
            bottom = 0.85f,
            right = 0.65f
        )
        val chair = ObstacleSummaryBuilder.buildDetection(
            label = "chair",
            confidence = 0.76f,
            top = 0.40f,
            left = 0.10f,
            bottom = 0.85f,
            right = 0.30f
        )

        val summary = ObstacleSummaryBuilder.summarizeDetections(listOf(person, chair))
        assertTrue(summary.humanDetected)
        assertNotNull(summary.closestHuman)
        assertEquals("person", summary.closestHuman?.label)
        assertEquals("Center", summary.closestHuman?.sector)
        assertEquals(1, summary.obstacles.size)
        assertEquals("chair", summary.obstacles[0].label)
        assertEquals("Left", summary.obstacles[0].sector)
        assertTrue(summary.statusSummary.contains("Human"))
        assertTrue(summary.statusSummary.contains("chair"))
    }

    @Test
    fun `obstacle only scene does not report humanDetected`() {
        val table = ObstacleSummaryBuilder.buildDetection(
            label = "dining table",
            confidence = 0.81f,
            top = 0.35f,
            left = 0.50f,
            bottom = 0.80f,
            right = 0.90f
        )

        val summary = ObstacleSummaryBuilder.summarizeDetections(listOf(table))
        assertFalse(summary.humanDetected)
        assertEquals(1, summary.obstacles.size)
        assertEquals("Right", summary.obstacles[0].sector)
        assertTrue(summary.statusSummary.contains("dining table"))
    }
}
