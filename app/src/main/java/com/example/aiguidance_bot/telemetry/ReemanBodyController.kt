package com.example.aiguidance_bot.telemetry

import android.os.IBinder
import android.os.Parcel
import android.util.Log
import kotlinx.coroutines.delay

/**
 * Pure Kotlin packet framing & side-selection helpers for Reeman Bigman (`RMB102_6MIC`)
 * upper-body control over `android.service.reeman.IReemanService` (`send_to_ttys4`).
 */
object ReemanBodyProtocol {
    const val SERVICE_NAME = "reeman"
    const val INTERFACE_TOKEN = "android.service.reeman.IReemanService"
    const val TRANSACTION_SEND_TO_TTYS4 = 18

    const val GROUP_HEAD = 0x01
    const val GROUP_LEFT_ARM = 0x02
    const val GROUP_RIGHT_ARM = 0x03

    const val HEAD_CODE_HORIZONTAL = 2
    const val HEAD_CODE_VERTICAL = 1
    const val HEAD_MODE_ABSOLUTE = 2

    // Verified on RMB102_6MIC factory RSDemo app (com.reeman.rsdemo):
    const val ACTION_MOVE_ARMS_AND_HEAD = 2   // "组合动作-活动筋骨" (moves head & both arms)
    const val ACTION_RESET_HEAD = 14          // "头部复位"
    const val ACTION_RESET_HEAD_AND_ARMS = 20 // "头部手臂复位"

    /**
     * Wraps [payload] with Reeman `byte2BH` framing:
     * `[0xAA, 0x55, payload.size, ...payload, xor(payload)]`.
     */
    fun framePacket(payload: ByteArray): ByteArray {
        val out = ByteArray(payload.size + 4)
        out[0] = 0xAA.toByte()
        out[1] = 0x55.toByte()
        out[2] = payload.size.toByte()
        var xor = 0
        for (i in payload.indices) {
            out[3 + i] = payload[i]
            xor = xor xor (payload[i].toInt() and 0xFF)
        }
        out[out.size - 1] = xor.toByte()
        return out
    }

    /**
     * Builds `combinedActionTtyS4(actionType)` payload: `[0x03, 0x81, actionType, 0x00]`.
     */
    fun buildCombinedActionPayload(actionType: Int): ByteArray =
        byteArrayOf(0x03, 0x81.toByte(), actionType.toByte(), 0x00)

    /**
     * Builds `headControlTtyS4(codeT, modeT, angle, speed)` payload:
     * `[0x06, 0x84, codeT, modeT, angle, speed, 0x00]`.
     */
    fun buildHeadControlPayload(codeT: Int, modeT: Int, angle: Int, speed: Int): ByteArray =
        byteArrayOf(
            0x06,
            0x84.toByte(),
            codeT.toByte(),
            modeT.toByte(),
            angle.toByte(),
            speed.toByte(),
            0x00
        )

    /**
     * Builds a `PoseSetting` joint target payload: `[0x05, 0x89, group, motor, angle, 0x00]`.
     */
    fun buildJointPosePayload(group: Int, motor: Int, angle: Int): ByteArray =
        byteArrayOf(
            0x05,
            0x89.toByte(),
            group.toByte(),
            motor.toByte(),
            angle.toByte(),
            0x00
        )

    /**
     * Builds the `PoseSetting` commit/execute payload: `[0x03, 0x89, 0xFF, 0x00]`.
     */
    fun buildCommitPosePayload(): ByteArray =
        byteArrayOf(0x03, 0x89.toByte(), 0xFF.toByte(), 0x00)

    /**
     * Determines whether an Info Point lies to the `"left"` or `"right"` of the robot's path.
     * Defaults to `"right"` when collinear or degenerate.
     */
    fun chooseHandSide(legDx: Double, legDy: Double, toInfoX: Double, toInfoY: Double): String {
        val cross = legDx * toInfoY - legDy * toInfoX
        return if (cross > 1e-6) "left" else "right"
    }
}

/**
 * Direct Binder controller for the Reeman Bigman Android board's built-in `reeman` system
 * service (`IReemanService.send_to_ttys4`). Safely no-ops on devices without that service.
 */
object ReemanBodyController {

    private const val TAG = "ReemanBody"
    private const val UART_STEP_DELAY_MS = 80L

    private fun getReemanBinder(): IBinder? = runCatching {
        val sm = Class.forName("android.os.ServiceManager")
        val getService = sm.getMethod("getService", String::class.java)
        getService.invoke(null, ReemanBodyProtocol.SERVICE_NAME) as? IBinder
    }.onFailure { err ->
        Log.e(TAG, "Failed to look up '${ReemanBodyProtocol.SERVICE_NAME}' service", err)
    }.getOrNull()

    fun isAvailable(): Boolean = getReemanBinder() != null

    fun sendTtyS4(payload: ByteArray): Boolean {
        val binder = getReemanBinder()
        if (binder == null) {
            Log.w(TAG, "Reeman Binder service '${ReemanBodyProtocol.SERVICE_NAME}' not available on this device")
            return false
        }
        val framed = ReemanBodyProtocol.framePacket(payload)
        val data = Parcel.obtain()
        val reply = Parcel.obtain()
        return try {
            data.writeInterfaceToken(ReemanBodyProtocol.INTERFACE_TOKEN)
            data.writeByteArray(framed)
            val ok = binder.transact(ReemanBodyProtocol.TRANSACTION_SEND_TO_TTYS4, data, reply, 0)
            reply.readException()
            val ret = reply.readInt()
            Log.i(TAG, "sendTtyS4 ok=$ok ret=$ret bytes=${framed.joinToString(" ") { "%02X".format(it) }}")
            true
        } catch (err: Throwable) {
            Log.e(TAG, "sendTtyS4 failed", err)
            false
        } finally {
            reply.recycle()
            data.recycle()
        }
    }

    fun sendCombinedAction(actionType: Int): Boolean =
        sendTtyS4(ReemanBodyProtocol.buildCombinedActionPayload(actionType))

    fun moveHead(codeT: Int, modeT: Int, angle: Int, speed: Int = 50): Boolean =
        sendTtyS4(ReemanBodyProtocol.buildHeadControlPayload(codeT, modeT, angle, speed))

    fun setJointAngle(group: Int, motor: Int, angle: Int): Boolean =
        sendTtyS4(ReemanBodyProtocol.buildJointPosePayload(group, motor, angle))

    fun commitPose(): Boolean =
        sendTtyS4(ReemanBodyProtocol.buildCommitPosePayload())

    /**
     * Triggers the hardware-verified `RSDemo` combined action (`组合动作-活动筋骨`, ID `2`)
     * to move the head and both arms, waits for [durationMs] without sending interrupting
     * `moveHead` commands, then calls `头部手臂复位` (ID `20`) to return to neutral.
     */
    suspend fun performSpeakingGesture(side: String, durationMs: Long = 5_000L): Boolean {
        if (!isAvailable()) {
            Log.w(TAG, "Skipping speaking gesture (side=$side): reeman service unavailable")
            return false
        }
        Log.i(TAG, "Starting verified speaking gesture side=$side action=${ReemanBodyProtocol.ACTION_MOVE_ARMS_AND_HEAD} durationMs=$durationMs")

        // 1. Trigger hardware-verified combined action alone (do NOT preempt it with moveHead)
        sendCombinedAction(ReemanBodyProtocol.ACTION_MOVE_ARMS_AND_HEAD)

        val safeDuration = durationMs.coerceAtLeast(1_500L)
        delay(safeDuration)

        // 2. Reset head & both arms cleanly to neutral
        sendCombinedAction(ReemanBodyProtocol.ACTION_RESET_HEAD_AND_ARMS)
        return true
    }
}
