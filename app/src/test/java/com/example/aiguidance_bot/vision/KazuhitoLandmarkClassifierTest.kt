package com.example.aiguidance_bot.vision

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class KazuhitoLandmarkClassifierTest {

    private fun openHand(scale: Float = 1.0f, offsetX: Float = 0.5f, offsetY: Float = 0.5f): List<HandPoint> {
        val pts = MutableList(21) { HandPoint(offsetX, offsetY) }
        // Wrist at 0
        pts[0] = HandPoint(offsetX, offsetY)
        // Thumb: 2 -> 4
        pts[2] = HandPoint(offsetX - 0.04f * scale, offsetY - 0.04f * scale)
        pts[4] = HandPoint(offsetX - 0.10f * scale, offsetY - 0.09f * scale)
        // Index: 6 -> 8
        pts[6] = HandPoint(offsetX - 0.03f * scale, offsetY - 0.10f * scale)
        pts[8] = HandPoint(offsetX - 0.04f * scale, offsetY - 0.18f * scale)
        // Middle: 10 -> 12
        pts[10] = HandPoint(offsetX, offsetY - 0.11f * scale)
        pts[12] = HandPoint(offsetX, offsetY - 0.20f * scale)
        // Ring: 14 -> 16
        pts[14] = HandPoint(offsetX + 0.03f * scale, offsetY - 0.10f * scale)
        pts[16] = HandPoint(offsetX + 0.04f * scale, offsetY - 0.18f * scale)
        // Pinky: 18 -> 20
        pts[18] = HandPoint(offsetX + 0.06f * scale, offsetY - 0.08f * scale)
        pts[20] = HandPoint(offsetX + 0.08f * scale, offsetY - 0.14f * scale)
        return pts
    }

    @Test
    fun `preProcessLandmark is translation and scale invariant`() {
        val near = KazuhitoLandmarkClassifier.preProcessLandmark(openHand(scale = 1.0f, offsetX = 0.5f, offsetY = 0.5f))
        val far = KazuhitoLandmarkClassifier.preProcessLandmark(openHand(scale = 0.1f, offsetX = 0.2f, offsetY = 0.3f))
        assertEquals(42, near.size)
        for (i in near.indices) {
            assertEquals(near[i], far[i], 0.001f)
        }
    }

    @Test
    fun `isOpenHand detects distant small open hand and rejects closed fist`() {
        assertTrue(KazuhitoLandmarkClassifier.isOpenHand(openHand(scale = 0.08f, offsetX = 0.3f, offsetY = 0.4f)))

        val fist = openHand().toMutableList()
        // Curl all fingertips back toward wrist
        fist[8] = HandPoint(0.49f, 0.44f)
        fist[12] = HandPoint(0.50f, 0.44f)
        fist[16] = HandPoint(0.51f, 0.44f)
        fist[20] = HandPoint(0.52f, 0.45f)
        assertFalse(KazuhitoLandmarkClassifier.isOpenHand(fist))
    }
}
