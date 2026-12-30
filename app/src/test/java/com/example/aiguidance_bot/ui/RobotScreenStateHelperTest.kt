package com.example.aiguidance_bot.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RobotScreenStateHelperTest {

    @Test
    fun `returning to charge when not docked switches to CHARGING`() {
        val snapshot = LoopScreenSnapshot(
            running = false,
            mode = "",
            returningToCharge = true,
            chargeFlag = 0
        )
        val result = resolveOverlayStateFromLoop(
            snapshot = snapshot,
            currentState = RobotScreenState.PATROLLING,
            isInSummonedConversation = false
        )
        assertEquals(RobotScreenState.CHARGING, result)
    }

    @Test
    fun `docked clears returningToCharge and exits CHARGING to CHATBOT`() {
        val snapshot = LoopScreenSnapshot(
            running = false,
            mode = "",
            returningToCharge = false,
            chargeFlag = 1
        )
        val result = resolveOverlayStateFromLoop(
            snapshot = snapshot,
            currentState = RobotScreenState.CHARGING,
            isInSummonedConversation = false
        )
        assertEquals(RobotScreenState.CHATBOT, result)
    }

    @Test
    fun `returningToCharge true keeps CHARGING even when chargeFlag is nonzero`() {
        val snapshot = LoopScreenSnapshot(
            running = false,
            mode = "",
            returningToCharge = true,
            chargeFlag = 1
        )
        val result = resolveOverlayStateFromLoop(
            snapshot = snapshot,
            currentState = RobotScreenState.PATROLLING,
            isInSummonedConversation = false
        )
        assertEquals(RobotScreenState.CHARGING, result)
    }

    @Test
    fun `running speaking tour switches to SPEAKING`() {
        val snapshot = LoopScreenSnapshot(
            running = true,
            mode = "speaking",
            returningToCharge = false,
            chargeFlag = 0
        )
        val result = resolveOverlayStateFromLoop(
            snapshot = snapshot,
            currentState = RobotScreenState.CHATBOT,
            isInSummonedConversation = false
        )
        assertEquals(RobotScreenState.SPEAKING, result)
    }

    @Test
    fun `stopping speaking tour exits SPEAKING to CHATBOT`() {
        val snapshot = LoopScreenSnapshot(
            running = false,
            mode = "speaking",
            returningToCharge = false,
            chargeFlag = 0
        )
        val result = resolveOverlayStateFromLoop(
            snapshot = snapshot,
            currentState = RobotScreenState.SPEAKING,
            isInSummonedConversation = false
        )
        assertEquals(RobotScreenState.CHATBOT, result)
    }

    @Test
    fun `summoned conversation blocks speaking overlay override`() {
        val snapshot = LoopScreenSnapshot(
            running = true,
            mode = "speaking",
            returningToCharge = false,
            chargeFlag = 0
        )
        val result = resolveOverlayStateFromLoop(
            snapshot = snapshot,
            currentState = RobotScreenState.CHATBOT,
            isInSummonedConversation = true
        )
        assertNull(result)
    }
}
