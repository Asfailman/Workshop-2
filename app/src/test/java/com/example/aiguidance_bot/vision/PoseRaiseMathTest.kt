package com.example.aiguidance_bot.vision

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class PoseRaiseMathTest {

    private fun baseStandingPose(): MutableList<PosePoint> {
        val pts = MutableList(33) { PosePoint(0.5f, 0.5f, 0.9f) }
        pts[0] = PosePoint(0.50f, 0.25f, 0.95f) // nose
        pts[11] = PosePoint(0.56f, 0.36f, 0.95f) // left shoulder
        pts[12] = PosePoint(0.44f, 0.36f, 0.95f) // right shoulder (span = 0.12 -> ~300cm)
        pts[13] = PosePoint(0.58f, 0.50f, 0.95f) // left elbow down
        pts[14] = PosePoint(0.42f, 0.50f, 0.95f) // right elbow down
        pts[15] = PosePoint(0.58f, 0.62f, 0.95f) // left wrist down
        pts[16] = PosePoint(0.42f, 0.62f, 0.95f) // right wrist down
        return pts
    }

    @Test
    fun `walking person with arms down is ignored`() {
        val pts = baseStandingPose()
        assertNull(PoseRaiseMath.evaluateRaisedArm(pts))
    }

    @Test
    fun `person holding phone at chest level is ignored`() {
        val pts = baseStandingPose()
        pts[14] = PosePoint(0.42f, 0.48f, 0.95f) // elbow down
        pts[16] = PosePoint(0.47f, 0.35f, 0.95f) // wrist at chest (below nose 0.25)
        assertNull(PoseRaiseMath.evaluateRaisedArm(pts))
    }

    @Test
    fun `person raising right hand high above head is detected with bearing and distance`() {
        val pts = baseStandingPose()
        pts[14] = PosePoint(0.40f, 0.28f, 0.95f) // right elbow lifted
        pts[16] = PosePoint(0.39f, 0.14f, 0.95f) // right wrist high above nose (0.25) & shoulder (0.36)

        val match = PoseRaiseMath.evaluateRaisedArm(pts)
        assertNotNull(match)
        assertEquals("right_hand", match!!.side)
        assertEquals(0.0, match.bearingDeg, 0.5)
        assertEquals(300.0, match.estimatedDistanceCm, 5.0)
    }

    @Test
    fun `distant person at 10 meters raising hand is detected`() {
        val pts = MutableList(33) { PosePoint(0.5f, 0.5f, 0.9f) }
        pts[0] = PosePoint(0.50f, 0.46f, 0.90f) // nose
        pts[11] = PosePoint(0.518f, 0.48f, 0.90f) // left shoulder
        pts[12] = PosePoint(0.482f, 0.48f, 0.90f) // right shoulder (span = 0.036 -> ~1000cm)
        pts[13] = PosePoint(0.520f, 0.52f, 0.90f) // left elbow down
        pts[14] = PosePoint(0.475f, 0.46f, 0.90f) // right elbow lifted
        pts[15] = PosePoint(0.520f, 0.56f, 0.90f) // left wrist down
        pts[16] = PosePoint(0.474f, 0.43f, 0.90f) // right wrist raised above nose (0.46) & shoulder (0.48)

        val match = PoseRaiseMath.evaluateRaisedArm(pts)
        assertNotNull(match)
        assertEquals("right_hand", match!!.side)
        assertEquals(1000.0, match.estimatedDistanceCm, 10.0)
    }
}
