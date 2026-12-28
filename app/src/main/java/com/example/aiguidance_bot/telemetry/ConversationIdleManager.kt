package com.example.aiguidance_bot.telemetry

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

data class IdleTimerState(
    val active: Boolean = false,
    val remainingSeconds: Int = 30,
    val paused: Boolean = false
)

/**
 * Process-wide 30-second idle countdown shared across MainActivity (chat) and
 * map activities (InteractiveMapActivity / FtmkMapActivity).
 */
object ConversationIdleManager {
    const val DEFAULT_IDLE_SECONDS = 30

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val _state = MutableStateFlow(IdleTimerState())
    val state: StateFlow<IdleTimerState> = _state.asStateFlow()

    private var timerJob: Job? = null
    private var onReturnTriggered: ((fromThankYou: Boolean) -> Unit)? = null

    fun setReturnHandler(handler: (fromThankYou: Boolean) -> Unit) {
        onReturnTriggered = handler
    }

    fun startOrReset(totalSeconds: Int = DEFAULT_IDLE_SECONDS) {
        timerJob?.cancel()
        _state.value = IdleTimerState(
            active = true,
            remainingSeconds = totalSeconds,
            paused = _state.value.paused
        )
        timerJob = scope.launch {
            var remaining = totalSeconds
            while (remaining > 0 && isActive && _state.value.active) {
                _state.value = _state.value.copy(remainingSeconds = remaining)
                delay(1000L)
                if (!_state.value.paused) {
                    remaining -= 1
                }
            }
            if (isActive && _state.value.active) {
                _state.value = IdleTimerState(active = false, remainingSeconds = 0, paused = false)
                onReturnTriggered?.invoke(false)
            }
        }
    }

    fun resetIfActive(totalSeconds: Int = DEFAULT_IDLE_SECONDS) {
        if (_state.value.active) {
            startOrReset(totalSeconds)
        }
    }

    fun setPaused(paused: Boolean) {
        if (_state.value.active && _state.value.paused != paused) {
            _state.value = _state.value.copy(paused = paused)
        }
    }

    fun triggerReturnNow(fromThankYou: Boolean = true) {
        if (!_state.value.active) return
        stop()
        onReturnTriggered?.invoke(fromThankYou)
    }

    fun stop() {
        timerJob?.cancel()
        timerJob = null
        _state.value = IdleTimerState(active = false, remainingSeconds = DEFAULT_IDLE_SECONDS, paused = false)
    }
}
