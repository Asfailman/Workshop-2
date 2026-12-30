package com.example.aiguidance_bot.ui

import org.json.JSONObject

enum class RobotScreenState {
    CHATBOT,
    PATROLLING,
    APPROACHING,
    RETURNING,
    CHARGING,
    SPEAKING
}

data class LoopScreenSnapshot(
    val running: Boolean,
    val mode: String,
    val returningToCharge: Boolean,
    val chargeFlag: Int
)

fun parseLoopScreenSnapshot(json: JSONObject): LoopScreenSnapshot = LoopScreenSnapshot(
    running = json.optBoolean("running", false),
    mode = json.optString("mode", ""),
    returningToCharge = json.optBoolean("returning_to_charge", false),
    chargeFlag = json.optInt("charge_flag", 0)
)

/**
 * Resolves whether the chest tablet overlay should switch states based on `/reeman/loop/status`.
 * Returns `null` when no state change is required.
 */
fun resolveOverlayStateFromLoop(
    snapshot: LoopScreenSnapshot,
    currentState: RobotScreenState,
    isInSummonedConversation: Boolean
): RobotScreenState? {
    // Backend owns the docking completion logic (handles non-zero chargeFlag states on Reeman).
    if (snapshot.returningToCharge) {
        return if (currentState == RobotScreenState.CHARGING) null else RobotScreenState.CHARGING
    }
    if (snapshot.running && snapshot.mode == "speaking") {
        if (isInSummonedConversation) return null
        return if (currentState == RobotScreenState.SPEAKING) null else RobotScreenState.SPEAKING
    }
    if (currentState == RobotScreenState.CHARGING || currentState == RobotScreenState.SPEAKING) {
        return RobotScreenState.CHATBOT
    }
    return null
}
