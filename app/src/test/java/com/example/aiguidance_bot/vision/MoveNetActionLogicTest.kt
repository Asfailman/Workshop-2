package com.example.aiguidance_bot.vision

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MoveNetActionLogicTest {

    private fun makeNeutralPose(
        leftWristX: Float = 0.62f,
        leftWristY: Float = 0.65f,
        rightWristX: Float = 0.38f,
        rightWristY: Float = 0.65f,
        shoulderSpan: Float = 0.36f
    ): List<PoseKeypoint> {
        val half = shoulderSpan / 2f
        val kp = MutableList(PoseActionAnalyzer.NUM_KEYPOINTS) { PoseKeypoint(0.5f, 0.5f, 0.9f) }
        kp[PoseActionAnalyzer.KP_NOSE] = PoseKeypoint(y = 0.25f, x = 0.50f, score = 0.95f)
        kp[PoseActionAnalyzer.KP_LEFT_SHOULDER] = PoseKeypoint(y = 0.40f, x = 0.50f + half, score = 0.95f)
        kp[PoseActionAnalyzer.KP_RIGHT_SHOULDER] = PoseKeypoint(y = 0.40f, x = 0.50f - half, score = 0.95f)
        kp[PoseActionAnalyzer.KP_LEFT_ELBOW] = PoseKeypoint(y = 0.52f, x = 0.50f + half, score = 0.90f)
        kp[PoseActionAnalyzer.KP_RIGHT_ELBOW] = PoseKeypoint(y = 0.52f, x = 0.50f - half, score = 0.90f)
        kp[PoseActionAnalyzer.KP_LEFT_WRIST] = PoseKeypoint(y = leftWristY, x = leftWristX, score = 0.90f)
        kp[PoseActionAnalyzer.KP_RIGHT_WRIST] = PoseKeypoint(y = rightWristY, x = rightWristX, score = 0.90f)
        kp[PoseActionAnalyzer.KP_LEFT_HIP] = PoseKeypoint(y = 0.70f, x = 0.50f + half * 0.8f, score = 0.90f)
        kp[PoseActionAnalyzer.KP_RIGHT_HIP] = PoseKeypoint(y = 0.70f, x = 0.50f - half * 0.8f, score = 0.90f)
        return kp
    }

    @Test
    fun `idle pose does not trigger`() {
        val analyzer = PoseActionAnalyzer()
        val idle = makeNeutralPose()
        repeat(6) {
            val res = analyzer.evaluateFrame(idle)
            assertEquals("idle", res.action)
            assertFalse(res.triggered)
        }
    }

    @Test
    fun `raised hand triggers with sliding window even if one frame drops`() {
        val analyzer = PoseActionAnalyzer()
        val raised = makeNeutralPose(rightWristY = 0.22f)
        val idle = makeNeutralPose()

        assertFalse(analyzer.evaluateFrame(raised).triggered)
        assertFalse(analyzer.evaluateFrame(idle).triggered) // 1 dropped frame should NOT reset!
        assertFalse(analyzer.evaluateFrame(raised).triggered)
        assertFalse(analyzer.evaluateFrame(raised).triggered)
        val fourthHit = analyzer.evaluateFrame(raised) // 4 hits within 6-frame window
        assertEquals(PoseActionAnalyzer.ACTION_RAISE_HAND, fourthHit.action)
        assertTrue(fourthHit.triggered)
        assertEquals(100.0, fourthHit.estimatedDistanceCm, 5.0)
    }

    @Test
    fun `empty room or wrists down rejects false-positive custom classifier`() {
        val analyzer = PoseActionAnalyzer()
        val emptyRoom = List(PoseActionAnalyzer.NUM_KEYPOINTS) { PoseKeypoint(0.5f, 0.5f, 0.1f) }
        repeat(6) {
            val res = analyzer.evaluateFrame(emptyRoom, customAction = "raise_hand", customConfidence = 0.99f)
            assertEquals("idle", res.action)
            assertFalse(res.triggered)
        }

        val wristsDown = makeNeutralPose(leftWristY = 0.72f, rightWristY = 0.72f)
        repeat(6) {
            val res = analyzer.evaluateFrame(wristsDown, customAction = "raise_hand", customConfidence = 0.90f)
            assertEquals("idle", res.action)
            assertFalse(res.triggered)
        }
    }

    @Test
    fun `waving wrist oscillation detects wave_summon`() {
        val analyzer = PoseActionAnalyzer()
        // Oscillate right wrist left <-> right at shoulder height
        val xs = listOf(0.20f, 0.36f, 0.18f, 0.38f, 0.20f, 0.36f)
        var sawWave = false
        for (x in xs) {
            val res = analyzer.evaluateFrame(makeNeutralPose(rightWristX = x, rightWristY = 0.36f))
            if (res.action == PoseActionAnalyzer.ACTION_WAVE) {
                sawWave = true
            }
        }
        assertTrue("Expected wave_summon from oscillating wrist", sawWave)
    }

    @Test
    fun `normalization outputs 34 floats centered on torso`() {
        val norm = PoseActionAnalyzer.normalizeKeypoints(makeNeutralPose())
        assertEquals(PoseActionAnalyzer.FEATURES_PER_FRAME, norm.size)
        // Nose x should be centered near 0.0
        assertEquals(0.0f, norm[0], 0.05f)
    }
}
