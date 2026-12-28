
package com.example.aiguidance_bot.ui

import androidx.lifecycle.LiveData
import androidx.lifecycle.MutableLiveData
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.example.aiguidance_bot.data.AssistantQueryResponse
import com.example.aiguidance_bot.data.ChatMessage
import com.example.aiguidance_bot.data.ChatRepository
import com.example.aiguidance_bot.data.DirectionStep
import com.example.aiguidance_bot.data.FtmkLocationDatabase
import com.example.aiguidance_bot.data.Sender
import com.example.aiguidance_bot.utils.CampusSpeechCorrector
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import java.io.File

class ChatViewModel(
    private val repository: ChatRepository = ChatRepository()
) : ViewModel() {

    private val _messages =
        MutableLiveData<MutableList<ChatMessage>>(mutableListOf())

    val messages: LiveData<MutableList<ChatMessage>> get() = _messages

    private val _isLoading = MutableLiveData(false)
    val isLoading: LiveData<Boolean> get() = _isLoading

    private val _isBackendOnline = MutableLiveData<Boolean?>(null)
    val isBackendOnline: LiveData<Boolean?> get() = _isBackendOnline

    var preferredLanguage: String = "auto"

    private var activeRequestJob: Job? = null

    fun stopGeneration() {
        val hadActive = activeRequestJob != null || _isLoading.value == true
        if (!hadActive) return
        val jobToCancel = activeRequestJob
        activeRequestJob = null
        jobToCancel?.cancel()
        _isLoading.value = false
        val updatedList = _messages.value ?: mutableListOf()
        updatedList.add(ChatMessage(text = "Response stopped.", sender = Sender.AI))
        _messages.value = updatedList
    }

    fun refreshBackendHealth() {
        viewModelScope.launch {
            _isBackendOnline.value = repository.checkBackendHealth()
        }
    }

    init {
        clearChat()
    }

    fun clearChat() {
        val welcomeMsg = ChatMessage(
            text = "Welcome to FAIX (Faculty of Artificial Intelligence and Cybersecurity), UTeM 👋\n\nI'm your AI Campus Guidance Assistant. Hold the mic to speak, type a question, or tap a quick suggestion below to find labs, lecture rooms, lobby food, or step-by-step directions.",
            sender = Sender.AI
        )
        _messages.value = mutableListOf(welcomeMsg)
    }

    fun appendAiGreeting(greetingText: String) {
        val updatedList = _messages.value ?: mutableListOf()
        updatedList.add(ChatMessage(text = greetingText, sender = Sender.AI))
        _messages.value = updatedList
    }

    fun appendUserMessage(userText: String) {
        val updatedList = _messages.value ?: mutableListOf()
        updatedList.add(ChatMessage(text = userText, sender = Sender.USER))
        _messages.value = updatedList
    }

    private fun createAiMessage(
        userQuery: String,
        response: AssistantQueryResponse
    ): ChatMessage {
        val reply = response.reply
        val routeInfo = response.route_info
        val room = FtmkLocationDatabase.findRoomByBackendId(response.destination_id)
            ?: routeInfo?.destination?.let { FtmkLocationDatabase.findRoomByQuery(it) }
            ?: response.entities?.destination?.let { FtmkLocationDatabase.findRoomByQuery(it) }
            ?: FtmkLocationDatabase.findRoomByQuery(userQuery)
            ?: FtmkLocationDatabase.findRoomByQuery(reply)
        val steps = routeInfo?.steps?.map { dto ->
            DirectionStep(
                stepNumber = dto.step_number,
                nodeId = dto.node_id,
                type = dto.type,
                title = dto.title,
                instruction = dto.instruction,
                building = dto.building,
                floor = dto.floor,
                distanceMeters = dto.distance_meters,
                landmark = dto.landmark,
                image = dto.image
            )
        }?.takeIf { it.isNotEmpty() }

        val routeTitle = if (routeInfo?.start != null && routeInfo.destination != null) {
            "${routeInfo.start} → ${routeInfo.destination}"
        } else {
            null
        }

        val rawStart = routeInfo?.start?.trim()
        val resolvedStartRoom = rawStart
            ?.takeIf { !it.equals("Main Entrance", ignoreCase = true) && !it.equals("Main Entrance / Lobby", ignoreCase = true) }
            ?.let { FtmkLocationDatabase.findRoomByQuery(it) }
        val startRoomName = when {
            resolvedStartRoom != null -> resolvedStartRoom.nameEnglish
            !rawStart.isNullOrBlank() &&
                !rawStart.equals("Main Entrance", ignoreCase = true) &&
                !rawStart.equals("Main Entrance / Lobby", ignoreCase = true) -> rawStart
            else -> null
        }

        // Keep top bubble concise when interactive Stepper Card already displays full step-by-step route
        val displayReply = if (!steps.isNullOrEmpty() && routeTitle != null) {
            val dist = routeInfo?.total_distance ?: 0
            val mins = routeInfo?.estimated_minutes ?: 1
            "Here is your walking guide for $routeTitle (${dist}m, ~$mins min).\nTap any step below for landmark photos or open the 3D map."
        } else {
            reply
        }

        val fallbackName = response.entities?.destination ?: routeInfo?.destination
        val destId = response.destination_id?.trim().orEmpty()
        val levelFromId = Regex("_L([1-4])$", RegexOption.IGNORE_CASE)
            .find(destId)
            ?.groupValues
            ?.getOrNull(1)
            ?.toIntOrNull()
        val resolvedLevel = levelFromId ?: steps?.lastOrNull()?.floor ?: room?.level
        val isSharedMultiLevel = room?.category in setOf("Toilet", "Stairs", "Bridge")
        val displayRoomName = if (isSharedMultiLevel) {
            routeInfo?.destination?.takeIf { it.isNotBlank() }
                ?: response.entities?.destination?.takeIf { it.isNotBlank() }
                ?: room?.nameEnglish
                ?: room?.nameMalay
        } else {
            room?.nameMalay ?: fallbackName
        }
        return ChatMessage(
            text = displayReply,
            sender = Sender.AI,
            roomId = room?.id ?: response.destination_id,
            startRoomName = startRoomName,
            roomName = displayRoomName,
            roomLevel = resolvedLevel,
            roomBlock = room?.block,
            routeTitle = routeTitle,
            totalDistanceMeters = routeInfo?.total_distance,
            estimatedMinutes = routeInfo?.estimated_minutes,
            routeSteps = steps
        )
    }

    fun sendMessage(text: String) {
        if (text.isBlank()) return

        activeRequestJob?.cancel()
        val currentList = _messages.value ?: mutableListOf()
        currentList.add(ChatMessage(text = text, sender = Sender.USER))
        _messages.value = currentList
        _isLoading.value = true

        lateinit var currentJob: Job
        currentJob = viewModelScope.launch {
            try {
                val aiResponse = repository.getAiResponseDetailed(text, language = preferredLanguage)
                _isBackendOnline.value = aiResponse.intent != "offline_fallback"
                val aiMsg = createAiMessage(text, aiResponse)

                val updatedList = _messages.value ?: mutableListOf()
                updatedList.add(aiMsg)
                _messages.value = updatedList
            } catch (e: CancellationException) {
                throw e
            } finally {
                if (activeRequestJob === currentJob) {
                    activeRequestJob = null
                    _isLoading.value = false
                }
            }
        }
        activeRequestJob = currentJob
    }

    suspend fun previewVoiceAudio(wavBytes: ByteArray): String {
        val res = repository.sendVoicePreview(wavBytes, language = preferredLanguage)
        return (res.raw_transcript?.takeIf { it.isNotBlank() } ?: res.transcribed_text).orEmpty().trim()
    }

    /**
     * 2-API single-process voice pipeline:
     * 1) POST /api/v1/assistant/chat/voice (transcribe_only=true) -> Whisper STT
     * 2) POST /api/v1/assistant/query -> AI/Navigation guidance reply
     */
    fun sendVoiceAudio(audioFile: File, onFinished: (() -> Unit)? = null) {
        activeRequestJob?.cancel()
        _isLoading.value = true

        lateinit var currentJob: Job
        currentJob = viewModelScope.launch {
            try {
                // Step 1 (API 1): Transcribe voice using Whisper via /chat/voice
                val sttResponse = repository.sendVoiceAudio(
                    audioFile,
                    transcribeOnly = true,
                    language = preferredLanguage
                )
                val rawTranscribed = sttResponse.transcribed_text?.trim().orEmpty()

                if (rawTranscribed.isBlank()) {
                    val errorReply = sttResponse.reply.ifBlank {
                        "I couldn't hear or understand the audio clearly. Please try speaking again closer to the microphone!"
                    }
                    val updatedList = _messages.value ?: mutableListOf()
                    updatedList.add(ChatMessage(text = "🎤 [Voice Query]", sender = Sender.USER))
                    updatedList.add(ChatMessage(text = errorReply, sender = Sender.AI))
                    _messages.value = updatedList
                    return@launch
                }

                val userText = CampusSpeechCorrector.correctTranscript(rawTranscribed)
                    .ifBlank { rawTranscribed }

                // Show user's spoken query bubble immediately before calling /query
                val withUserList = _messages.value ?: mutableListOf()
                withUserList.add(ChatMessage(text = userText, sender = Sender.USER))
                _messages.value = withUserList

                // Step 2 (API 2): Send transcribed text to /api/v1/assistant/query
                val aiResponse = repository.getAiResponseDetailed(userText, language = preferredLanguage)
                _isBackendOnline.value = aiResponse.intent != "offline_fallback"
                val aiMsg = createAiMessage(userText, aiResponse)

                val finalList = _messages.value ?: mutableListOf()
                finalList.add(aiMsg)
                _messages.value = finalList
            } catch (e: CancellationException) {
                throw e
            } finally {
                if (activeRequestJob === currentJob) {
                    activeRequestJob = null
                    _isLoading.value = false
                }
                try {
                    if (audioFile.exists()) audioFile.delete()
                } catch (_: Exception) {}
                onFinished?.invoke()
            }
        }
        activeRequestJob = currentJob
    }
}
