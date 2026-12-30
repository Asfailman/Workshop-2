package com.example.aiguidance_bot

import android.Manifest
import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.graphics.Color
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.text.Editable
import android.text.TextWatcher
import android.util.TypedValue
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.PopupWindow
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.example.aiguidance_bot.data.PreferencesHelper
import com.example.aiguidance_bot.data.Sender
import com.example.aiguidance_bot.telemetry.ConversationIdleManager
import com.example.aiguidance_bot.telemetry.DamanRobotController
import com.example.aiguidance_bot.telemetry.ReemanBodyController
import com.example.aiguidance_bot.telemetry.ReemanMapProjection
import com.example.aiguidance_bot.telemetry.SpeakingEvent
import com.example.aiguidance_bot.ui.ChatAdapter
import com.example.aiguidance_bot.ui.ChatViewModel
import com.example.aiguidance_bot.ui.RobotCameraActivity
import com.example.aiguidance_bot.ui.RobotEyesView
import com.example.aiguidance_bot.ui.RobotScreenState
import com.example.aiguidance_bot.ui.parseLoopScreenSnapshot
import com.example.aiguidance_bot.ui.resolveOverlayStateFromLoop
import com.example.aiguidance_bot.utils.CampusAutoCorrector
import com.example.aiguidance_bot.utils.CampusSpeechCorrector
import com.example.aiguidance_bot.utils.LanguageHelper
import com.example.aiguidance_bot.utils.SpeechSanitizer
import com.example.aiguidance_bot.utils.StepPreviewHelper
import com.example.aiguidance_bot.utils.WavRecorder
import com.example.aiguidance_bot.vision.HandGestureDetector
import com.example.aiguidance_bot.vision.HandSummonEvent
import com.example.aiguidance_bot.vision.ObstacleFrameAnalyzer
import com.example.aiguidance_bot.vision.TabletCameraStreamer
import com.google.android.material.card.MaterialCardView
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.io.File
import java.util.Locale

class MainActivity : AppCompatActivity() {

    private val chatViewModel: ChatViewModel by viewModels()
    private lateinit var chatAdapter: ChatAdapter
    private lateinit var textToSpeech: TextToSpeech
    private lateinit var etMessageInput: EditText
    private lateinit var btnVoiceInput: ImageView
    private var isApplyingAutoCorrect = false
    private lateinit var layoutAutoCorrectBar: View
    private lateinit var containerAutoCorrectChips: LinearLayout
    private var isTtsReady = false
    private var splashSpeechJob: Job? = null
    private val obstacleAnalyzer by lazy {
        ObstacleFrameAnalyzer { assessment ->
            lifecycleScope.launch {
                robotController.reportObstacle(
                    blocked = assessment.blocked,
                    source = "tablet_camera",
                    leftClear = assessment.leftClear,
                    rightClear = assessment.rightClear
                )
            }
        }
    }

    // Live Voice Capture Card views & state
    private lateinit var cardVoiceOverlay: MaterialCardView
    private lateinit var viewRecPulse: View
    private lateinit var tvVoiceStatus: TextView
    private lateinit var tvVoiceTimer: TextView
    private lateinit var tvLiveTranscript: TextView
    private lateinit var tvVoiceHint: TextView
    private var waveBars: List<View> = emptyList()

    // Real-time live speech recognition fallback
    private var speechRecognizer: SpeechRecognizer? = null
    private var isListeningSpeech: Boolean = false

    // Push-to-Talk WAV recorder + streaming Whisper preview jobs
    private val wavRecorder = WavRecorder()
    private var voiceRecordingFile: File? = null
    private var isRecordingAudio = false
    private var isHandsFreeMode = false
    private var isCancellingVoice = false
    private var recordingStartedAtMs = 0L
    private var voicePreviewJob: Job? = null
    private var voiceTimerJob: Job? = null
    private var wordRevealJob: Job? = null
    private val displayedLiveWords = mutableListOf<String>()
    private var lastPreviewByteCount = 0

    // Camera hand-up gesture watch mode + robot summon controller
    private val robotController by lazy {
        DamanRobotController(
            baseUrlProvider = { PreferencesHelper.getRobotBridgeUrl(this, BuildConfig.ROBOT_BRIDGE_URL) },
            backendBaseUrlProvider = { PreferencesHelper.getBackendUrl(this, BuildConfig.WORKSHOP_BACKEND_URL) }
        )
    }
    private var speakingTourPollJob: Job? = null
    private var cameraSummonPollJob: Job? = null
    private var summonApproachJob: Job? = null
    private var lastSpokenEventId: String? = null
    private var handGestureDetector: HandGestureDetector? = null
    private var isRobotWatchActive = false
    private var isHandlingSummon = false
    private var hasAutoStartedCameraStream = false
    private var healthCheckJob: Job? = null
    private var isInSummonedConversation = false
    private var hasAskedQuestionInSummon = false
    private var wasLoadingMessages = false
    private var lastSimPingAtMs = 0L
    private var idleReturnJob: Job? = null
    private lateinit var cardGestureWatch: MaterialCardView
    private lateinit var previewGestureCam: PreviewView
    private lateinit var tvGestureWatchStatus: TextView
    private lateinit var cardIdleTimer: MaterialCardView
    private lateinit var tvIdleTimer: TextView
    private lateinit var layoutRobotSplash: View
    private lateinit var robotEyesView: RobotEyesView
    private lateinit var tvSplashZzz: TextView
    private lateinit var layoutSplashWaveform: LinearLayout
    private lateinit var tvSplashTitle: TextView
    private lateinit var tvSplashSubtitle: TextView
    private lateinit var tvSplashBeepStatus: TextView
    private lateinit var cardSplashSpeech: MaterialCardView
    private lateinit var tvSplashSpeechLabel: TextView
    private lateinit var tvSplashSpeechText: TextView
    private lateinit var pbSplash: ProgressBar
    private lateinit var btnSplashStop: Button
    private lateinit var btnSplashOpenChat: Button

    private var currentScreenState: RobotScreenState = RobotScreenState.CHATBOT
    private var chargeBeepJob: Job? = null
    private var chargeToneGenerator: ToneGenerator? = null
    private var hasSpokenChargePrompt: Boolean = false
    private var activeSpeakingEvent: SpeakingEvent? = null
    private var waveformAnimator: ValueAnimator? = null

    private val cameraWatchPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                startRobotWatchMode()
            } else {
                Toast.makeText(
                    this,
                    "Camera permission is required for hand-up gesture watch.",
                    Toast.LENGTH_LONG
                ).show()
            }
        }

    private val cameraLauncher = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == RESULT_OK) {
            chatViewModel.sendMessage("📸 [Photo captured from Camera]")
        }
    }

    private val galleryLauncher = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == RESULT_OK && result.data != null) {
            chatViewModel.sendMessage("🖼️ [Photo uploaded from Gallery]")
        }
    }

    private val fileLauncher = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == RESULT_OK && result.data != null) {
            chatViewModel.sendMessage("📄 [Document/File uploaded]")
        }
    }

    private val speechInputLauncher = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { res ->
        if (res.resultCode == RESULT_OK && res.data != null) {
            val candidates = res.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS) ?: arrayListOf()
            val rawText = candidates.firstOrNull()?.trim()
            if (!rawText.isNullOrBlank()) {
                stopSpeech()
                val spokenText = CampusSpeechCorrector.correctTranscript(rawText)
                if (::etMessageInput.isInitialized) {
                    etMessageInput.setText(spokenText)
                    etMessageInput.setSelection(spokenText.length)
                    chatViewModel.sendMessage(spokenText)
                    etMessageInput.text.clear()
                }
            }
        }
    }

    private val micPermissionLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) {
            Toast.makeText(this, "Microphone ready — hold the mic icon to speak!", Toast.LENGTH_SHORT).show()
        } else {
            Toast.makeText(this, "Microphone permission required for voice input", Toast.LENGTH_SHORT).show()
        }
    }

    private fun initSpeechRecognizer() {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            return
        }
        try {
            speechRecognizer?.destroy()
        } catch (_: Exception) {}

        speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {
                    isListeningSpeech = true
                    updateMicUi(isListening = true)
                    if (::etMessageInput.isInitialized) {
                        etMessageInput.hint = "🎙️ Listening... Speak now"
                    }
                }

                override fun onBeginningOfSpeech() {}

                override fun onRmsChanged(rmsdB: Float) {
                    if (::btnVoiceInput.isInitialized && isListeningSpeech) {
                        val scale = 1.15f + (rmsdB.coerceIn(0f, 10f) / 40f)
                        btnVoiceInput.scaleX = scale
                        btnVoiceInput.scaleY = scale
                    }
                }

                override fun onBufferReceived(buffer: ByteArray?) {}

                override fun onEndOfSpeech() {}

                override fun onError(error: Int) {
                    isListeningSpeech = false
                    updateMicUi(isListening = false)
                    if (::etMessageInput.isInitialized) {
                        etMessageInput.hint = "Type or speak a message..."
                    }

                    val msg = when (error) {
                        SpeechRecognizer.ERROR_AUDIO -> "Audio recording error"
                        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Microphone permission required"
                        SpeechRecognizer.ERROR_NETWORK -> "Network issue for voice recognition"
                        SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "Voice network timeout"
                        SpeechRecognizer.ERROR_NO_MATCH -> "Didn't catch that. Tap mic to try again."
                        SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "No speech detected"
                        else -> null
                    }
                    if (msg != null && ::etMessageInput.isInitialized && etMessageInput.text.isNullOrBlank()) {
                        Toast.makeText(this@MainActivity, msg, Toast.LENGTH_SHORT).show()
                    }
                }

                override fun onResults(results: Bundle?) {
                    isListeningSpeech = false
                    updateMicUi(isListening = false)
                    if (::etMessageInput.isInitialized) {
                        etMessageInput.hint = "Type or speak a message..."
                        val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        val text = matches?.firstOrNull()?.trim()
                        if (!text.isNullOrBlank()) {
                            val corrected = CampusSpeechCorrector.correctTranscript(text)
                            etMessageInput.text.clear()
                            if (isInSummonedConversation && isThankYouMessage(corrected)) {
                                chatViewModel.appendUserMessage(corrected)
                                completeConversationAndReturn(fromThankYou = true)
                                return
                            }
                            if (isInSummonedConversation) {
                                hasAskedQuestionInSummon = true
                                resetConversationIdleTimer(forceSimPing = true)
                            }
                            // Auto-send as soon as user stops talking!
                            chatViewModel.sendMessage(corrected)
                        }
                    }
                }

                override fun onPartialResults(partialResults: Bundle?) {
                    resetConversationIdleTimer()
                    if (::etMessageInput.isInitialized) {
                        val matches = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        val partial = matches?.firstOrNull()?.trim()
                        if (!partial.isNullOrBlank()) {
                            // Live word-by-word streaming into the input bar!
                            val liveText = CampusSpeechCorrector.correctTranscript(partial)
                            etMessageInput.setText(liveText)
                            etMessageInput.setSelection(liveText.length)
                        }
                    }
                }

                override fun onEvent(eventType: Int, params: Bundle?) {}
            })
        }
    }

    private fun startLiveSpeechRecognition() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
            return
        }

        stopSpeech()

        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            launchVoicePrompt()
            return
        }

        if (speechRecognizer == null) {
            initSpeechRecognizer()
        }

        val speechIntent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "en-MY")
            putExtra("android.speech.extra.EXTRA_ADDITIONAL_LANGUAGES", arrayOf("en-MY", "ms-MY", "en-US"))
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
            // Snappy silence detection: finalizes speech in ~1.2s instead of waiting 4s
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 1200L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 1000L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_MINIMUM_LENGTH_MILLIS, 1000L)
        }

        try {
            speechRecognizer?.startListening(speechIntent)
            isListeningSpeech = true
            updateMicUi(isListening = true)
            if (::etMessageInput.isInitialized) {
                etMessageInput.hint = "🎙️ Listening... Speak now"
            }
        } catch (e: Exception) {
            isListeningSpeech = false
            updateMicUi(isListening = false)
            launchVoicePrompt()
        }
    }

    private fun stopLiveSpeechRecognition() {
        if (isListeningSpeech) {
            try {
                speechRecognizer?.stopListening()
            } catch (_: Exception) {}
            isListeningSpeech = false
            updateMicUi(isListening = false)
            if (::etMessageInput.isInitialized) {
                etMessageInput.hint = "Type or speak a message..."
                val currentText = etMessageInput.text.toString().trim()
                if (currentText.isNotEmpty()) {
                    chatViewModel.sendMessage(currentText)
                    etMessageInput.text.clear()
                }
            }
        }
    }

    private fun updateMicUi(isListening: Boolean) {
        if (::btnVoiceInput.isInitialized) {
            if (isListening) {
                btnVoiceInput.setColorFilter(Color.parseColor("#E53E3E"))
                btnVoiceInput.animate().scaleX(1.2f).scaleY(1.2f).setDuration(150).start()
            } else {
                btnVoiceInput.clearColorFilter()
                btnVoiceInput.animate().scaleX(1.0f).scaleY(1.0f).setDuration(150).start()
            }
        }
    }

    private fun launchVoicePrompt() {
        stopSpeech()
        val speechIntent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "en-MY")
            putExtra("android.speech.extra.EXTRA_ADDITIONAL_LANGUAGES", arrayOf("en-MY", "ms-MY", "en-US"))
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 4000L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 3000L)
            putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak campus query (e.g. 'Where is Makmal AI 2?')...")
        }
        try {
            speechInputLauncher.launch(speechIntent)
        } catch (_: Exception) {
            Toast.makeText(this, "Voice recognition unavailable on this device", Toast.LENGTH_SHORT).show()
        }
    }

    private fun dpToPx(dp: Int): Int =
        (dp * resources.displayMetrics.density).toInt().coerceAtLeast(1)

    private fun updateVoiceWaveBars(rms: Int) {
        if (waveBars.isEmpty()) return
        val level = (rms.coerceIn(0, 3500) / 3500f)
        val ratios = listOf(0.45f, 0.80f, 1.0f, 0.75f, 0.45f)
        waveBars.forEachIndexed { idx, bar ->
            val targetDp = (5 + (17f * level * ratios[idx])).toInt().coerceIn(5, 22)
            val lp = bar.layoutParams
            if (lp.height != dpToPx(targetDp)) {
                lp.height = dpToPx(targetDp)
                bar.layoutParams = lp
            }
        }
    }

    private fun animateLiveWords(latestRawText: String) {
        val targetTokens = latestRawText.trim().split(Regex("""\s+""")).filter { it.isNotBlank() }
        if (targetTokens.isEmpty()) return

        wordRevealJob?.cancel()

        // Find longest common prefix so already-shown base text updates smoothly without flicker
        var commonPrefix = 0
        while (
            commonPrefix < displayedLiveWords.size &&
            commonPrefix < targetTokens.size &&
            displayedLiveWords[commonPrefix].equals(targetTokens[commonPrefix], ignoreCase = true)
        ) {
            commonPrefix++
        }

        // Preserve any modified prefix tokens immediately, then stream remaining tokens one by one
        while (displayedLiveWords.size > commonPrefix) {
            displayedLiveWords.removeAt(displayedLiveWords.lastIndex)
        }
        val safeBase = targetTokens.take(commonPrefix)
        displayedLiveWords.clear()
        displayedLiveWords.addAll(safeBase)
        if (displayedLiveWords.isNotEmpty()) {
            tvLiveTranscript.text = displayedLiveWords.joinToString(" ")
        }

        val remaining = targetTokens.drop(commonPrefix)
        if (remaining.isEmpty()) return

        wordRevealJob = lifecycleScope.launch {
            for (word in remaining) {
                if (!isActive || !isRecordingAudio) break
                displayedLiveWords.add(word)
                tvLiveTranscript.text = displayedLiveWords.joinToString(" ")
                delay(55L)
            }
        }
    }

    private fun updateVoiceOverlayCancelState(cancelling: Boolean) {
        if (!::cardVoiceOverlay.isInitialized) return
        if (cancelling) {
            cardVoiceOverlay.strokeColor = Color.parseColor("#EF4444")
            tvVoiceStatus.text = "Release to cancel"
            tvVoiceStatus.setTextColor(Color.parseColor("#FCA5A5"))
            tvVoiceHint.text = "Release finger now to discard audio"
            tvVoiceHint.setTextColor(Color.parseColor("#EF4444"))
        } else {
            cardVoiceOverlay.strokeColor = Color.parseColor("#38BDF8")
            tvVoiceStatus.text = if (isHandsFreeMode) {
                "🎙️ Hands-free recording..."
            } else {
                "🎙️ Listening... keep holding"
            }
            tvVoiceStatus.setTextColor(Color.parseColor("#E2E8F0"))
            tvVoiceHint.text = if (isHandsFreeMode) {
                "Tap mic or Send button when finished"
            } else {
                "Release mic to send to AI   •   ◀ Slide left to cancel"
            }
            tvVoiceHint.setTextColor(Color.parseColor("#94A3B8"))
        }
    }

    private fun startVoiceCapture(handsFree: Boolean): Boolean {
        resetConversationIdleTimer()
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
            return false
        }
        if (wavRecorder.isCurrentlyRecording()) return true

        try {
            stopSpeech()
            voiceRecordingFile = File(cacheDir, "robot_voice_${System.currentTimeMillis()}.wav")
            val started = wavRecorder.startRecording(
                outputFile = voiceRecordingFile!!,
                onAmplitude = { rms ->
                    runOnUiThread {
                        if (isRecordingAudio) {
                            updateVoiceWaveBars(rms)
                            if (::btnVoiceInput.isInitialized) {
                                val boost = (rms.coerceIn(0, 4000) / 4000f) * 0.22f
                                btnVoiceInput.scaleX = 1.22f + boost
                                btnVoiceInput.scaleY = 1.22f + boost
                            }
                        }
                    }
                },
                onSilenceDetected = null // Never auto-cut mid-sentence; wait for release or explicit stop
            )
            if (!started) {
                Toast.makeText(this, "Could not access microphone", Toast.LENGTH_SHORT).show()
                return false
            }

            isRecordingAudio = true
            isHandsFreeMode = handsFree
            isCancellingVoice = false
            recordingStartedAtMs = System.currentTimeMillis()
            displayedLiveWords.clear()
            lastPreviewByteCount = 0

            if (::btnVoiceInput.isInitialized) {
                btnVoiceInput.setColorFilter(Color.parseColor("#EF4444"))
                btnVoiceInput.animate().scaleX(1.25f).scaleY(1.25f).setDuration(140).start()
            }
            if (::etMessageInput.isInitialized) {
                etMessageInput.hint = "🎙️ Listening..."
            }
            if (::cardVoiceOverlay.isInitialized) {
                tvVoiceTimer.text = "00:00"
                tvLiveTranscript.text = "Speak now — your words will appear here..."
                viewRecPulse.visibility = View.VISIBLE
                viewRecPulse.alpha = 1f
                updateVoiceOverlayCancelState(false)
                cardVoiceOverlay.visibility = View.VISIBLE
            }

            // Timer + recording pulse + 60s safety ceiling
            voiceTimerJob?.cancel()
            voiceTimerJob = lifecycleScope.launch {
                var pulseBright = true
                while (isActive && isRecordingAudio) {
                    val elapsedSec = ((System.currentTimeMillis() - recordingStartedAtMs) / 1000L).toInt()
                    val mins = elapsedSec / 60
                    val secs = elapsedSec % 60
                    tvVoiceTimer.text = String.format(Locale.US, "%02d:%02d", mins, secs)
                    pulseBright = !pulseBright
                    viewRecPulse.animate().alpha(if (pulseBright) 1.0f else 0.3f).setDuration(420).start()

                    if (elapsedSec >= 60) {
                        finishVoiceCapture(cancel = false, enforceMinHold = false)
                        break
                    }
                    delay(500L)
                }
            }

            // Single-flight live word-by-word Whisper streaming loop while user speaks
            voicePreviewJob?.cancel()
            voicePreviewJob = lifecycleScope.launch {
                delay(650L)
                while (isActive && isRecordingAudio) {
                    if (!isCancellingVoice && wavRecorder.hasSpeechDetected()) {
                        val currentBytes = wavRecorder.getCapturedPcmByteCount()
                        if (currentBytes - lastPreviewByteCount >= 3200) {
                            val snapshot = wavRecorder.getCurrentWavSnapshot()
                            if (snapshot != null) {
                                lastPreviewByteCount = currentBytes
                                val liveTranscript = chatViewModel.previewVoiceAudio(snapshot)
                                if (isActive && isRecordingAudio && liveTranscript.isNotBlank()) {
                                    animateLiveWords(liveTranscript)
                                }
                            }
                        }
                    }
                    delay(650L)
                }
            }
            return true
        } catch (e: Exception) {
            isRecordingAudio = false
            Toast.makeText(this, "Failed to start recorder: ${e.message}", Toast.LENGTH_SHORT).show()
            return false
        }
    }

    private fun finishVoiceCapture(cancel: Boolean, enforceMinHold: Boolean = true) {
        if (!isRecordingAudio && !wavRecorder.isCurrentlyRecording()) return

        voicePreviewJob?.cancel()
        voiceTimerJob?.cancel()
        wordRevealJob?.cancel()
        idleReturnJob?.cancel()

        val heldMs = System.currentTimeMillis() - recordingStartedAtMs
        val hadSpeech = wavRecorder.hasSpeechDetected()
        val file = wavRecorder.stopRecording() ?: voiceRecordingFile
        isRecordingAudio = false
        isHandsFreeMode = false
        isCancellingVoice = false

        if (::btnVoiceInput.isInitialized) {
            btnVoiceInput.clearColorFilter()
            btnVoiceInput.animate().scaleX(1.0f).scaleY(1.0f).setDuration(140).start()
        }
        updateVoiceWaveBars(0)

        if (cancel) {
            try { file?.delete() } catch (_: Exception) {}
            if (::cardVoiceOverlay.isInitialized) cardVoiceOverlay.visibility = View.GONE
            if (::etMessageInput.isInitialized) etMessageInput.hint = "Type or hold mic to speak..."
            Toast.makeText(this, "Voice recording cancelled", Toast.LENGTH_SHORT).show()
            return
        }

        if (enforceMinHold && heldMs < 350L) {
            try { file?.delete() } catch (_: Exception) {}
            if (::cardVoiceOverlay.isInitialized) cardVoiceOverlay.visibility = View.GONE
            if (::etMessageInput.isInitialized) etMessageInput.hint = "Type or hold mic to speak..."
            Toast.makeText(this, "Hold the mic button while speaking, then release to send", Toast.LENGTH_SHORT).show()
            return
        }

        if (!hadSpeech || file == null || !file.exists() || file.length() <= 1600L) {
            try { file?.delete() } catch (_: Exception) {}
            if (::cardVoiceOverlay.isInitialized) cardVoiceOverlay.visibility = View.GONE
            if (::etMessageInput.isInitialized) etMessageInput.hint = "Type or hold mic to speak..."
            Toast.makeText(this, "No voice detected. Hold mic and speak closer.", Toast.LENGTH_SHORT).show()
            return
        }

        if (::cardVoiceOverlay.isInitialized) {
            viewRecPulse.visibility = View.GONE
            cardVoiceOverlay.strokeColor = Color.parseColor("#38BDF8")
            tvVoiceStatus.text = "⚡ Cleaning speech & asking AI..."
            tvVoiceStatus.setTextColor(Color.parseColor("#38BDF8"))
            tvVoiceHint.text = "Processing your complete question now"
            tvVoiceHint.setTextColor(Color.parseColor("#94A3B8"))
        }
        if (::etMessageInput.isInitialized) {
            etMessageInput.hint = "⚡ Processing your voice..."
        }

        chatViewModel.sendVoiceAudio(file) {
            if (::cardVoiceOverlay.isInitialized) {
                cardVoiceOverlay.visibility = View.GONE
            }
            if (::etMessageInput.isInitialized && !isRecordingAudio) {
                etMessageInput.hint = "Type or hold mic to speak..."
            }
        }
    }

    private fun toggleHandsFreeAudioRecording() {
        if (wavRecorder.isCurrentlyRecording()) {
            finishVoiceCapture(cancel = false, enforceMinHold = false)
        } else {
            startVoiceCapture(handsFree = true)
        }
    }

    private fun speakText(rawText: String, utteranceId: String = "step_${System.currentTimeMillis()}") {
        val speechText = sanitizeForSpeech(rawText).take(3900)
        if (speechText.isBlank()) return
        if (isTtsReady) {
            val mode = PreferencesHelper.getLanguageMode(this)
            val targetLocale = LanguageHelper.resolveTtsLocale(mode, speechText)
            val langStatus = textToSpeech.setLanguage(targetLocale)
            if (langStatus == TextToSpeech.LANG_MISSING_DATA || langStatus == TextToSpeech.LANG_NOT_SUPPORTED) {
                textToSpeech.setLanguage(Locale.forLanguageTag(BuildConfig.SPEECH_LOCALE))
            }
            textToSpeech.speak(speechText, TextToSpeech.QUEUE_FLUSH, null, utteranceId)
        }
    }

    private fun stopSpeech() {
        if (::textToSpeech.isInitialized) textToSpeech.stop()
    }

    private val localNetworkPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (!granted) {
                Toast.makeText(
                    this,
                    "Allow local network access to reach the backend.",
                    Toast.LENGTH_LONG
                ).show()
            }
        }

    private fun requestLocalNetworkPermission() {
        if (Build.VERSION.SDK_INT < 37) return
        if (BuildConfig.WORKSHOP_BACKEND_URL.isBlank()) return
        val permission = "android.permission.ACCESS_LOCAL_NETWORK"
        if (ContextCompat.checkSelfPermission(this, permission) != PackageManager.PERMISSION_GRANTED) {
            localNetworkPermissionLauncher.launch(permission)
        }
    }

    private fun updateAutoCorrectSuggestions(text: String) {
        if (!::layoutAutoCorrectBar.isInitialized || !::containerAutoCorrectChips.isInitialized) return
        val suggestions = CampusAutoCorrector.suggest(text)
        containerAutoCorrectChips.removeAllViews()
        if (suggestions.isEmpty()) {
            layoutAutoCorrectBar.visibility = View.GONE
            return
        }

        val density = resources.displayMetrics.density
        val padH = (10 * density).toInt()
        val padV = (4 * density).toInt()
        val marginEnd = (6 * density).toInt()

        for (suggestion in suggestions) {
            val chip = TextView(this).apply {
                this.text = suggestion.label
                setTextColor(Color.parseColor("#0F172A"))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
                setBackgroundResource(R.drawable.bg_input_container)
                setPadding(padH, padV, padH, padV)
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
                ).apply {
                    this.marginEnd = marginEnd
                }
                setOnClickListener {
                    isApplyingAutoCorrect = true
                    try {
                        etMessageInput.setText(suggestion.fullText)
                        etMessageInput.setSelection(suggestion.fullText.length)
                    } finally {
                        isApplyingAutoCorrect = false
                    }
                    layoutAutoCorrectBar.visibility = View.GONE
                }
            }
            containerAutoCorrectChips.addView(chip)
        }
        layoutAutoCorrectBar.visibility = View.VISIBLE
    }

    private fun sanitizeForSpeech(input: String): String = SpeechSanitizer.sanitize(input)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContentView(R.layout.activity_main)

        initSpeechRecognizer()
        if (savedInstanceState == null) requestLocalNetworkPermission()

        textToSpeech = TextToSpeech(this) { status ->
            if (status == TextToSpeech.SUCCESS) {
                val result = textToSpeech.setLanguage(Locale.forLanguageTag(BuildConfig.SPEECH_LOCALE))
                isTtsReady = result != TextToSpeech.LANG_MISSING_DATA &&
                        result != TextToSpeech.LANG_NOT_SUPPORTED
            }
        }

        val recyclerView = findViewById<RecyclerView>(R.id.recyclerViewChat)
        layoutAutoCorrectBar = findViewById(R.id.layoutAutoCorrectBar)
        containerAutoCorrectChips = findViewById(R.id.containerAutoCorrectChips)

        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.main)) { v, insets ->
            val systemBars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            val ime = insets.getInsets(WindowInsetsCompat.Type.ime())
            val bottomInset = maxOf(systemBars.bottom, ime.bottom)
            v.setPadding(systemBars.left, systemBars.top, systemBars.right, bottomInset)
            if (ime.bottom > 0 && recyclerView.adapter != null) {
                val count = recyclerView.adapter?.itemCount ?: 0
                if (count > 0) {
                    recyclerView.post { recyclerView.scrollToPosition(count - 1) }
                }
            }
            insets
        }

        etMessageInput = findViewById(R.id.etMessageInput)
        etMessageInput.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                resetConversationIdleTimer()
            }
            override fun afterTextChanged(s: Editable?) {
                if (isApplyingAutoCorrect || s == null) return
                val currentText = s.toString()
                val cursorPos = etMessageInput.selectionEnd.coerceIn(0, currentText.length)

                // Mode 1: High-confidence auto-replace when user finishes a word with space
                if (cursorPos > 0 && currentText[cursorPos - 1] == ' ') {
                    val replaced = CampusAutoCorrector.autoReplaceLastTokens(currentText, cursorPos)
                    if (replaced != null) {
                        isApplyingAutoCorrect = true
                        try {
                            s.replace(0, s.length, replaced.updatedText)
                            etMessageInput.setSelection(replaced.newCursorPos.coerceIn(0, s.length))
                        } finally {
                            isApplyingAutoCorrect = false
                        }
                    }
                }

                // Mode 2: Live suggestion strip above the input box
                updateAutoCorrectSuggestions(etMessageInput.text?.toString().orEmpty())
            }
        })
        val btnSend = findViewById<ImageView>(R.id.btnSend)
        val btnMenu = findViewById<ImageView>(R.id.btnMenu)
        val btnRobotCamera = findViewById<ImageView>(R.id.btnRobotCamera)
        val tvHeaderSubtitle = findViewById<TextView>(R.id.tvHeaderSubtitle)
        val tvLanguageToggle = findViewById<TextView>(R.id.tvLanguageToggle)
        val initialLang = PreferencesHelper.getLanguageMode(this)
        chatViewModel.preferredLanguage = initialLang
        tvLanguageToggle.text = LanguageHelper.badgeLabel(initialLang)
        tvLanguageToggle.setOnClickListener {
            val next = LanguageHelper.nextMode(PreferencesHelper.getLanguageMode(this))
            PreferencesHelper.setLanguageMode(this, next)
            chatViewModel.preferredLanguage = next
            tvLanguageToggle.text = LanguageHelper.badgeLabel(next)
            val labelDesc = when (next) {
                LanguageHelper.MODE_MS -> "Bahasa Melayu (BM)"
                LanguageHelper.MODE_EN -> "English (EN)"
                else -> "Auto (BM / EN)"
            }
            Toast.makeText(this, "Language: $labelDesc", Toast.LENGTH_SHORT).show()
        }
        val tvConnectionStatus = findViewById<TextView>(R.id.tvConnectionStatus)
        tvConnectionStatus.setOnClickListener {
            tvConnectionStatus.text = "● Checking"
            tvConnectionStatus.setTextColor(Color.parseColor("#E0F2FE"))
            chatViewModel.refreshBackendHealth()
        }
        chatViewModel.isBackendOnline.observe(this) { online ->
            when (online) {
                true -> {
                    tvConnectionStatus.text = "● Online"
                    tvConnectionStatus.setTextColor(Color.parseColor("#34D399"))
                }
                false -> {
                    tvConnectionStatus.text = "● Offline"
                    tvConnectionStatus.setTextColor(Color.parseColor("#FBBF24"))
                }
                null -> {
                    tvConnectionStatus.text = "● Checking"
                    tvConnectionStatus.setTextColor(Color.parseColor("#E0F2FE"))
                }
            }
        }
        val btnAdd = findViewById<ImageView>(R.id.btnAdd)
        val progressBar = findViewById<ProgressBar>(R.id.progressBar)
        cardGestureWatch = findViewById(R.id.cardGestureWatch)
        previewGestureCam = findViewById(R.id.previewGestureCam)
        tvGestureWatchStatus = findViewById(R.id.tvGestureWatchStatus)
        findViewById<Button>(R.id.btnStopGestureWatch).setOnClickListener {
            stopRobotWatchMode()
        }
        cardIdleTimer = findViewById(R.id.cardIdleTimer)
        tvIdleTimer = findViewById(R.id.tvIdleTimer)
        layoutRobotSplash = findViewById(R.id.layoutRobotSplash)
        robotEyesView = findViewById(R.id.robotEyesView)
        tvSplashZzz = findViewById(R.id.tvSplashZzz)
        layoutSplashWaveform = findViewById(R.id.layoutSplashWaveform)
        tvSplashTitle = findViewById(R.id.tvSplashTitle)
        tvSplashSubtitle = findViewById(R.id.tvSplashSubtitle)
        tvSplashBeepStatus = findViewById(R.id.tvSplashBeepStatus)
        cardSplashSpeech = findViewById(R.id.cardSplashSpeech)
        tvSplashSpeechLabel = findViewById(R.id.tvSplashSpeechLabel)
        tvSplashSpeechText = findViewById(R.id.tvSplashSpeechText)
        pbSplash = findViewById(R.id.pbSplash)
        btnSplashStop = findViewById(R.id.btnSplashStop)
        btnSplashStop.setOnClickListener {
            handleUserStopDuringApproach()
        }
        btnSplashOpenChat = findViewById(R.id.btnSplashOpenChat)
        btnSplashOpenChat.setOnClickListener {
            stopRobotWatchMode()
        }
        findViewById<Button>(R.id.btnReturnNow).setOnClickListener {
            if (isInSummonedConversation) {
                ConversationIdleManager.triggerReturnNow(fromThankYou = true)
            }
        }
        ConversationIdleManager.setReturnHandler { fromThankYou ->
            completeConversationAndReturn(fromThankYou = fromThankYou)
        }
        lifecycleScope.launch {
            ConversationIdleManager.state.collect { timerState ->
                if (::cardIdleTimer.isInitialized) {
                    cardIdleTimer.visibility = if (timerState.active) View.VISIBLE else View.GONE
                    tvIdleTimer.text = if (timerState.paused) {
                        "🎤 Listening... (paused)"
                    } else {
                        "⏱️ Idle: ${timerState.remainingSeconds}s"
                    }
                }
            }
        }

        if (BuildConfig.IS_ADMIN) {
            tvHeaderSubtitle.text = "FAIX • Admin Control Mode"
        }
        btnRobotCamera.setOnClickListener {
            startActivity(Intent(this, RobotCameraActivity::class.java))
        }
        // Integrated In-Layout Attachment Card & Live Voice Capture Card
        val cardAttachmentMenu = findViewById<View>(R.id.cardAttachmentMenu)
        cardVoiceOverlay = findViewById(R.id.cardVoiceOverlay)
        viewRecPulse = findViewById(R.id.viewRecPulse)
        tvVoiceStatus = findViewById(R.id.tvVoiceStatus)
        tvVoiceTimer = findViewById(R.id.tvVoiceTimer)
        tvLiveTranscript = findViewById(R.id.tvLiveTranscript)
        tvVoiceHint = findViewById(R.id.tvVoiceHint)
        waveBars = listOf(
            findViewById(R.id.waveBar1),
            findViewById(R.id.waveBar2),
            findViewById(R.id.waveBar3),
            findViewById(R.id.waveBar4),
            findViewById(R.id.waveBar5)
        )
        val btnCamera = findViewById<View>(R.id.btnCamera)
        val btnUploadPhoto = findViewById<View>(R.id.btnUploadPhoto)
        val btnUploadFile = findViewById<View>(R.id.btnUploadFile)
        val btnVoiceOption = findViewById<View>(R.id.btnVoiceOption)
        btnVoiceInput = findViewById(R.id.btnVoiceInput)

        var isMenuVisible = false

        fun closeAttachmentMenu() {
            if (isMenuVisible) {
                isMenuVisible = false
                cardAttachmentMenu.visibility = View.GONE
                btnAdd.animate().rotation(0f).setDuration(200).start()
            }
        }

        fun openAttachmentMenu() {
            isMenuVisible = true
            cardAttachmentMenu.visibility = View.VISIBLE
            btnAdd.animate().rotation(45f).setDuration(200).start()
        }

        val layoutManager = LinearLayoutManager(this).apply {
            stackFromEnd = true
        }
        recyclerView.layoutManager = layoutManager
        val initialFontSp = PreferencesHelper.getFontSizeSp(this)
        val initialDark = PreferencesHelper.getThemeMode(this) == PreferencesHelper.THEME_DARK
        chatAdapter = ChatAdapter(
            fontSizeSp = initialFontSp,
            isDarkMode = initialDark,
            onSpeakStep = { stepSpeech -> speakText(stepSpeech) }
        )
        recyclerView.adapter = chatAdapter
        applyThemeAndFontSettings()

        var lastSpokenMessageId: String? = null

        chatViewModel.messages.observe(this) { messages ->
            chatAdapter.submitMessages(messages)

            if (messages.isNotEmpty()) {
                recyclerView.scrollToPosition(messages.size - 1)

                val latestMessage = messages.last()

                if (latestMessage.sender == Sender.AI &&
                    latestMessage.id != lastSpokenMessageId &&
                    latestMessage.text.isNotBlank()
                ) {
                    lastSpokenMessageId = latestMessage.id

                    val steps = latestMessage.routeSteps
                    if (!steps.isNullOrEmpty()) {
                        val summary = latestMessage.routeTitle ?: "Route ready"
                        val firstStepSpeech = StepPreviewHelper.buildSpeechText(steps[0], steps.size)
                        speakText("$summary. $firstStepSpeech", latestMessage.id)
                    } else {
                        speakText(latestMessage.text, latestMessage.id)
                    }
                }
            }
        }

        chatViewModel.isLoading.observe(this) { isLoading ->
            progressBar.visibility = if (isLoading) View.VISIBLE else View.GONE
            btnSend.isEnabled = true
            btnSend.alpha = 1.0f
            if (isLoading) {
                btnSend.setImageResource(R.drawable.ic_stop)
                btnSend.backgroundTintList = ColorStateList.valueOf(Color.parseColor("#DC2626"))
                btnSend.contentDescription = "Stop response"
            } else {
                btnSend.setImageResource(R.drawable.ic_send)
                btnSend.backgroundTintList = null
                btnSend.contentDescription = "Send message"
            }
            if (!isLoading && ::etMessageInput.isInitialized && !wavRecorder.isCurrentlyRecording()) {
                etMessageInput.hint = "Type or hold mic to speak..."
            }
            if (wasLoadingMessages && !isLoading && isInSummonedConversation) {
                resetConversationIdleTimer(forceSimPing = true)
            }
            wasLoadingMessages = isLoading
        }

        btnSend.setOnClickListener {
            closeAttachmentMenu()
            stopLiveSpeechRecognition()
            if (chatViewModel.isLoading.value == true) {
                stopSpeech()
                chatViewModel.stopGeneration()
                return@setOnClickListener
            }
            stopSpeech()
            if (wavRecorder.isCurrentlyRecording()) {
                finishVoiceCapture(cancel = false, enforceMinHold = false)
                return@setOnClickListener
            }
            val rawText = etMessageInput.text.toString().trim()
            if (rawText.isNotEmpty()) {
                // Mode 3: Final auto-fix pass on send
                val correction = CampusAutoCorrector.correctOnSend(rawText)
                val text = correction.correctedText
                etMessageInput.text.clear()
                updateAutoCorrectSuggestions("")
                if (correction.wasChanged) {
                    Toast.makeText(
                        this,
                        "Auto-corrected: \"${correction.originalText}\" → \"${correction.correctedText}\"",
                        Toast.LENGTH_SHORT
                    ).show()
                }
                if (isInSummonedConversation && isThankYouMessage(text)) {
                    chatViewModel.appendUserMessage(text)
                    completeConversationAndReturn(fromThankYou = true)
                    return@setOnClickListener
                }
                if (isInSummonedConversation) {
                    hasAskedQuestionInSummon = true
                    resetConversationIdleTimer(forceSimPing = true)
                }
                chatViewModel.sendMessage(text)
            }
        }

        // Push-to-Talk mic gesture: Hold to speak, Slide left to cancel, Release to process
        var pressStartRawX = 0f
        val cancelSlideThresholdPx = 120f * resources.displayMetrics.density
        @SuppressLint("ClickableViewAccessibility")
        btnVoiceInput.setOnTouchListener { v, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    closeAttachmentMenu()
                    v.parent?.requestDisallowInterceptTouchEvent(true)
                    pressStartRawX = event.rawX
                    v.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
                    startVoiceCapture(handsFree = false)
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    if (isRecordingAudio && !isHandsFreeMode) {
                        val dx = event.rawX - pressStartRawX
                        val shouldCancel = dx < -cancelSlideThresholdPx
                        if (shouldCancel != isCancellingVoice) {
                            isCancellingVoice = shouldCancel
                            v.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                            updateVoiceOverlayCancelState(shouldCancel)
                        }
                    }
                    true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    v.parent?.requestDisallowInterceptTouchEvent(false)
                    if (isRecordingAudio && !isHandsFreeMode) {
                        val shouldCancel = isCancellingVoice || event.actionMasked == MotionEvent.ACTION_CANCEL
                        v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
                        finishVoiceCapture(cancel = shouldCancel, enforceMinHold = true)
                    } else if (isHandsFreeMode && event.actionMasked == MotionEvent.ACTION_UP) {
                        finishVoiceCapture(cancel = false, enforceMinHold = false)
                    }
                    true
                }
                else -> false
            }
        }

        // Attachment menu option offers hands-free tap toggle with live captions (no cutoff on pauses)
        btnVoiceOption.setOnClickListener {
            closeAttachmentMenu()
            toggleHandsFreeAudioRecording()
        }

        // Close attachment menu if user scrolls or taps the chat list
        recyclerView.setOnTouchListener { _, _ ->
            closeAttachmentMenu()
            false
        }

        // Header Top-Right Dropdown Menu
        btnMenu.setOnClickListener { view ->
            closeAttachmentMenu()
            val inflater = layoutInflater
            val popupView = inflater.inflate(R.layout.popup_menu_options, null)

            val popupWindow = PopupWindow(
                popupView,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                true
            )

            popupView.findViewById<View>(R.id.menuDelete).setOnClickListener {
                popupWindow.dismiss()
                showClearChatConfirmationDialog()
            }
            popupView.findViewById<View>(R.id.menuSettings).setOnClickListener {
                popupWindow.dismiss()
                showSettingsDialog()
            }
            popupView.findViewById<TextView>(R.id.tvMenuRobotWatch).text =
                if (isRobotWatchActive) "Gesture Watch: ON" else "Gesture Watch: OFF"
            popupView.findViewById<View>(R.id.menuRobotWatch).setOnClickListener {
                popupWindow.dismiss()
                toggleRobotWatchMode()
            }
            popupView.findViewById<View>(R.id.menuFeedback).setOnClickListener {
                Toast.makeText(this, "Feedback clicked", Toast.LENGTH_SHORT).show()
                popupWindow.dismiss()
            }

            popupWindow.showAsDropDown(view, -180, 10)
        }

        // Quick Starter Prompt Chips
        findViewById<TextView>(R.id.chipAiLab1).setOnClickListener {
            closeAttachmentMenu()
            chatViewModel.sendMessage("Guide me to AI Lab 1")
        }
        findViewById<TextView>(R.id.chipTwoPlaceRoute).setOnClickListener {
            closeAttachmentMenu()
            chatViewModel.sendMessage("Show direction between AI Lab 1 and Programming Lab 2")
        }
        findViewById<TextView>(R.id.chipFoodLobby).setOnClickListener {
            closeAttachmentMenu()
            chatViewModel.sendMessage("Where can I buy food and snacks?")
        }
        findViewById<TextView>(R.id.chipAboutFaix).setOnClickListener {
            closeAttachmentMenu()
            chatViewModel.sendMessage("Tell me about FAIX")
        }
        findViewById<TextView>(R.id.chipOpeningHours).setOnClickListener {
            closeAttachmentMenu()
            chatViewModel.sendMessage("When are lobby food vendors open?")
        }

        // Bottom-Left '+' / 'X' Toggle
        btnAdd.setOnClickListener {
            if (isMenuVisible) {
                closeAttachmentMenu()
            } else {
                openAttachmentMenu()
            }
        }

        // Attachment Action 1: Open Camera
        btnCamera.setOnClickListener {
            closeAttachmentMenu()
            val cameraIntent = Intent(MediaStore.ACTION_IMAGE_CAPTURE)
            cameraLauncher.launch(cameraIntent)
        }

        // Attachment Action 2: Upload Photo
        btnUploadPhoto.setOnClickListener {
            closeAttachmentMenu()
            val galleryIntent = Intent(Intent.ACTION_PICK, MediaStore.Images.Media.EXTERNAL_CONTENT_URI)
            galleryLauncher.launch(galleryIntent)
        }

        // Attachment Action 3: Upload File
        btnUploadFile.setOnClickListener {
            closeAttachmentMenu()
            val fileIntent = Intent(Intent.ACTION_GET_CONTENT).apply {
                type = "*/*"
            }
            fileLauncher.launch(fileIntent)
        }
    }

    override fun onPause() {
        healthCheckJob?.cancel()
        healthCheckJob = null
        speakingTourPollJob?.cancel()
        speakingTourPollJob = null
        stopSplashWelcomeLoop()
        stopChargeBeep()
        stopWaveformAnimation()
        stopSpeech()
        super.onPause()
    }

    override fun onResume() {
        super.onResume()
        healthCheckJob?.cancel()
        healthCheckJob = lifecycleScope.launch {
            while (isActive) {
                chatViewModel.refreshBackendHealth()
                delay(10_000L)
            }
        }
        speakingTourPollJob?.cancel()
        speakingTourPollJob = lifecycleScope.launch {
            while (isActive) {
                val loopJson = robotController.fetchReemanLoopStatus().getOrNull()
                if (loopJson != null) {
                    val snapshot = parseLoopScreenSnapshot(loopJson)
                    val isUserChatActive = isInSummonedConversation || isHandlingSummon
                    val nextState = resolveOverlayStateFromLoop(
                        snapshot = snapshot,
                        currentState = currentScreenState,
                        isInSummonedConversation = isUserChatActive
                    )
                    if (nextState != null) {
                        if (nextState == RobotScreenState.CHATBOT && isRobotWatchActive && !isUserChatActive) {
                            updateRobotSplash(RobotScreenState.PATROLLING)
                        } else {
                            updateRobotSplash(nextState)
                        }
                    }

                    val event = ReemanMapProjection.parseSpeakingEvent(loopJson)
                    if (ReemanMapProjection.shouldSpeakEvent(event, lastSpokenEventId, isUserChatActive)) {
                        lastSpokenEventId = event!!.eventId
                        activeSpeakingEvent = event
                        if (currentScreenState == RobotScreenState.SPEAKING) {
                            updateSpeakingOverlayContent(event)
                        }
                        speakText(event.speechText, "speaking_tour_${event.eventId}")
                        lifecycleScope.launch(Dispatchers.IO) {
                            ReemanBodyController.performSpeakingGesture(event.side, 5_000L)
                        }
                    } else if (event == null && activeSpeakingEvent != null &&
                        currentScreenState == RobotScreenState.SPEAKING
                    ) {
                        // Info point speech finished — switch straight back to moving path screen.
                        activeSpeakingEvent = null
                        updateSpeakingOverlayContent(null)
                    }
                }
                delay(800L)
            }
        }
        if (isRobotWatchActive && !isHandlingSummon) {
            startSplashWelcomeLoop()
        } else if (!BuildConfig.IS_ADMIN && !hasAutoStartedCameraStream && !isInSummonedConversation && !isHandlingSummon) {
            hasAutoStartedCameraStream = true
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) ==
                PackageManager.PERMISSION_GRANTED
            ) {
                startRobotWatchMode(showToast = false)
            } else {
                cameraWatchPermissionLauncher.launch(Manifest.permission.CAMERA)
            }
        }
    }

    override fun onDestroy() {
        stopSplashWelcomeLoop()
        stopChargeBeep()
        stopWaveformAnimation()
        speakingTourPollJob?.cancel()
        speakingTourPollJob = null
        TabletCameraStreamer.stop()
        voicePreviewJob?.cancel()
        voiceTimerJob?.cancel()
        wordRevealJob?.cancel()
        idleReturnJob?.cancel()
        try {
            speechRecognizer?.destroy()
        } catch (_: Exception) {}
        speechRecognizer = null
        wavRecorder.stopRecording()
        handGestureDetector?.release()
        handGestureDetector = null
        if (::textToSpeech.isInitialized) {
            textToSpeech.stop()
            textToSpeech.shutdown()
        }
        super.onDestroy()
    }

    private fun toggleRobotWatchMode() {
        if (isRobotWatchActive) {
            stopRobotWatchMode()
        } else if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            startRobotWatchMode()
        } else {
            cameraWatchPermissionLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    private fun startRobotWatchMode(showToast: Boolean = true) {
        val detector = handGestureDetector ?: HandGestureDetector(
            context = this,
            onHandRaised = { event ->
                if (isRobotWatchActive) {
                    handleHandSummon(event)
                }
            },
            onStatusUpdate = { statusText, handDetected ->
                runOnUiThread {
                    if (::tvGestureWatchStatus.isInitialized) {
                        tvGestureWatchStatus.text = statusText
                        tvGestureWatchStatus.setTextColor(
                            if (handDetected) Color.parseColor("#4ADE80") else Color.parseColor("#E2E8F0")
                        )
                    }
                }
            },
            onError = { err ->
                runOnUiThread {
                    Toast.makeText(this, "Camera gesture error: ${err.message}", Toast.LENGTH_SHORT).show()
                }
            },
            onFrameBitmap = { bitmap ->
                TabletCameraStreamer.publishBitmap(bitmap)
                if (isRobotWatchActive || isHandlingSummon || isInSummonedConversation) {
                    obstacleAnalyzer.analyzeBitmap(bitmap)
                }
            },
            onHumanDetected = { human ->
                runOnUiThread {
                    if (!isHandlingSummon && !isInSummonedConversation) {
                        val distM = String.format("%.1fm", human.estimatedDistanceCm / 100.0)
                        if (::tvGestureWatchStatus.isInitialized) {
                            tvGestureWatchStatus.text = "👤 Human scanned ($distM) — What can I help you?"
                            tvGestureWatchStatus.setTextColor(Color.parseColor("#38BDF8"))
                        }
                        chatViewModel.appendAiGreeting("👋 Hello! What can I help you?")
                        speakText("What can I help you?", "human_scan_greeting_${System.currentTimeMillis()}")
                    }
                }
            },
            onObstaclesDetected = { summary ->
                runOnUiThread {
                    val closeObs = summary.obstacles.firstOrNull { it.estimatedDistanceCm <= 35.0 }
                    if (closeObs != null && ::tvGestureWatchStatus.isInitialized) {
                        tvGestureWatchStatus.text = "🛑 Close obstacle: ${closeObs.label} (${closeObs.sector})"
                        tvGestureWatchStatus.setTextColor(Color.parseColor("#F87171"))
                    }
                }
            }
        ).also { handGestureDetector = it }

        isRobotWatchActive = true
        isHandlingSummon = false
        obstacleAnalyzer.reset()
        val streamStarted = TabletCameraStreamer.start()
        val tabletIp = TabletCameraStreamer.getLocalIpAddress()
        updateRobotSplash(RobotScreenState.PATROLLING)
        if (::cardGestureWatch.isInitialized) {
            cardGestureWatch.visibility = View.VISIBLE
            tvGestureWatchStatus.text = if (streamStarted && tabletIp != null) {
                "Starting camera • Stream: http://$tabletIp:${TabletCameraStreamer.DEFAULT_PORT}/video_feed"
            } else {
                "Starting camera..."
            }
        }
        detector.start(this, previewView = if (::previewGestureCam.isInitialized) previewGestureCam else null)
        startBackendCameraSummonPolling()
        if (showToast) {
            Toast.makeText(this, "Gesture Watch ON: raise hand to summon robot", Toast.LENGTH_SHORT).show()
        }
    }

    private fun stopRobotWatchMode(
        resetSummonFlag: Boolean = true,
        hideSplash: Boolean = true,
        keepCameraStreamAlive: Boolean = false
    ) {
        isRobotWatchActive = false
        cameraSummonPollJob?.cancel()
        cameraSummonPollJob = null
        stopSplashWelcomeLoop()
        stopSpeech()
        obstacleAnalyzer.reset()
        if (!keepCameraStreamAlive) {
            TabletCameraStreamer.stop()
            handGestureDetector?.stop()
        }
        if (resetSummonFlag) {
            isHandlingSummon = false
        }
        if (::cardGestureWatch.isInitialized) {
            cardGestureWatch.visibility = View.GONE
        }
        if (hideSplash) {
            updateRobotSplash(RobotScreenState.CHATBOT)
        }
        if (resetSummonFlag) {
            Toast.makeText(this, "Gesture Watch OFF", Toast.LENGTH_SHORT).show()
        }
    }

    private fun startSplashWelcomeLoop() {
        splashSpeechJob?.cancel()
        splashSpeechJob = lifecycleScope.launch {
            while (isActive && isRobotWatchActive) {
                if (!isTtsReady) {
                    delay(250L)
                    continue
                }
                speakText(SPLASH_WELCOME_SPEECH, "splash_welcome_${System.currentTimeMillis()}")
                delay(400L)
                while (isActive && isRobotWatchActive && ::textToSpeech.isInitialized && textToSpeech.isSpeaking) {
                    delay(250L)
                }
                if (isActive && isRobotWatchActive) {
                    delay(SPLASH_WELCOME_INTERVAL_MS)
                }
            }
        }
    }

    private fun stopSplashWelcomeLoop() {
        splashSpeechJob?.cancel()
        splashSpeechJob = null
    }

    private fun setSplashImmersiveMode(enabled: Boolean) {
        val controller = WindowInsetsControllerCompat(window, window.decorView)
        if (enabled) {
            controller.systemBarsBehavior =
                WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            controller.hide(WindowInsetsCompat.Type.systemBars())
        } else {
            controller.show(WindowInsetsCompat.Type.systemBars())
        }
    }

    private fun startChargeBeepLoop() {
        if (!hasSpokenChargePrompt) {
            hasSpokenChargePrompt = true
            speakText("Come to sleep", "charge_sleep_${System.currentTimeMillis()}")
        }
        if (chargeBeepJob?.isActive == true) return
        chargeToneGenerator = try {
            ToneGenerator(AudioManager.STREAM_NOTIFICATION, 85)
        } catch (_: Exception) {
            null
        }
        chargeBeepJob = lifecycleScope.launch {
            while (isActive && currentScreenState == RobotScreenState.CHARGING) {
                try {
                    chargeToneGenerator?.startTone(ToneGenerator.TONE_PROP_BEEP, 180)
                } catch (_: Exception) {
                }
                delay(1_200L)
            }
        }
    }

    private fun stopChargeBeep() {
        chargeBeepJob?.cancel()
        chargeBeepJob = null
        try {
            chargeToneGenerator?.release()
        } catch (_: Exception) {
        }
        chargeToneGenerator = null
        hasSpokenChargePrompt = false
    }

    private fun startWaveformAnimation() {
        if (!::layoutSplashWaveform.isInitialized || waveformAnimator?.isRunning == true) return
        waveformAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 900L
            repeatCount = ValueAnimator.INFINITE
            addUpdateListener { anim ->
                val phase = anim.animatedValue as Float
                for (i in 0 until layoutSplashWaveform.childCount) {
                    val bar = layoutSplashWaveform.getChildAt(i)
                    val offset = i * 0.18f
                    val wave = ((kotlin.math.sin((phase + offset) * Math.PI * 2.0) + 1.0) * 0.5).toFloat()
                    bar.scaleY = 0.35f + 0.65f * wave
                }
            }
            start()
        }
    }

    private fun stopWaveformAnimation() {
        waveformAnimator?.cancel()
        waveformAnimator = null
    }

    private fun updateSpeakingOverlayContent(event: SpeakingEvent?) {
        if (!::cardSplashSpeech.isInitialized) return
        if (event != null) {
            robotEyesView.expression = RobotEyesView.Expression.SPEAKING
            layoutSplashWaveform.visibility = View.VISIBLE
            startWaveformAnimation()
            tvSplashTitle.visibility = View.GONE
            tvSplashSubtitle.visibility = View.GONE
            cardSplashSpeech.visibility = View.VISIBLE
            tvSplashSpeechLabel.text = "Speaking • ${event.label}"
            tvSplashSpeechText.text = event.speechText
        } else {
            stopWaveformAnimation()
            layoutSplashWaveform.visibility = View.GONE
            cardSplashSpeech.visibility = View.GONE
            robotEyesView.expression = RobotEyesView.Expression.BLINK
            tvSplashTitle.visibility = View.VISIBLE
            tvSplashTitle.text = "Speaking Tour"
            tvSplashTitle.setTextColor(Color.parseColor("#38BDF8"))
            tvSplashTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 38f)
            tvSplashSubtitle.visibility = View.VISIBLE
            tvSplashSubtitle.text = "Heading to the next info point..."
            tvSplashSubtitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20f)
        }
    }

    private fun updateRobotSplash(state: RobotScreenState) {
        if (!::layoutRobotSplash.isInitialized) return
        currentScreenState = state
        if (state != RobotScreenState.CHARGING) {
            stopChargeBeep()
        }
        if (state != RobotScreenState.SPEAKING) {
            activeSpeakingEvent = null
            stopWaveformAnimation()
            layoutSplashWaveform.visibility = View.GONE
            cardSplashSpeech.visibility = View.GONE
        }
        tvSplashZzz.visibility = View.GONE
        tvSplashBeepStatus.visibility = View.GONE
        if (::cardGestureWatch.isInitialized) {
            cardGestureWatch.visibility =
                if (state == RobotScreenState.PATROLLING && isRobotWatchActive) View.VISIBLE else View.GONE
        }
        setSplashImmersiveMode(state != RobotScreenState.CHATBOT)

        when (state) {
            RobotScreenState.CHATBOT -> {
                stopSplashWelcomeLoop()
                layoutRobotSplash.visibility = View.GONE
                btnSplashStop.visibility = View.GONE
            }
            RobotScreenState.PATROLLING -> {
                layoutRobotSplash.visibility = View.VISIBLE
                robotEyesView.expression = RobotEyesView.Expression.BLINK
                tvSplashTitle.visibility = View.GONE
                tvSplashSubtitle.visibility = View.VISIBLE
                tvSplashSubtitle.text = "Raise your hand 👋"
                tvSplashSubtitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 22f)
                pbSplash.visibility = View.GONE
                btnSplashStop.visibility = View.GONE
                btnSplashOpenChat.text = "Chat"
                btnSplashOpenChat.visibility = View.VISIBLE
                startSplashWelcomeLoop()
            }
            RobotScreenState.APPROACHING -> {
                stopSplashWelcomeLoop()
                layoutRobotSplash.visibility = View.VISIBLE
                robotEyesView.expression = RobotEyesView.Expression.HAPPY
                tvSplashTitle.visibility = View.VISIBLE
                tvSplashTitle.text = "Coming to you!"
                tvSplashTitle.setTextColor(Color.parseColor("#38BDF8"))
                tvSplashTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 42f)
                tvSplashSubtitle.visibility = View.VISIBLE
                tvSplashSubtitle.text = "Tap STOP if I'm close enough"
                tvSplashSubtitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 22f)
                pbSplash.visibility = View.GONE
                btnSplashOpenChat.visibility = View.GONE
                btnSplashStop.visibility = View.VISIBLE
            }
            RobotScreenState.RETURNING -> {
                stopSplashWelcomeLoop()
                layoutRobotSplash.visibility = View.VISIBLE
                robotEyesView.expression = RobotEyesView.Expression.BLINK
                tvSplashTitle.visibility = View.VISIBLE
                tvSplashTitle.text = "Returning to patrol"
                tvSplashTitle.setTextColor(Color.parseColor("#38BDF8"))
                tvSplashTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 32f)
                tvSplashSubtitle.visibility = View.VISIBLE
                tvSplashSubtitle.text = "Heading back to the recorded path..."
                tvSplashSubtitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20f)
                pbSplash.visibility = View.VISIBLE
                btnSplashOpenChat.visibility = View.GONE
                btnSplashStop.visibility = View.GONE
            }
            RobotScreenState.CHARGING -> {
                stopSplashWelcomeLoop()
                layoutRobotSplash.visibility = View.VISIBLE
                robotEyesView.expression = RobotEyesView.Expression.SLEEPY
                tvSplashZzz.visibility = View.VISIBLE
                tvSplashTitle.visibility = View.VISIBLE
                tvSplashTitle.text = "Come to sleep"
                tvSplashTitle.setTextColor(Color.parseColor("#FBBF24"))
                tvSplashTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 40f)
                tvSplashSubtitle.visibility = View.VISIBLE
                tvSplashSubtitle.text = "Returning to charger..."
                tvSplashSubtitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 22f)
                tvSplashBeepStatus.visibility = View.VISIBLE
                pbSplash.visibility = View.GONE
                btnSplashOpenChat.visibility = View.GONE
                btnSplashStop.visibility = View.GONE
                startChargeBeepLoop()
            }
            RobotScreenState.SPEAKING -> {
                stopSplashWelcomeLoop()
                layoutRobotSplash.visibility = View.VISIBLE
                pbSplash.visibility = View.GONE
                btnSplashOpenChat.visibility = View.GONE
                btnSplashStop.visibility = View.GONE
                updateSpeakingOverlayContent(activeSpeakingEvent)
            }
        }
    }

    private fun enterSummonedChat() {
        if (isInSummonedConversation) return
        updateRobotSplash(RobotScreenState.CHATBOT)
        isInSummonedConversation = true
        hasAskedQuestionInSummon = false
        chatViewModel.appendAiGreeting("👋 Hello! How can I help you?")
        speakText("How can I help you?", "summon_greeting_${System.currentTimeMillis()}")
        etMessageInput.requestFocus()
        resetConversationIdleTimer(forceSimPing = true)
    }

    private fun handleUserStopDuringApproach() {
        if (isInSummonedConversation) return
        summonApproachJob?.cancel()
        summonApproachJob = null
        stopRobotWatchMode(
            resetSummonFlag = false,
            hideSplash = false,
            keepCameraStreamAlive = true
        )
        isHandlingSummon = false
        enterSummonedChat()

        // Dual-stop in parallel: direct robot bridge + backend /stop + ack camera summon
        lifecycleScope.launch(Dispatchers.IO) {
            robotController.stop()
        }
        lifecycleScope.launch(Dispatchers.IO) {
            robotController.stopBackendRobot()
            robotController.acknowledgeCameraSummon()
        }
    }

    private fun startBackendCameraSummonPolling() {
        cameraSummonPollJob?.cancel()
        cameraSummonPollJob = lifecycleScope.launch {
            while (isRobotWatchActive) {
                val res = robotController.fetchCameraWatchStatus()
                val json = res.getOrNull()
                if (json != null && isRobotWatchActive && !isHandlingSummon && !isInSummonedConversation) {
                    val summonState = json.optString("summon_state", "idle")
                    when (summonState) {
                        "approaching" -> {
                            updateRobotSplash(RobotScreenState.APPROACHING)
                            if (::tvGestureWatchStatus.isInitialized) {
                                tvGestureWatchStatus.text = "Coming to you... 🚶"
                                tvGestureWatchStatus.setTextColor(Color.parseColor("#38BDF8"))
                            }
                        }
                        "arrived" -> {
                            handleBackendCameraSummonArrived()
                            break
                        }
                    }
                }
                delay(1_000L)
            }
        }
    }

    private fun handleBackendCameraSummonArrived() {
        if (isHandlingSummon || isInSummonedConversation) return
        isHandlingSummon = true
        stopRobotWatchMode(
            resetSummonFlag = false,
            hideSplash = false,
            keepCameraStreamAlive = true
        )
        lifecycleScope.launch {
            try {
                robotController.acknowledgeCameraSummon()
                if (!isActive || isInSummonedConversation) return@launch
                enterSummonedChat()
            } finally {
                isHandlingSummon = false
            }
        }
    }

    private fun handleHandSummon(event: HandSummonEvent) {
        runOnUiThread {
            if (isHandlingSummon || isInSummonedConversation) return@runOnUiThread
            isHandlingSummon = true
            stopRobotWatchMode(
                resetSummonFlag = false,
                hideSplash = false,
                keepCameraStreamAlive = true
            )
            updateRobotSplash(RobotScreenState.APPROACHING)
            Toast.makeText(this, "🖐️ Open Palm detected! Coming to you now...", Toast.LENGTH_SHORT).show()

            summonApproachJob?.cancel()
            summonApproachJob = lifecycleScope.launch {
                try {
                    robotController.stop()
                    val summonRes = robotController.summonRobotToUser(
                        bearingDeg = event.bearingDeg,
                        estimatedDistanceCm = event.estimatedDistanceCm,
                        stopDistanceCm = 15.0,
                        speed = 80,
                        stepDelayS = 0.12,
                        gesture = "hands_up"
                    )
                    if (!isActive || isInSummonedConversation) return@launch
                    if (summonRes.isFailure) {
                        val errMsg = summonRes.exceptionOrNull()?.message ?: "Connection failed"
                        chatViewModel.appendAiGreeting("⚠️ Robot/Simulator unreachable ($errMsg). Check workshopBackendUrl / robotBridgeUrl in gradle.properties.")
                        Toast.makeText(
                            this@MainActivity,
                            "Robot/Sim unreachable ($errMsg)",
                            Toast.LENGTH_LONG
                        ).show()
                        enterSummonedChat()
                        return@launch
                    }

                    // On Reeman, POST /summon returns immediately after dispatching /cmd/nav.
                    // Keep "Coming to you!" visible until the backend reports summon_state == "arrived".
                    val summonBody = summonRes.getOrNull()
                    val dispatchObj = summonBody?.optJSONObject("dispatch")
                    val isReemanAsync = dispatchObj?.optString("protocol") == "reeman" &&
                        dispatchObj.optString("status") == "dispatched"
                    if (isReemanAsync) {
                        val deadlineMs = System.currentTimeMillis() + 30_000L
                        while (isActive && !isInSummonedConversation && System.currentTimeMillis() < deadlineMs) {
                            delay(500L)
                            val watchJson = robotController.fetchCameraWatchStatus().getOrNull()
                            val summonState = watchJson?.optString("summon_state", "approaching") ?: "approaching"
                            if (summonState == "arrived" || summonState == "idle") {
                                robotController.acknowledgeCameraSummon()
                                break
                            }
                        }
                    }
                    if (!isActive || isInSummonedConversation) return@launch
                    enterSummonedChat()
                } finally {
                    isHandlingSummon = false
                }
            }
        }
    }

    private fun isThankYouMessage(text: String): Boolean =
        Regex("\\b(thank\\s*you|thanks|thank\\s*u|thx|tq|terima\\s*kasih)\\b", RegexOption.IGNORE_CASE)
            .containsMatchIn(text)

    override fun onUserInteraction() {
        super.onUserInteraction()
        resetConversationIdleTimer()
    }

    private fun resetConversationIdleTimer(forceSimPing: Boolean = false) {
        if (!isInSummonedConversation) return
        val totalSeconds = (CONVERSATION_IDLE_TIMEOUT_MS / 1000L).toInt()
        val now = System.currentTimeMillis()
        if (forceSimPing || now - lastSimPingAtMs >= 1500L) {
            lastSimPingAtMs = now
            lifecycleScope.launch {
                robotController.pingSimulatorActivity(totalSeconds.toDouble())
            }
        }
        ConversationIdleManager.setPaused(wavRecorder.isCurrentlyRecording() || isListeningSpeech)
        ConversationIdleManager.startOrReset(totalSeconds)
    }

    private fun completeConversationAndReturn(fromThankYou: Boolean = false) {
        isInSummonedConversation = false
        hasAskedQuestionInSummon = false
        idleReturnJob?.cancel()
        idleReturnJob = null
        ConversationIdleManager.stop()
        if (::cardIdleTimer.isInitialized) {
            cardIdleTimer.visibility = View.GONE
        }
        val closingMessage = if (fromThankYou) {
            "🤖 You're most welcome! Happy to help anytime. Thank you and have a great day at FAIX! ✨"
        } else {
            "🤖 Thank you for chatting with me! Returning to my patrol path now. ✨"
        }
        val spokenClosing = if (fromThankYou) {
            "You're welcome! Thank you and have a great day!"
        } else {
            "Thank you! Returning to patrol path."
        }
        lifecycleScope.launch {
            chatViewModel.appendAiGreeting(closingMessage)
            speakText(spokenClosing, "return_patrol_${System.currentTimeMillis()}")
            delay(THANK_YOU_EXIT_DELAY_MS)
            updateRobotSplash(RobotScreenState.RETURNING)
            robotController.returnToPatrolPath(resumePatrol = true)
            chatViewModel.clearChat()
            if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.CAMERA) ==
                PackageManager.PERMISSION_GRANTED
            ) {
                startRobotWatchMode()
            } else {
                updateRobotSplash(RobotScreenState.CHATBOT)
            }
        }
    }

    companion object {
        // Edit these durations (in ms) to change idle & thank-you exit wait times
        private const val CONVERSATION_IDLE_TIMEOUT_MS = 30_000L
        private const val THANK_YOU_EXIT_DELAY_MS = 5_000L
        private const val SPLASH_WELCOME_INTERVAL_MS = 5_000L
        private const val SPLASH_WELCOME_SPEECH = "Hi, welcome to FAIX. Raise your hand to call me."
    }

    private fun showClearChatConfirmationDialog() {
        val alertDialog = AlertDialog.Builder(this)
            .setTitle("Clear Chat History?")
            .setMessage("Are you sure you want to clear all chat messages? This action cannot be undone.")
            .setPositiveButton("Clear") { dialog, _ ->
                chatViewModel.clearChat()
                Toast.makeText(this, "Chat cleared", Toast.LENGTH_SHORT).show()
                dialog.dismiss()
            }
            .setNegativeButton("Cancel") { dialog, _ ->
                dialog.dismiss()
            }
            .create()

        alertDialog.show()

        alertDialog.getButton(AlertDialog.BUTTON_POSITIVE)?.setTextColor(Color.parseColor("#EF4444"))
        alertDialog.getButton(AlertDialog.BUTTON_NEGATIVE)?.setTextColor(Color.parseColor("#64748B"))
    }

    private fun showSettingsDialog() {
        val dialogView = layoutInflater.inflate(R.layout.dialog_settings, null)
        val dialog = AlertDialog.Builder(this)
            .setView(dialogView)
            .create()

        dialog.window?.setBackgroundDrawableResource(android.R.color.transparent)

        val btnThemeBright = dialogView.findViewById<Button>(R.id.btnThemeBright)
        val btnThemeDark = dialogView.findViewById<Button>(R.id.btnThemeDark)
        val btnFontSmall = dialogView.findViewById<Button>(R.id.btnFontSmall)
        val btnFontMedium = dialogView.findViewById<Button>(R.id.btnFontMedium)
        val btnFontLarge = dialogView.findViewById<Button>(R.id.btnFontLarge)
        val previewContainer = dialogView.findViewById<View>(R.id.previewContainer)
        val tvPreviewBubble = dialogView.findViewById<TextView>(R.id.tvPreviewBubble)
        val btnResetDefaults = dialogView.findViewById<Button>(R.id.btnResetDefaults)
        val btnApplySettings = dialogView.findViewById<Button>(R.id.btnApplySettings)

        var tempTheme = PreferencesHelper.getThemeMode(this)
        var tempFontSize = PreferencesHelper.getFontSizeSp(this)

        fun updateLivePreview() {
            tvPreviewBubble.setTextSize(TypedValue.COMPLEX_UNIT_SP, tempFontSize)

            if (tempTheme == PreferencesHelper.THEME_DARK) {
                previewContainer.setBackgroundColor(Color.parseColor("#363D47"))
                tvPreviewBubble.setTextColor(Color.WHITE)
                btnThemeDark.setTextColor(Color.parseColor("#1987b8"))
                btnThemeBright.setTextColor(Color.parseColor("#475569"))
            } else {
                previewContainer.setBackgroundColor(Color.parseColor("#F1F5F9"))
                tvPreviewBubble.setTextColor(Color.parseColor("#1E293B"))
                btnThemeBright.setTextColor(Color.parseColor("#1987b8"))
                btnThemeDark.setTextColor(Color.parseColor("#475569"))
            }

            btnFontSmall.setTextColor(if (tempFontSize == 14f) Color.parseColor("#1987b8") else Color.parseColor("#475569"))
            btnFontMedium.setTextColor(if (tempFontSize == 16f) Color.parseColor("#1987b8") else Color.parseColor("#475569"))
            btnFontLarge.setTextColor(if (tempFontSize == 20f) Color.parseColor("#1987b8") else Color.parseColor("#475569"))
        }

        updateLivePreview()

        btnThemeBright.setOnClickListener {
            tempTheme = PreferencesHelper.THEME_BRIGHT
            updateLivePreview()
        }

        btnThemeDark.setOnClickListener {
            tempTheme = PreferencesHelper.THEME_DARK
            updateLivePreview()
        }

        btnFontSmall.setOnClickListener {
            tempFontSize = 14f
            updateLivePreview()
        }

        btnFontMedium.setOnClickListener {
            tempFontSize = 16f
            updateLivePreview()
        }

        btnFontLarge.setOnClickListener {
            tempFontSize = 20f
            updateLivePreview()
        }

        btnResetDefaults.setOnClickListener {
            tempTheme = PreferencesHelper.THEME_BRIGHT
            tempFontSize = 16f
            updateLivePreview()
            Toast.makeText(this, "Reset to default settings", Toast.LENGTH_SHORT).show()
        }

        btnApplySettings.setOnClickListener {
            PreferencesHelper.setThemeMode(this, tempTheme)
            PreferencesHelper.setFontSizeSp(this, tempFontSize)

            applyThemeAndFontSettings()
            Toast.makeText(this, "Settings applied & saved", Toast.LENGTH_SHORT).show()
            dialog.dismiss()
        }

        dialog.show()
    }

    private fun applyThemeAndFontSettings() {
        val currentTheme = PreferencesHelper.getThemeMode(this)
        val currentFontSize = PreferencesHelper.getFontSizeSp(this)
        val isDarkMode = (currentTheme == PreferencesHelper.THEME_DARK)

        val mainLayout = findViewById<View>(R.id.main)
        val quickChipsScroll = findViewById<View>(R.id.quickChipsScroll)
        val layoutInput = findViewById<View>(R.id.layoutInput)
        val inputField = findViewById<EditText>(R.id.etMessageInput)

        if (isDarkMode) {
            mainLayout?.setBackgroundColor(Color.parseColor("#262B33"))
            quickChipsScroll?.setBackgroundColor(Color.parseColor("#1E2229"))
            layoutInput?.setBackgroundColor(Color.parseColor("#1E2229"))
            inputField?.setTextColor(Color.parseColor("#1E293B"))
            inputField?.setHintTextColor(Color.parseColor("#94A3B8"))
        } else {
            mainLayout?.setBackgroundColor(Color.parseColor("#F8FAFC"))
            quickChipsScroll?.setBackgroundColor(Color.parseColor("#F8FAFC"))
            layoutInput?.setBackgroundColor(Color.WHITE)
            inputField?.setTextColor(Color.parseColor("#1E293B"))
            inputField?.setHintTextColor(Color.parseColor("#94A3B8"))
        }

        if (::chatAdapter.isInitialized) {
            chatAdapter.updateSettings(currentFontSize, isDarkMode)
        }
    }
}
