package com.example.aiguidance_bot.ui

import android.annotation.SuppressLint
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.text.InputType
import android.view.MotionEvent
import android.view.View
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.lifecycleScope
import com.example.aiguidance_bot.BuildConfig
import com.example.aiguidance_bot.R
import com.example.aiguidance_bot.data.FtmkLocationDatabase
import com.example.aiguidance_bot.data.PreferencesHelper
import com.example.aiguidance_bot.telemetry.AdminRobotApiClient
import com.example.aiguidance_bot.telemetry.DamanCommand
import com.example.aiguidance_bot.telemetry.DamanRobotController
import com.example.aiguidance_bot.telemetry.ReemanSavedPosition
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject

/**
 * Displays the live robot camera stream.
 *
 * - User APK (BuildConfig.IS_ADMIN == false): View-only mode.
 * - Admin APK (BuildConfig.IS_ADMIN == true): Shows 4 press-and-hold movement buttons
 *   (Front, Back, Left, Right) at the bottom. Holding a button continuously moves the robot;
 *   releasing the button immediately sends a stop command.
 *
 * NOTE: Set the default robot camera URL in `gradle.properties` under `robotCameraUrl=`
 * (or tap the "URL" button in the top bar to test a URL at runtime).
 */
class RobotCameraActivity : AppCompatActivity() {

    companion object {
        // TODO: You can also set the default stream URL in gradle.properties (`robotCameraUrl=`)
        private const val HOLD_PULSE_INTERVAL_MS = 200L
        private const val CAMERA_RECONNECT_DELAY_MS = 3000L
        private const val MINIMAP_POLL_INTERVAL_MS = 1200L
        private const val STEP_LINEAR_CM = 15
        private const val STEP_TURN_DEG = 15
    }

    private lateinit var webView: WebView
    private lateinit var layoutPlaceholder: LinearLayout
    private lateinit var tvCameraTitle: TextView
    private lateinit var tvCameraStatus: TextView
    private lateinit var tvPlaceholderTitle: TextView
    private lateinit var tvPlaceholderSubtitle: TextView
    private lateinit var layoutAdminControls: LinearLayout
    private lateinit var tvControlStatus: TextView
    private lateinit var btnReturnCharge: Button
    private lateinit var btnAdminReturn: Button
    private lateinit var btnAdminEStop: Button
    private lateinit var btnReemanCancelNav: Button
    private var lastAutoChargeAtMs: Long = 0L
    private lateinit var btnOpenSlamMap: Button
    private lateinit var btnToggleMiniMap: Button
    private lateinit var cardMiniMap: LinearLayout
    private lateinit var miniMapView: MiniMapView
    private lateinit var tvMiniMapPose: TextView
    private lateinit var tvRecordingStatus: TextView
    private lateinit var layoutUserGuidance: LinearLayout
    private lateinit var tvGuidanceStatus: TextView
    private lateinit var btnSelectAndGuide: Button
    private lateinit var btnStopGuidance: Button

    private var robotController = DamanRobotController()
    private val miniMapClient = OkHttpClient.Builder()
        .connectTimeout(2, TimeUnit.SECONDS)
        .readTimeout(2, TimeUnit.SECONDS)
        .build()
    private var holdJob: Job? = null
    private var guidancePollJob: Job? = null
    private var cameraReconnectJob: Job? = null
    private var miniMapPollJob: Job? = null
    private var activeDirection: String? = null
    private var isRecordingRoute: Boolean = false
    private var isRecordingClosedLoop: Boolean = false
    private var isPatrolLoopRunning: Boolean = false
    private var isMiniMapVisible: Boolean = true
    private val recordedLoopPoints = mutableListOf<MiniMapPoint>()
    private var recordingGenerateReverse: Boolean = true
    private var recordingLabel: String = ""
    private var textToSpeech: TextToSpeech? = null
    private var isTtsReady: Boolean = false
    private var lastSpokenState: String? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_robot_camera)

        val rootView = findViewById<View>(R.id.robotCameraRoot)
        val cameraHeader = findViewById<View>(R.id.cameraHeader)
        layoutAdminControls = findViewById(R.id.layoutAdminControls)
        layoutUserGuidance = findViewById(R.id.layoutUserGuidance)
        val headerBaseTop = cameraHeader.paddingTop
        val bottomContainer = findViewById<View>(R.id.bottomControlsContainer)
        val controlsBaseBottom = bottomContainer.paddingBottom

        ViewCompat.setOnApplyWindowInsetsListener(rootView) { _, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            cameraHeader.setPadding(
                cameraHeader.paddingLeft,
                headerBaseTop + bars.top,
                cameraHeader.paddingRight,
                cameraHeader.paddingBottom
            )
            bottomContainer.setPadding(
                bottomContainer.paddingLeft,
                bottomContainer.paddingTop,
                bottomContainer.paddingRight,
                controlsBaseBottom + bars.bottom
            )
            insets
        }

        webView = findViewById(R.id.webViewRobotCamera)
        layoutPlaceholder = findViewById(R.id.layoutCameraPlaceholder)
        tvCameraTitle = findViewById(R.id.tvCameraTitle)
        tvCameraStatus = findViewById(R.id.tvCameraStatus)
        tvPlaceholderTitle = findViewById(R.id.tvPlaceholderTitle)
        tvPlaceholderSubtitle = findViewById(R.id.tvPlaceholderSubtitle)
        tvControlStatus = findViewById(R.id.tvControlStatus)
        btnReturnCharge = findViewById(R.id.btnReturnCharge)
        btnAdminReturn = findViewById(R.id.btnAdminReturn)
        btnAdminEStop = findViewById(R.id.btnAdminEStop)
        btnReemanCancelNav = findViewById(R.id.btnReemanCancelNav)
        btnOpenSlamMap = findViewById(R.id.btnOpenSlamMap)
        btnToggleMiniMap = findViewById(R.id.btnToggleMiniMap)
        cardMiniMap = findViewById(R.id.cardMiniMap)
        miniMapView = findViewById(R.id.miniMapView)
        tvMiniMapPose = findViewById(R.id.tvMiniMapPose)
        tvRecordingStatus = findViewById(R.id.tvRecordingStatus)
        tvGuidanceStatus = findViewById(R.id.tvGuidanceStatus)
        btnSelectAndGuide = findViewById(R.id.btnSelectAndGuide)
        btnStopGuidance = findViewById(R.id.btnStopGuidance)

        val btnBack = findViewById<ImageButton>(R.id.btnCameraBack)
        if (isTaskRoot) {
            btnBack.visibility = View.GONE
        } else {
            btnBack.setOnClickListener { finish() }
        }
        findViewById<ImageButton>(R.id.btnCameraRefresh).setOnClickListener {
            cameraReconnectJob?.cancel()
            loadCameraStream()
        }
        findViewById<Button>(R.id.btnSetCameraUrl).setOnClickListener { showSetCameraUrlDialog() }

        configureWebView()
        configureRoleMode()
        loadCameraStream()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun configureWebView() {
        webView.setBackgroundColor(Color.BLACK)
        webView.settings.apply {
            javaScriptEnabled = true
            loadWithOverviewMode = true
            useWideViewPort = true
            builtInZoomControls = false
            displayZoomControls = false
            cacheMode = WebSettings.LOAD_NO_CACHE
            mediaPlaybackRequiresUserGesture = false
        }
        webView.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                if (!url.isNullOrBlank() && url != "about:blank") {
                    cameraReconnectJob?.cancel()
                    tvCameraStatus.text = if (BuildConfig.IS_ADMIN) {
                        "Live • Admin Control"
                    } else {
                        "Live • View Only"
                    }
                }
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                super.onReceivedError(view, request, error)
                if (request?.isForMainFrame == true) {
                    showPlaceholder(
                        title = "Cannot Connect to Robot Camera",
                        subtitle = "Auto-retrying every 3s... Check that the robot stream URL is reachable."
                    )
                    tvCameraStatus.text = "Disconnected (retrying...)"
                    scheduleCameraReconnect()
                }
            }
        }
    }

    private fun configureRoleMode() {
        if (BuildConfig.IS_ADMIN) {
            tvCameraTitle.text = "Robot Camera (Admin)"
            tvCameraStatus.text = "Admin Control Mode"
            layoutAdminControls.visibility = View.VISIBLE
            layoutUserGuidance.visibility = View.GONE
            btnOpenSlamMap.visibility = View.VISIBLE
            btnOpenSlamMap.setOnClickListener {
                startActivity(Intent(this, SlamMapActivity::class.java))
            }
            isMiniMapVisible = false
            btnToggleMiniMap.visibility = View.GONE
            cardMiniMap.visibility = View.GONE
            setupAdminHoldControls()
        } else {
            tvCameraTitle.text = "Robot Guidance & Camera"
            tvCameraStatus.text = "Guidance Mode"
            layoutAdminControls.visibility = View.GONE
            btnOpenSlamMap.visibility = View.GONE
            btnToggleMiniMap.visibility = View.GONE
            cardMiniMap.visibility = View.GONE
            layoutUserGuidance.visibility = View.VISIBLE
            setupUserGuidanceControls()
        }
    }

    private fun setupAdminHoldControls() {
        bindHoldButton(findViewById(R.id.btnMoveFront), "forward", STEP_LINEAR_CM, "Front")
        bindHoldButton(findViewById(R.id.btnMoveBack), "backward", STEP_LINEAR_CM, "Back")
        bindHoldButton(findViewById(R.id.btnMoveLeft), "left", STEP_TURN_DEG, "Left")
        bindHoldButton(findViewById(R.id.btnMoveRight), "right", STEP_TURN_DEG, "Right")

        btnReturnCharge.setOnClickListener { triggerReturnToCharge(isAuto = false, dockType = 1) }
        btnAdminReturn.setOnClickListener { triggerReturnFromCharge() }
        btnReemanCancelNav.setOnClickListener { triggerCancelReemanNav() }
        btnAdminEStop.setOnClickListener { triggerEmergencyStop() }
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun bindHoldButton(button: Button, command: String, amount: Int, label: String) {
        button.setOnTouchListener { v, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    // Prevent conflicting multi-button presses
                    if (activeDirection != null && activeDirection != command) {
                        return@setOnTouchListener true
                    }
                    v.isPressed = true
                    v.alpha = 0.75f
                    v.scaleX = 0.96f
                    v.scaleY = 0.96f
                    startHoldMovement(command, amount, label)
                    true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    v.isPressed = false
                    v.alpha = 1.0f
                    v.scaleX = 1.0f
                    v.scaleY = 1.0f
                    if (activeDirection == command) {
                        stopHoldMovement()
                    }
                    true
                }
                else -> false
            }
        }
    }

    private fun startHoldMovement(command: String, amount: Int, label: String) {
        activeDirection = command
        holdJob?.cancel()
        tvControlStatus.text = "Moving: $label (hold to continue)"

        holdJob = lifecycleScope.launch {
            while (isActive && activeDirection == command) {
                if (isRecordingClosedLoop) {
                    val recRes = robotController.sendBackendTeleop(
                        command = command,
                        amount = amount,
                        speed = DamanRobotController.DEFAULT_SPEED
                    )
                    if (recRes.isFailure) {
                        val err = recRes.exceptionOrNull()?.message ?: "Backend unreachable"
                        tvControlStatus.text = "Record $label failed: $err"
                    } else {
                        tvControlStatus.text = "● Recording Loop: $label"
                        val count = recRes.getOrNull()?.optJSONObject("recording")?.optInt("command_count", 0) ?: 0
                        tvRecordingStatus.text = "● REC LOOP ($recordingLabel): $count steps"
                    }
                } else {
                    val res = robotController.sendCommand(
                        DamanCommand(
                            command = command,
                            amount = amount,
                            speed = DamanRobotController.DEFAULT_SPEED
                        )
                    )
                    if (res.isFailure) {
                        val err = res.exceptionOrNull()?.message ?: "Bridge unreachable"
                        tvControlStatus.text = "Move $label failed: $err"
                    } else {
                        tvControlStatus.text = "Moving: $label"
                        if (isRecordingRoute) {
                            val recRes = robotController.recordRouteCommand(
                                command = command,
                                amount = amount,
                                speed = DamanRobotController.DEFAULT_SPEED
                            )
                            recRes.onSuccess { status ->
                                val count = status.optInt("recorded_command_count", 0)
                                val distM = status.optDouble("total_distance_m", 0.0)
                                tvRecordingStatus.text = String.format(
                                    "● REC: %s (%d steps • %.2f m)",
                                    recordingLabel,
                                    count,
                                    distM
                                )
                            }
                        }
                    }
                }
                delay(HOLD_PULSE_INTERVAL_MS)
            }
        }
    }

    private fun stopHoldMovement() {
        val wasMoving = activeDirection != null || holdJob?.isActive == true
        activeDirection = null
        holdJob?.cancel()
        holdJob = null

        if (BuildConfig.IS_ADMIN && wasMoving) {
            tvControlStatus.text = "Stopped"
            lifecycleScope.launch {
                val res = robotController.stop()
                if (res.isFailure) {
                    tvControlStatus.text = "Stop sent (bridge unreachable)"
                } else {
                    tvControlStatus.text = "Stopped • Hold a button to move"
                }
            }
        }
    }

    private fun currentCameraUrl(): String {
        return PreferencesHelper.getRobotCameraUrl(this, BuildConfig.ROBOT_CAMERA_URL)
    }

    private fun currentBridgeUrl(): String {
        return PreferencesHelper.getRobotBridgeUrl(this, BuildConfig.ROBOT_BRIDGE_URL)
    }

    private fun currentBackendUrl(): String {
        return PreferencesHelper.getBackendUrl(this, BuildConfig.WORKSHOP_BACKEND_URL)
    }

    private fun refreshRobotController(@Suppress("UNUSED_PARAMETER") cameraUrl: String) {
        robotController = DamanRobotController(
            baseUrlProvider = { currentBridgeUrl() },
            backendBaseUrlProvider = { currentBackendUrl() }
        )
    }

    private fun loadCameraStream() {
        val url = currentCameraUrl()
        refreshRobotController(url)
        if (url.isBlank()) {
            webView.loadUrl("about:blank")
            webView.visibility = View.GONE
            showPlaceholder(
                title = "Robot Camera URL Not Set",
                subtitle = "Insert your robot stream URL in gradle.properties (robotCameraUrl=) or tap 'URL' above to connect now."
            )
            tvCameraStatus.text = "No Camera URL"
            return
        }

        layoutPlaceholder.visibility = View.GONE
        webView.visibility = View.VISIBLE
        tvCameraStatus.text = "Connecting..."
        val lower = url.lowercase()
        if (lower.endsWith("/video_feed") || lower.contains("mjpeg") || lower.endsWith(".mjpg")) {
            val escapedUrl = url.replace("\"", "&quot;")
            val html = """
                <!DOCTYPE html>
                <html>
                <head>
                  <meta name="viewport" content="width=device-width,initial-scale=1.0">
                  <style>
                    html,body{margin:0;padding:0;width:100%;height:100%;background:#000;overflow:hidden;display:flex;align-items:center;justify-content:center;}
                    img{width:100%;height:100%;object-fit:contain;display:block;}
                  </style>
                </head>
                <body>
                  <img src="$escapedUrl" alt="Robot Camera" />
                </body>
                </html>
            """.trimIndent()
            webView.loadDataWithBaseURL(url, html, "text/html", "utf-8", null)
        } else {
            val headers = mapOf("ngrok-skip-browser-warning" to "true")
            webView.loadUrl(url, headers)
        }
    }

    private fun showPlaceholder(title: String, subtitle: String) {
        webView.visibility = View.GONE
        layoutPlaceholder.visibility = View.VISIBLE
        tvPlaceholderTitle.text = title
        tvPlaceholderSubtitle.text = subtitle
    }

    private fun setupUserGuidanceControls() {
        textToSpeech = TextToSpeech(this) { status ->
            if (status == TextToSpeech.SUCCESS) {
                val res = textToSpeech?.setLanguage(Locale.forLanguageTag(BuildConfig.SPEECH_LOCALE))
                isTtsReady = res != TextToSpeech.LANG_MISSING_DATA &&
                    res != TextToSpeech.LANG_NOT_SUPPORTED
            }
        }
        btnSelectAndGuide.setOnClickListener { showUserGuidanceDialog() }
        btnStopGuidance.setOnClickListener {
            guidancePollJob?.cancel()
            lastSpokenState = null
            lifecycleScope.launch {
                robotController.stopGuidance()
                robotController.stop()
                tvGuidanceStatus.text = "Guidance stopped • Select a route to start again"
                btnStopGuidance.visibility = View.GONE
                btnSelectAndGuide.isEnabled = true
                speakGuidance("Guidance stopped.")
            }
        }
    }

    private fun speakGuidance(text: String) {
        if (!isTtsReady) return
        textToSpeech?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "guidance_${System.currentTimeMillis()}")
    }

    private fun buildLocationSelectorView(includeReverseCheckbox: Boolean): Triple<LinearLayout, Spinner, Pair<Spinner, CheckBox?>> {
        val rooms = FtmkLocationDatabase.rooms
        val labels = rooms.map { "${it.nameEnglish} (${it.block}, L${it.level})" }
        val defaultStartIdx = rooms.indexOfFirst { it.id == "ai_lab_1" }.coerceAtLeast(0)
        val defaultEndIdx = rooms.indexOfFirst { it.id == "ai_lab_4" }.coerceAtLeast(0)

        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 24, 48, 12)
        }
        val tvStart = TextView(this).apply { text = "Starting Point:" }
        val spStart = Spinner(this).apply {
            adapter = ArrayAdapter(this@RobotCameraActivity, android.R.layout.simple_spinner_dropdown_item, labels)
            setSelection(defaultStartIdx)
        }
        val tvEnd = TextView(this).apply {
            text = "Destination:"
            setPadding(0, 20, 0, 0)
        }
        val spEnd = Spinner(this).apply {
            adapter = ArrayAdapter(this@RobotCameraActivity, android.R.layout.simple_spinner_dropdown_item, labels)
            setSelection(defaultEndIdx)
        }
        container.addView(tvStart)
        container.addView(spStart)
        container.addView(tvEnd)
        container.addView(spEnd)

        val cbReverse = if (includeReverseCheckbox) {
            CheckBox(this).apply {
                text = "Also generate reverse path (End → Start)"
                isChecked = true
                setPadding(0, 16, 0, 0)
            }.also { container.addView(it) }
        } else {
            null
        }

        return Triple(container, spStart, spEnd to cbReverse)
    }

    private fun showUserGuidanceDialog() {
        val rooms = FtmkLocationDatabase.rooms
        val (container, spStart, endAndCb) = buildLocationSelectorView(includeReverseCheckbox = true)
        val spEnd = endAndCb.first
        val cbAutoReturn = endAndCb.second?.apply {
            text = "Auto-return robot to start after arrival"
            isChecked = true
        }

        AlertDialog.Builder(this)
            .setTitle("Start Robot Guidance")
            .setMessage("Choose your starting point and destination. The robot will guide you there.")
            .setView(container)
            .setPositiveButton("Start Guidance") { _, _ ->
                val startRoom = rooms[spStart.selectedItemPosition]
                val endRoom = rooms[spEnd.selectedItemPosition]
                if (startRoom.id == endRoom.id) {
                    Toast.makeText(this, "Start and destination must be different.", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                val autoReturn = cbAutoReturn?.isChecked ?: true
                lifecycleScope.launch {
                    tvGuidanceStatus.text = "Preparing route: ${startRoom.nameEnglish} → ${endRoom.nameEnglish}..."
                    val res = robotController.startGuidance(
                        startId = startRoom.id,
                        startName = startRoom.nameEnglish,
                        destinationId = endRoom.id,
                        destinationName = endRoom.nameEnglish,
                        autoReturn = autoReturn
                    )
                    res.onSuccess {
                        btnStopGuidance.visibility = View.VISIBLE
                        btnSelectAndGuide.isEnabled = false
                        lastSpokenState = "RUNNING"
                        speakGuidance("Guiding you from ${startRoom.nameEnglish} to ${endRoom.nameEnglish}.")
                        startGuidanceStatusPolling("${startRoom.nameEnglish} → ${endRoom.nameEnglish}", endRoom.nameEnglish)
                    }.onFailure { err ->
                        tvGuidanceStatus.text = "Guidance failed: ${err.message}"
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun startGuidanceStatusPolling(routeLabel: String, destinationName: String) {
        guidancePollJob?.cancel()
        guidancePollJob = lifecycleScope.launch {
            while (isActive) {
                val statusRes = robotController.getGuidanceStatus()
                statusRes.onSuccess { json ->
                    val state = json.optString("state", "IDLE")
                    val step = json.optInt("current_step_index", 0)
                    val total = json.optInt("total_steps", 0)
                    val pct = json.optInt("progress_pct", 0)
                    val meta = json.optJSONObject("guidance")
                    val source = meta?.optString("source", "") ?: ""
                    val sourceTag = if (source == "recorded_route") "Recorded Path" else "Map Route"

                    val alert = json.optString("obstacle_alert", "")
                    val stateChanged = state != lastSpokenState
                    lastSpokenState = state

                    when (state) {
                        "RUNNING" -> {
                            tvGuidanceStatus.text = "Guiding ($sourceTag): $routeLabel • Step $step/$total ($pct%)"
                        }
                        "RETURNING" -> {
                            tvGuidanceStatus.text = "Arrived! Returning to start • Step $step/$total ($pct%)"
                            if (stateChanged) {
                                speakGuidance("We have arrived at $destinationName. I am returning to the starting point.")
                            }
                        }
                        "AVOIDING_OBSTACLE" -> {
                            tvGuidanceStatus.text = if (alert.isNotBlank()) {
                                "⚠ $alert"
                            } else {
                                "⚠ Obstacle within 15 cm — finding alternative path..."
                            }
                            if (stateChanged) {
                                speakGuidance("Obstacle detected within 15 centimeters. Finding an alternative path.")
                            }
                        }
                        "COMPLETED" -> {
                            val detours = json.optInt("detour_count", 0)
                            val detourNote = if (detours > 0) " • $detours detour(s)" else ""
                            tvGuidanceStatus.text = "Arrived! $routeLabel completed ($total steps$detourNote)"
                            btnStopGuidance.visibility = View.GONE
                            btnSelectAndGuide.isEnabled = true
                            if (stateChanged) {
                                speakGuidance("We have arrived at $destinationName.")
                            }
                            guidancePollJob?.cancel()
                        }
                        "ERROR" -> {
                            val err = json.optString("last_error", "Unknown error")
                            tvGuidanceStatus.text = "Guidance error: $err"
                            btnStopGuidance.visibility = View.GONE
                            btnSelectAndGuide.isEnabled = true
                            if (stateChanged) {
                                speakGuidance("Guidance stopped. Please check the screen.")
                            }
                            guidancePollJob?.cancel()
                        }
                        else -> {
                            tvGuidanceStatus.text = "Guidance stopped"
                            btnStopGuidance.visibility = View.GONE
                            btnSelectAndGuide.isEnabled = true
                            guidancePollJob?.cancel()
                        }
                    }
                }
                delay(600L)
            }
        }
    }

    private fun showStartRecordingDialog() {
        val rooms = FtmkLocationDatabase.rooms
        val (container, spStart, endAndCb) = buildLocationSelectorView(includeReverseCheckbox = true)
        val spEnd = endAndCb.first
        val cbReverse = endAndCb.second!!

        AlertDialog.Builder(this)
            .setTitle("Record Robot Path")
            .setMessage("Select start & destination, then drive the robot using the directional buttons.")
            .setView(container)
            .setPositiveButton("Start Recording") { _, _ ->
                val startRoom = rooms[spStart.selectedItemPosition]
                val endRoom = rooms[spEnd.selectedItemPosition]
                if (startRoom.id == endRoom.id) {
                    Toast.makeText(this, "Start and destination must be different.", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                recordingGenerateReverse = cbReverse.isChecked
                lifecycleScope.launch {
                    val res = robotController.startRouteRecording(
                        startId = startRoom.id,
                        startName = startRoom.nameEnglish,
                        endId = endRoom.id,
                        endName = endRoom.nameEnglish
                    )
                    res.onSuccess {
                        isRecordingRoute = true
                        recordingLabel = "${startRoom.nameEnglish} → ${endRoom.nameEnglish}"
                        tvRecordingStatus.visibility = View.VISIBLE
                        tvRecordingStatus.text = "● REC: $recordingLabel (0 steps • 0.00 m)"
                    }.onFailure { err ->
                        Toast.makeText(
                            this@RobotCameraActivity,
                            "Failed to start recording: ${err.message}",
                            Toast.LENGTH_LONG
                        ).show()
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showStopRecordingDialog() {
        AlertDialog.Builder(this)
            .setTitle("Finish Path Recording")
            .setMessage("Save '$recordingLabel' to the system?")
            .setPositiveButton("Save Path") { _, _ ->
                lifecycleScope.launch {
                    val res = robotController.stopRouteRecording(generateReverse = recordingGenerateReverse)
                    res.onSuccess { saved ->
                        val dist = saved.optDouble("total_distance_m", 0.0)
                        val count = saved.optInt("command_count", 0)
                        val revName = saved.optString("reverse_route_name", "")
                        val msg = if (revName.isNotBlank()) {
                            "Saved $recordingLabel ($count steps, ${dist}m) + reverse"
                        } else {
                            "Saved $recordingLabel ($count steps, ${dist}m)"
                        }
                        resetRecordingUi()
                        Toast.makeText(this@RobotCameraActivity, msg, Toast.LENGTH_LONG).show()
                    }.onFailure { err ->
                        Toast.makeText(
                            this@RobotCameraActivity,
                            "Save failed: ${err.message}",
                            Toast.LENGTH_LONG
                        ).show()
                    }
                }
            }
            .setNeutralButton("Discard") { _, _ ->
                lifecycleScope.launch {
                    robotController.cancelRouteRecording()
                    resetRecordingUi()
                    Toast.makeText(this@RobotCameraActivity, "Recording discarded", Toast.LENGTH_SHORT).show()
                }
            }
            .setNegativeButton("Keep Recording", null)
            .show()
    }

    private fun resetRecordingUi() {
        isRecordingRoute = false
        recordingLabel = ""
        tvRecordingStatus.visibility = View.GONE
        tvRecordingStatus.text = ""
    }

    private fun showSavedRoutesDialog() {
        lifecycleScope.launch {
            val res = robotController.listRecordedRoutes()
            res.onSuccess { json ->
                val arr = json.optJSONArray("routes")
                if (arr == null || arr.length() == 0) {
                    AlertDialog.Builder(this@RobotCameraActivity)
                        .setTitle("Saved Robot Paths")
                        .setMessage("No point-to-point paths recorded yet. Tap 'Record Path' to record one.")
                        .setPositiveButton("OK", null)
                        .show()
                    return@onSuccess
                }
                val routeNames = (0 until arr.length()).map { i ->
                    arr.getJSONObject(i).optString("name", "Route")
                }
                val items = (0 until arr.length()).map { i ->
                    val r = arr.getJSONObject(i)
                    val name = routeNames[i]
                    val steps = r.optInt("command_count", 0)
                    val dist = r.optDouble("total_distance_m", 0.0)
                    "$name ($steps steps • ${dist}m)"
                }.toTypedArray()

                AlertDialog.Builder(this@RobotCameraActivity)
                    .setTitle("Saved Robot Paths (${items.size})")
                    .setItems(items) { _, which ->
                        val selectedName = routeNames[which]
                        AlertDialog.Builder(this@RobotCameraActivity)
                            .setTitle("Manage Path")
                            .setMessage("Delete '$selectedName'?")
                            .setPositiveButton("Delete") { _, _ ->
                                lifecycleScope.launch {
                                    robotController.deleteRecordedRoute(selectedName)
                                        .onSuccess {
                                            Toast.makeText(
                                                this@RobotCameraActivity,
                                                "Deleted '$selectedName'",
                                                Toast.LENGTH_SHORT
                                            ).show()
                                            showSavedRoutesDialog()
                                        }
                                        .onFailure { err ->
                                            Toast.makeText(
                                                this@RobotCameraActivity,
                                                "Delete failed: ${err.message}",
                                                Toast.LENGTH_LONG
                                            ).show()
                                        }
                                }
                            }
                            .setNegativeButton("Cancel", null)
                            .show()
                    }
                    .setPositiveButton("Close", null)
                    .show()
            }.onFailure { err ->
                Toast.makeText(
                    this@RobotCameraActivity,
                    "Could not load routes: ${err.message}",
                    Toast.LENGTH_LONG
                ).show()
            }
        }
    }

    private fun showSetCameraUrlDialog() {
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 24, 48, 16)
        }

        val cameraLabel = TextView(this).apply {
            text = "Robot Tablet Camera URL"
            textSize = 13f
        }
        val cameraInput = EditText(this).apply {
            hint = "http://192.168.0.43:8090/video_feed"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setText(currentCameraUrl())
        }
        container.addView(cameraLabel)
        container.addView(cameraInput)

        val bridgeInput: EditText?
        val backendInput: EditText?
        if (BuildConfig.IS_ADMIN) {
            val bridgeLabel = TextView(this).apply {
                text = "Robot Bridge Control URL (Reeman :80 / Sim :8088)"
                textSize = 13f
                setPadding(0, 24, 0, 0)
            }
            val bInput = EditText(this).apply {
                hint = "http://192.168.0.238"
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
                setText(currentBridgeUrl())
            }
            container.addView(bridgeLabel)
            container.addView(bInput)
            bridgeInput = bInput

            val backendLabel = TextView(this).apply {
                text = "FastAPI Backend URL (PC :8000 / ngrok)"
                textSize = 13f
                setPadding(0, 24, 0, 0)
            }
            val apiInput = EditText(this).apply {
                hint = "http://192.168.0.23:8000"
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
                setText(currentBackendUrl())
            }
            container.addView(backendLabel)
            container.addView(apiInput)
            backendInput = apiInput
        } else {
            bridgeInput = null
            backendInput = null
        }

        val dialogTitle = if (BuildConfig.IS_ADMIN) "Robot URLs (Camera, Bridge & Backend)" else "Robot Camera Stream URL"
        val dialogMessage = if (BuildConfig.IS_ADMIN) {
            "Enter the tablet camera URL (8090), Reeman robot URL (http://192.168.0.238), and FastAPI backend URL (http://<PC_IP>:8000 or ngrok https://...). Leave blank to use gradle.properties."
        } else {
            "Enter the robot's live camera URL (saved on this device). Leave blank to use gradle.properties."
        }

        AlertDialog.Builder(this)
            .setTitle(dialogTitle)
            .setMessage(dialogMessage)
            .setView(container)
            .setPositiveButton("Save & Connect") { _, _ ->
                PreferencesHelper.setRobotCameraUrl(this, cameraInput.text?.toString().orEmpty())
                if (bridgeInput != null) {
                    PreferencesHelper.setRobotBridgeUrl(this, bridgeInput.text?.toString().orEmpty())
                }
                if (backendInput != null) {
                    PreferencesHelper.setBackendUrl(this, backendInput.text?.toString().orEmpty())
                }
                loadCameraStream()
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun scheduleCameraReconnect() {
        if (currentCameraUrl().isBlank()) return
        if (cameraReconnectJob?.isActive == true) return
        cameraReconnectJob = lifecycleScope.launch {
            delay(CAMERA_RECONNECT_DELAY_MS)
            if (isActive && currentCameraUrl().isNotBlank()) {
                loadCameraStream()
            }
        }
    }

    private fun startMiniMapPolling() {
        if (!BuildConfig.IS_ADMIN) return
        miniMapPollJob?.cancel()
        miniMapPollJob = lifecycleScope.launch {
            while (isActive) {
                pollAndRenderMiniMap()
                delay(MINIMAP_POLL_INTERVAL_MS)
            }
        }
    }

    private fun stopMiniMapPolling() {
        miniMapPollJob?.cancel()
        miniMapPollJob = null
    }

    private var batteryPollTick: Int = 0

    private suspend fun pollAndRenderMiniMap() {
        // When the mini-map is hidden (default in Admin mode), skip polling the 2 backend
        // mini-map endpoints and /reeman/pose so teleop and button commands stay fast.
        if (!isMiniMapVisible && !isRecordingClosedLoop) {
            batteryPollTick++
            if (robotController.isReemanBridgeUrl() && (batteryPollTick == 1 || batteryPollTick % 4 == 0)) {
                robotController.fetchReemanBatteryStatus().getOrNull()?.let { batJson ->
                    val battery = batJson.optInt("battery", 100)
                    val chargeFlag = batJson.optInt("chargeFlag", 0)
                    val estop = batJson.optInt("emergencyButton", 0)
                    val nowMs = System.currentTimeMillis()
                    if (estop == 1) {
                        tvControlStatus.text = "⚠ Robot E-STOP is pressed — release physical E-STOP to move"
                    } else if (battery < 20 && chargeFlag == 0 && (nowMs - lastAutoChargeAtMs >= 45_000L)) {
                        lastAutoChargeAtMs = nowMs
                        triggerReturnToCharge(isAuto = true, batteryPct = battery, dockType = 1)
                    } else if (battery < 20 && chargeFlag == 0) {
                        tvControlStatus.text = "Low battery ($battery%) — return to charger"
                    }
                }
            }
            return
        }

        val backend = currentBackendUrl()
        if (backend.isBlank()) return

        val (statusJson, patrolJson) = withContext(Dispatchers.IO) {
            val s = runCatching {
                miniMapClient.newCall(
                    Request.Builder()
                        .url("$backend/api/v1/robot/status")
                        .addHeader("ngrok-skip-browser-warning", "true")
                        .get()
                        .build()
                ).execute().use { if (it.isSuccessful) it.body?.string() else null }
            }.getOrNull()

            val p = runCatching {
                miniMapClient.newCall(
                    Request.Builder()
                        .url("$backend/api/v1/robot/patrol/status")
                        .addHeader("ngrok-skip-browser-warning", "true")
                        .get()
                        .build()
                ).execute().use { if (it.isSuccessful) it.body?.string() else null }
            }.getOrNull()
            s to p
        }

        var posePt: MiniMapPoint? = null
        var headingDeg = 0f
        var totalDistM: Float? = null
        var patrolPctText = ""
        val trailPts = mutableListOf<MiniMapPoint>()
        val obstaclePts = mutableListOf<MiniMapPoint>()
        val activePatrolPts = mutableListOf<MiniMapPoint>()

        if (robotController.isReemanBridgeUrl()) {
            val reemanPoseRes = robotController.fetchReemanPose()
            reemanPoseRes.getOrNull()?.let { poseJson ->
                if (poseJson.has("x") && poseJson.has("y")) {
                    posePt = MiniMapPoint(
                        poseJson.optDouble("x", 0.0).toFloat(),
                        poseJson.optDouble("y", 0.0).toFloat()
                    )
                    headingDeg = Math.toDegrees(poseJson.optDouble("theta", 0.0)).toFloat()
                }
            }
            val batRes = robotController.fetchReemanBatteryStatus()
            batRes.getOrNull()?.let { batJson ->
                val battery = batJson.optInt("battery", 100)
                val chargeFlag = batJson.optInt("chargeFlag", 0)
                val estop = batJson.optInt("emergencyButton", 0)
                val nowMs = System.currentTimeMillis()
                if (estop == 1) {
                    tvControlStatus.text = "⚠ Robot E-STOP is pressed — release physical E-STOP to move"
                } else if (battery < 20 && chargeFlag == 0 && (nowMs - lastAutoChargeAtMs >= 45_000L)) {
                    lastAutoChargeAtMs = nowMs
                    triggerReturnToCharge(isAuto = true, batteryPct = battery)
                } else if (battery < 20 && chargeFlag == 0) {
                    tvControlStatus.text = "Low battery ($battery%) — return to charger"
                }
            }
        }

        if (!statusJson.isNullOrBlank()) {
            runCatching {
                val root = JSONObject(statusJson)
                val simState = root.optJSONObject("bridge")?.optJSONObject("sim_state")
                if (simState != null && simState.has("total_distance_m")) {
                    totalDistM = simState.optDouble("total_distance_m", 0.0).toFloat()
                }
                val poseObj = simState?.optJSONObject("pose")
                if (poseObj != null) {
                    posePt = MiniMapPoint(
                        poseObj.optDouble("x_m", 0.0).toFloat(),
                        poseObj.optDouble("y_m", 0.0).toFloat()
                    )
                    headingDeg = poseObj.optDouble("heading_deg", 0.0).toFloat()
                } else if (posePt == null) {
                    val reemanBridgePose = root.optJSONObject("bridge")?.optJSONObject("pose")
                    if (reemanBridgePose != null && reemanBridgePose.has("x") && reemanBridgePose.has("y")) {
                        posePt = MiniMapPoint(
                            reemanBridgePose.optDouble("x", 0.0).toFloat(),
                            reemanBridgePose.optDouble("y", 0.0).toFloat()
                        )
                        headingDeg = Math.toDegrees(reemanBridgePose.optDouble("theta", 0.0)).toFloat()
                    }
                }
                val trailArr = simState?.optJSONArray("trail")
                if (trailArr != null) {
                    for (i in 0 until trailArr.length()) {
                        val item = trailArr.optJSONObject(i) ?: continue
                        trailPts.add(
                            MiniMapPoint(
                                item.optDouble("x_m", 0.0).toFloat(),
                                item.optDouble("y_m", 0.0).toFloat()
                            )
                        )
                    }
                }
                val obsArr = simState?.optJSONArray("obstacles")
                if (obsArr != null) {
                    for (i in 0 until obsArr.length()) {
                        val item = obsArr.optJSONObject(i) ?: continue
                        obstaclePts.add(
                            MiniMapPoint(
                                item.optDouble("x_m", 0.0).toFloat(),
                                item.optDouble("y_m", 0.0).toFloat()
                            )
                        )
                    }
                }
            }
        }

        if (!patrolJson.isNullOrBlank()) {
            runCatching {
                val pRoot = JSONObject(patrolJson)
                val state = pRoot.optString("state", "IDLE")
                isPatrolLoopRunning = state == "RUNNING"
                val curStep = pRoot.optInt("current_step_index", 0)
                val totalSteps = pRoot.optInt("total_steps", 0)
                if (isPatrolLoopRunning && totalSteps > 0) {
                    val pct = ((curStep.toFloat() / totalSteps.toFloat()) * 100f).toInt().coerceIn(0, 100)
                    patrolPctText = " • $pct%"
                }

                if (posePt == null) {
                    val lastPose = pRoot.optJSONObject("last_pose")
                    if (lastPose != null) {
                        posePt = MiniMapPoint(
                            lastPose.optDouble("x_m", 0.0).toFloat(),
                            lastPose.optDouble("y_m", 0.0).toFloat()
                        )
                        headingDeg = lastPose.optDouble("heading_deg", 0.0).toFloat()
                    }
                }
                val pathArr = pRoot.optJSONArray("active_patrol_path_points")
                if (pathArr != null) {
                    for (i in 0 until pathArr.length()) {
                        val item = pathArr.optJSONObject(i) ?: continue
                        activePatrolPts.add(
                            MiniMapPoint(
                                item.optDouble("x_m", 0.0).toFloat(),
                                item.optDouble("y_m", 0.0).toFloat()
                            )
                        )
                    }
                }
            }
        }

        if (isRecordingClosedLoop && posePt != null) {
            val prev = recordedLoopPoints.lastOrNull()
            if (prev == null || kotlin.math.hypot((posePt!!.x - prev.x).toDouble(), (posePt!!.y - prev.y).toDouble()) > 0.03) {
                recordedLoopPoints.add(posePt!!)
            }
        }

        val displayPath = if (isRecordingClosedLoop || recordedLoopPoints.isNotEmpty()) {
            recordedLoopPoints.toList()
        } else {
            activePatrolPts.toList()
        }
        miniMapView.updateMap(
            recordedPath = displayPath,
            trail = trailPts,
            pose = posePt,
            headingDeg = headingDeg,
            obstacles = obstaclePts
        )
        val computedDistM = totalDistM ?: MiniMapProjection.totalDistanceMeters(
            if (recordedLoopPoints.size >= 2) recordedLoopPoints else trailPts
        )
        tvMiniMapPose.text = if (posePt != null) {
            String.format(
                Locale.US,
                "Pose: (%.2f, %.2f) • %.0f°\nDist: %.1fm%s",
                posePt!!.x,
                posePt!!.y,
                headingDeg,
                computedDistM,
                patrolPctText
            )
        } else {
            "Pose: Offline\nDist: --"
        }
    }

    private fun triggerReturnToCharge(isAuto: Boolean, batteryPct: Int? = null, dockType: Int = 1) {
        activeDirection = null
        holdJob?.cancel()
        holdJob = null
        val reason = if (isAuto) {
            "Low battery (${batteryPct ?: "<20"}%) — returning to charger..."
        } else if (dockType == 0) {
            "Direct docking onto charger..."
        } else {
            "Returning to charging_pile..."
        }
        tvControlStatus.text = reason
        if (!isAuto) {
            btnReturnCharge.isEnabled = false
            btnReturnCharge.alpha = 0.6f
        }

        lifecycleScope.launch {
            try {
                if (isPatrolLoopRunning) {
                    val api = AdminRobotApiClient(baseUrlProvider = { currentBackendUrl() })
                    api.stopPatrol()
                    isPatrolLoopRunning = false
                }
                val res = robotController.returnToCharge(dockType = dockType)
                if (res.isSuccess) {
                    val msg = when {
                        isAuto -> "Auto-returning to charger (battery ${batteryPct ?: "<20"}%)"
                        dockType == 0 -> "🔌 Direct docking onto charger..."
                        else -> "⚡ Returning to charging_pile..."
                    }
                    tvControlStatus.text = msg
                    if (!isAuto) Toast.makeText(this@RobotCameraActivity, msg, Toast.LENGTH_SHORT).show()
                } else {
                    val err = res.exceptionOrNull()?.message ?: "unreachable"
                    val msg = "Charge failed: $err"
                    tvControlStatus.text = msg
                    if (!isAuto) Toast.makeText(this@RobotCameraActivity, msg, Toast.LENGTH_LONG).show()
                }
            } finally {
                if (!isAuto) {
                    btnReturnCharge.isEnabled = true
                    btnReturnCharge.alpha = 1f
                }
            }
        }
    }

    private fun triggerReturnFromCharge() {
        activeDirection = null
        holdJob?.cancel()
        holdJob = null
        tvControlStatus.text = "Returning to path..."
        btnAdminReturn.isEnabled = false
        btnAdminReturn.alpha = 0.6f

        lifecycleScope.launch {
            try {
                val res = robotController.returnToPatrolPath(resumePatrol = true)
                if (res.isSuccess) {
                    val msg = "↩ Returning to path & resuming navigation..."
                    tvControlStatus.text = msg
                    Toast.makeText(this@RobotCameraActivity, msg, Toast.LENGTH_SHORT).show()
                } else {
                    val err = res.exceptionOrNull()?.message ?: "unreachable"
                    val msg = "Return failed: $err"
                    tvControlStatus.text = msg
                    Toast.makeText(this@RobotCameraActivity, msg, Toast.LENGTH_LONG).show()
                }
            } finally {
                btnAdminReturn.isEnabled = true
                btnAdminReturn.alpha = 1f
            }
        }
    }

    private fun triggerEmergencyStop() {
        activeDirection = null
        holdJob?.cancel()
        holdJob = null
        tvControlStatus.text = "E-STOP triggered!"

        lifecycleScope.launch {
            val bridgeRes = robotController.stop()
            val api = AdminRobotApiClient(baseUrlProvider = { currentBackendUrl() })
            val backendRes = api.emergencyStop()
            isPatrolLoopRunning = false
            tvControlStatus.text = when {
                bridgeRes.isSuccess && backendRes.isSuccess -> "E-STOP sent (Bridge + Patrol halted)"
                backendRes.isSuccess -> "E-STOP sent (Backend patrol halted)"
                bridgeRes.isSuccess -> "E-STOP sent (Bridge stopped)"
                else -> "E-STOP failed — check Bridge & Backend URLs"
            }
            pollAndRenderMiniMap()
        }
    }

    private fun showRecordModePickerDialog() {
        val options = arrayOf(
            "Closed-Loop Patrol (A → B → C → D → A)",
            "Point-to-Point Route (Start → End)"
        )
        AlertDialog.Builder(this)
            .setTitle("Choose Recording Mode")
            .setItems(options) { _, which ->
                if (which == 0) {
                    showClosedLoopRecordDialog()
                } else {
                    showStartRecordingDialog()
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showClosedLoopRecordDialog() {
        val input = EditText(this).apply {
            hint = "e.g. lobby_loop_1"
            setText("patrol_1")
            setSelection(text.length)
        }
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 24, 48, 8)
            addView(input)
        }
        AlertDialog.Builder(this)
            .setTitle("Record Closed-Loop Patrol")
            .setMessage("Position robot at A on the 2D Mini-Map, then drive A → B → C → D. Tap '■ Close Loop' when done to auto-connect D → A.")
            .setView(container)
            .setPositiveButton("Start Recording") { _, _ ->
                val name = input.text?.toString()?.trim().orEmpty()
                if (name.isEmpty()) {
                    Toast.makeText(this, "Patrol name is required", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                lifecycleScope.launch {
                    val res = robotController.startBackendRecording(name)
                    res.onSuccess {
                        isRecordingClosedLoop = true
                        recordingLabel = name
                        recordedLoopPoints.clear()
                        tvRecordingStatus.visibility = View.VISIBLE
                        tvRecordingStatus.text = "● REC LOOP ($name): Drive A → B → C → D"
                    }.onFailure { err ->
                        Toast.makeText(
                            this@RobotCameraActivity,
                            "Start failed: ${err.message}",
                            Toast.LENGTH_LONG
                        ).show()
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun stopClosedLoopRecording() {
        lifecycleScope.launch {
            val res = robotController.stopBackendRecording(autoCloseLoop = true)
            res.onSuccess { body ->
                isRecordingClosedLoop = false
                tvRecordingStatus.visibility = View.GONE
                val savedName = body.optString("name", recordingLabel)
                val count = body.optInt("command_count", 0)
                recordedLoopPoints.firstOrNull()?.let { startPt ->
                    if (recordedLoopPoints.lastOrNull() != startPt) {
                        recordedLoopPoints.add(startPt)
                    }
                }
                Toast.makeText(
                    this@RobotCameraActivity,
                    "Saved closed loop '$savedName' ($count steps, D → A connected)",
                    Toast.LENGTH_LONG
                ).show()
            }.onFailure { err ->
                Toast.makeText(
                    this@RobotCameraActivity,
                    "Stop recording failed: ${err.message}",
                    Toast.LENGTH_LONG
                ).show()
            }
        }
    }

    private fun handlePatrolLoopToggle() {
        if (isPatrolLoopRunning) {
            lifecycleScope.launch {
                val res = robotController.stopBackendPatrol()
                res.onSuccess {
                    isPatrolLoopRunning = false
                    tvControlStatus.text = "Patrol stopped"
                }.onFailure { err ->
                    Toast.makeText(
                        this@RobotCameraActivity,
                        "Stop patrol failed: ${err.message}",
                        Toast.LENGTH_LONG
                    ).show()
                }
            }
            return
        }

        lifecycleScope.launch {
            val api = AdminRobotApiClient(baseUrlProvider = { currentBackendUrl() })
            val listRes = api.listPatrols()
            listRes.onFailure { err ->
                Toast.makeText(
                    this@RobotCameraActivity,
                    "Could not load patrols: ${err.message}",
                    Toast.LENGTH_LONG
                ).show()
            }.onSuccess { patrols ->
                if (patrols.isEmpty()) {
                    Toast.makeText(
                        this@RobotCameraActivity,
                        "No saved patrol loops yet. Tap '● Record' first!",
                        Toast.LENGTH_LONG
                    ).show()
                    return@onSuccess
                }
                val labels = patrols.map {
                    String.format(Locale.US, "%s (%d steps, %.1fm)", it.name, it.commandCount, it.totalDistanceM)
                }.toTypedArray()
                AlertDialog.Builder(this@RobotCameraActivity)
                    .setTitle("Start Patrol Loop")
                    .setItems(labels) { _, which ->
                        val chosen = patrols[which]
                        lifecycleScope.launch {
                            val startRes = robotController.startBackendPatrol(chosen.name)
                            startRes.onSuccess {
                                isPatrolLoopRunning = true
                                tvControlStatus.text = "▶ Patrol '${chosen.name}' running"
                            }.onFailure { err ->
                                Toast.makeText(
                                    this@RobotCameraActivity,
                                    "Start patrol failed: ${err.message}",
                                    Toast.LENGTH_LONG
                                ).show()
                            }
                        }
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            }
        }
    }

    private fun showReemanNavigationDialog() {
        tvControlStatus.text = "Loading saved map positions..."
        lifecycleScope.launch {
            val positions = robotController.fetchReemanPositions().getOrDefault(emptyList())
            val labels = positions.map { pos ->
                String.format(Locale.US, "%s (%.2f, %.2f, %.0f°)", pos.name, pos.x, pos.y, pos.thetaDeg)
            } + listOf("Custom (X, Y, θ°)")

            val builder = AlertDialog.Builder(this@RobotCameraActivity)
                .setTitle("Navigate to Position")
                .setItems(labels.toTypedArray()) { _, which ->
                    if (which < positions.size) {
                        val target = positions[which]
                        dispatchReemanNavGoal(target.x, target.y, Math.toRadians(target.thetaDeg), target.name)
                    } else {
                        showCustomNavOrRelocDialog(isRelocate = false, savedPositions = positions)
                    }
                }
                .setNeutralButton("Resume Navi") { _, _ ->
                    lifecycleScope.launch {
                        val res = robotController.resumeReemanNavigation()
                        tvControlStatus.text = if (res.isSuccess) {
                            "Resumed navigation"
                        } else {
                            "Resume failed: ${res.exceptionOrNull()?.message ?: "unreachable"}"
                        }
                    }
                }
                .setNegativeButton("Close", null)
            builder.show()
        }
    }

    private fun showReemanGivePositionDialog() {
        lifecycleScope.launch {
            val poseJson = robotController.fetchReemanPose().getOrNull()
            val positions = robotController.fetchReemanPositions().getOrDefault(emptyList())
            showCustomNavOrRelocDialog(
                isRelocate = true,
                savedPositions = positions,
                initialX = poseJson?.optDouble("x", 0.0) ?: 0.0,
                initialY = poseJson?.optDouble("y", 0.0) ?: 0.0,
                initialThetaDeg = Math.toDegrees(poseJson?.optDouble("theta", 0.0) ?: 0.0)
            )
        }
    }

    private fun showCustomNavOrRelocDialog(
        isRelocate: Boolean,
        savedPositions: List<ReemanSavedPosition> = emptyList(),
        initialX: Double = 0.0,
        initialY: Double = 0.0,
        initialThetaDeg: Double = 0.0
    ) {
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 24, 48, 8)
        }

        val etX = EditText(this).apply {
            hint = "X (meters)"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL or InputType.TYPE_NUMBER_FLAG_SIGNED
            setText(String.format(Locale.US, "%.2f", initialX))
        }
        val etY = EditText(this).apply {
            hint = "Y (meters)"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL or InputType.TYPE_NUMBER_FLAG_SIGNED
            setText(String.format(Locale.US, "%.2f", initialY))
        }
        val etThetaDeg = EditText(this).apply {
            hint = "Theta (degrees, -180..180)"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL or InputType.TYPE_NUMBER_FLAG_SIGNED
            setText(String.format(Locale.US, "%.1f", initialThetaDeg))
        }

        if (savedPositions.isNotEmpty()) {
            val spinner = Spinner(this)
            val options = listOf("Preset: (manual)") + savedPositions.map { it.name }
            spinner.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, options)
            spinner.setOnItemSelectedListener(object : android.widget.AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: android.widget.AdapterView<*>?, view: View?, position: Int, id: Long) {
                    if (position > 0) {
                        val preset = savedPositions[position - 1]
                        etX.setText(String.format(Locale.US, "%.2f", preset.x))
                        etY.setText(String.format(Locale.US, "%.2f", preset.y))
                        etThetaDeg.setText(String.format(Locale.US, "%.1f", preset.thetaDeg))
                    }
                }
                override fun onNothingSelected(parent: android.widget.AdapterView<*>?) {}
            })
            container.addView(spinner)
        }

        container.addView(etX)
        container.addView(etY)
        container.addView(etThetaDeg)

        val title = if (isRelocate) "Give Position (Relocate)" else "Navigate to Coordinates"
        val primaryLabel = if (isRelocate) "Relocate Here" else "Start Navi"

        val dialog = AlertDialog.Builder(this)
            .setTitle(title)
            .setView(container)
            .setPositiveButton(primaryLabel) { _, _ ->
                val x = etX.text.toString().toDoubleOrNull()
                val y = etY.text.toString().toDoubleOrNull()
                val thetaDeg = etThetaDeg.text.toString().toDoubleOrNull() ?: 0.0
                if (x == null || y == null) {
                    Toast.makeText(this, "Enter valid X and Y numbers.", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                val thetaRad = Math.toRadians(thetaDeg)
                if (isRelocate) {
                    dispatchReemanReloc(x, y, thetaRad)
                } else {
                    dispatchReemanNavGoal(x, y, thetaRad, String.format(Locale.US, "(%.2f, %.2f)", x, y))
                }
            }
            .setNegativeButton("Cancel", null)

        if (isRelocate) {
            dialog.setNeutralButton("Navigate Here") { _, _ ->
                val x = etX.text.toString().toDoubleOrNull()
                val y = etY.text.toString().toDoubleOrNull()
                val thetaDeg = etThetaDeg.text.toString().toDoubleOrNull() ?: 0.0
                if (x == null || y == null) {
                    Toast.makeText(this, "Enter valid X and Y numbers.", Toast.LENGTH_SHORT).show()
                    return@setNeutralButton
                }
                dispatchReemanNavGoal(x, y, Math.toRadians(thetaDeg), String.format(Locale.US, "(%.2f, %.2f)", x, y))
            }
        }
        dialog.show()
    }

    private fun dispatchReemanNavGoal(x: Double, y: Double, thetaRad: Double, label: String) {
        activeDirection = null
        holdJob?.cancel()
        holdJob = null
        tvControlStatus.text = "Navigating to $label..."
        lifecycleScope.launch {
            val res = robotController.navigateToReemanPosition(x, y, thetaRad)
            tvControlStatus.text = if (res.isSuccess) {
                "Navigating to $label"
            } else {
                "Navigation failed: ${res.exceptionOrNull()?.message ?: "unreachable"}"
            }
        }
    }

    private fun dispatchReemanReloc(x: Double, y: Double, thetaRad: Double) {
        tvControlStatus.text = "Setting robot pose..."
        lifecycleScope.launch {
            val res = robotController.relocateReemanPose(x, y, thetaRad)
            tvControlStatus.text = if (res.isSuccess) {
                String.format(Locale.US, "Relocated to (%.2f, %.2f)", x, y)
            } else {
                "Relocate failed: ${res.exceptionOrNull()?.message ?: "unreachable"}"
            }
            pollAndRenderMiniMap()
        }
    }

    private fun showReemanDockDialog() {
        val options = arrayOf(
            "Navigate to charging_pile & Dock (type 1)",
            "Direct Dock — already near charger (type 0)",
            "Move charging_pile to Current Robot Pose",
            "Cancel Navigation / Docking"
        )
        AlertDialog.Builder(this)
            .setTitle("Charging Dock Control")
            .setItems(options) { _, which ->
                when (which) {
                    0 -> triggerReturnToCharge(isAuto = false, dockType = 1)
                    1 -> triggerReturnToCharge(isAuto = false, dockType = 0)
                    2 -> moveChargingPileToCurrentPose()
                    3 -> triggerCancelReemanNav()
                }
            }
            .setNegativeButton("Close", null)
            .show()
    }

    private fun moveChargingPileToCurrentPose() {
        tvControlStatus.text = "Reading robot pose for charging_pile..."
        lifecycleScope.launch {
            val poseJson = robotController.fetchReemanPose().getOrNull()
            if (poseJson == null || !poseJson.has("x") || !poseJson.has("y")) {
                tvControlStatus.text = "Failed to read current robot pose"
                return@launch
            }
            val x = poseJson.optDouble("x", 0.0)
            val y = poseJson.optDouble("y", 0.0)
            val thetaDeg = Math.toDegrees(poseJson.optDouble("theta", 0.0))
            val res = robotController.saveReemanPosition("charging_pile", x, y, thetaDeg)
            tvControlStatus.text = if (res.isSuccess) {
                String.format(Locale.US, "⚡ charging_pile moved to (%.2f, %.2f)", x, y)
            } else {
                "Move charging_pile failed: ${res.exceptionOrNull()?.message ?: "unreachable"}"
            }
            pollAndRenderMiniMap()
        }
    }

    private fun triggerCancelReemanNav() {
        activeDirection = null
        holdJob?.cancel()
        holdJob = null
        tvControlStatus.text = "Cancelling navigation..."
        lifecycleScope.launch {
            val res = robotController.cancelReemanNavigation()
            tvControlStatus.text = if (res.isSuccess) {
                "Navigation cancelled"
            } else {
                "Cancel failed: ${res.exceptionOrNull()?.message ?: "unreachable"}"
            }
        }
    }

    override fun onResume() {
        super.onResume()
        if (currentCameraUrl().isNotBlank()) {
            loadCameraStream()
        }
        startMiniMapPolling()
    }

    override fun onPause() {
        super.onPause()
        cameraReconnectJob?.cancel()
        cameraReconnectJob = null
        stopMiniMapPolling()
        // Safety failsafe: stop robot if admin leaves screen while holding a button
        stopHoldMovement()
    }

    override fun onStop() {
        super.onStop()
        stopHoldMovement()
    }

    override fun onDestroy() {
        guidancePollJob?.cancel()
        textToSpeech?.stop()
        textToSpeech?.shutdown()
        stopHoldMovement()
        webView.stopLoading()
        webView.destroy()
        super.onDestroy()
    }
}
