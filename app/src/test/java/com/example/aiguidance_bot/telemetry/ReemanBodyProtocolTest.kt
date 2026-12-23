package com.example.aiguidance_bot.telemetry

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class ReemanBodyProtocolTest {

    @Test
    fun framePacket_wrapsHeaderLengthPayloadAndXorChecksum() {
        val payload = ReemanBodyProtocol.buildCombinedActionPayload(14)
        // [0x03, 0x81, 0x0E, 0x00] -> xor = 0x03 ^ 0x81 ^ 0x0E ^ 0x00 = 0x8C
        val framed = ReemanBodyProtocol.framePacket(payload)
        assertArrayEquals(
            byteArrayOf(
                0xAA.toByte(),
                0x55.toByte(),
                0x04,
                0x03,
                0x81.toByte(),
                0x0E,
                0x00,
                0x8C.toByte()
            ),
            framed
        )
    }

    @Test
    fun headAndJointPayloads_matchPoseSettingAndRsDemoFormat() {
        val head = ReemanBodyProtocol.buildHeadControlPayload(
            ReemanBodyProtocol.HEAD_CODE_HORIZONTAL,
            ReemanBodyProtocol.HEAD_MODE_ABSOLUTE,
            -22,
            50
        )
        assertArrayEquals(
            byteArrayOf(0x06, 0x84.toByte(), 2, 2, (-22).toByte(), 50, 0),
            head
        )
        val joint = ReemanBodyProtocol.buildJointPosePayload(ReemanBodyProtocol.GROUP_LEFT_ARM, 2, 55)
        assertArrayEquals(
            byteArrayOf(0x05, 0x89.toByte(), 2, 2, 55, 0),
            joint
        )
        val commit = ReemanBodyProtocol.buildCommitPosePayload()
        assertArrayEquals(
            byteArrayOf(0x03, 0x89.toByte(), 0xFF.toByte(), 0),
            commit
        )
    }

    @Test
    fun chooseHandSide_picksLeftOrRightRelativeToPathDirection() {
        // Walking east (+1, 0), info north (0, +1) -> left side
        assertEquals("left", ReemanBodyProtocol.chooseHandSide(1.0, 0.0, 0.0, 1.0))
        // Walking east (+1, 0), info south (0, -1) -> right side
        assertEquals("right", ReemanBodyProtocol.chooseHandSide(1.0, 0.0, 0.0, -1.0))
        // Collinear -> defaults to right
        assertEquals("right", ReemanBodyProtocol.chooseHandSide(1.0, 0.0, 2.0, 0.0))
    }

    @Test
    fun combinedActionIds_matchRsDemoButtons() {
        assertEquals(18, ReemanBodyProtocol.TRANSACTION_SEND_TO_TTYS4)
        assertArrayEquals(
            byteArrayOf(0x03, 0x81.toByte(), 0x02, 0x00),
            ReemanBodyProtocol.buildCombinedActionPayload(ReemanBodyProtocol.ACTION_MOVE_ARMS_AND_HEAD)
        )
        assertArrayEquals(
            byteArrayOf(0x03, 0x81.toByte(), 0x14, 0x00),
            ReemanBodyProtocol.buildCombinedActionPayload(ReemanBodyProtocol.ACTION_RESET_HEAD_AND_ARMS)
        )
    }
}
