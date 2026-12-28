package com.example.aiguidance_bot.utils

import com.example.aiguidance_bot.data.DirectionStep
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class StepPreviewHelperTest {

    @Test
    fun buildAssetCandidates_skipsBlankImageAndNormalizesNodeId() {
        val step = DirectionStep(
            stepNumber = 1,
            nodeId = "B-B-L2-AI-LAB-1",
            type = "ARRIVE",
            title = "AI Lab 1",
            instruction = "Arrive at AI Lab 1",
            building = "Block B",
            floor = 2,
            distanceMeters = 10,
            landmark = "",
            image = ""
        )

        val candidates = StepPreviewHelper.buildAssetCandidates(step)

        assertFalse(candidates.contains("step_photos/"))
        assertEquals(
            listOf(
                "step_photos/b_b_l2_ai_lab_1.jpg",
                "step_photos/b_b_l2_ai_lab_1.png"
            ),
            candidates
        )
    }

    @Test
    fun buildAssetCandidates_stripsDuplicatePrefixFromImage() {
        val step = DirectionStep(
            stepNumber = 2,
            nodeId = "B_B_L2_AI_LAB_1",
            type = "WALK",
            title = "Corridor",
            instruction = "Walk straight",
            building = "Block B",
            floor = 2,
            distanceMeters = 15,
            landmark = "",
            image = "step_photos/custom_view.jpg"
        )

        val candidates = StepPreviewHelper.buildAssetCandidates(step)

        assertTrue(candidates.contains("step_photos/custom_view.jpg"))
        assertTrue(candidates.contains("step_photos/custom_view.png"))
        assertFalse(candidates.any { it.contains("step_photos/step_photos/") })
    }
}
