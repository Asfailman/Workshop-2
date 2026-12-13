package com.example.aiguidance_bot.ui

import android.annotation.SuppressLint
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
import com.example.aiguidance_bot.telemetry.DamanCommand
import com.example.aiguidance_bot.telemetry.DamanRobotController
import java.util.Locale
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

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
    private lateinit var btnRecordRoute: Button
    private lateinit var btnSavedRoutes: Button
    private lateinit var tvRecordingStatus: TextView
    private lateinit var layoutUserGuidance: LinearLayout
    private lateinit var tvGuidanceStatus: TextView
    private lateinit var btnSelectAndGuide: Button
    private lateinit var btnStopGuidance: Button

    private var robotController = DamanRobotController()
    private var holdJob: Job? = null
    private var guidancePollJob: Job? = null
    private var activeDirection: String? = null
    private var isRecordingRoute: Boolean = false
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
        btnRecordRoute = findViewById(R.id.btnRecordRoute)
        btnSavedRoutes = findViewById(R.id.btnSavedRoutes)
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
        findViewById<ImageButton>(R.id.btnCameraRefresh).setOnClickListener { loadCameraStream() }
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
                        subtitle = "Check that the robot stream URL is reachable on your network, then tap Refresh."
                    )
                    tvCameraStatus.text = "Disconnected"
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
            setupAdminHoldControls()
        } else {
            tvCameraTitle.text = "Robot Guidance & Camera"
            tvCameraStatus.text = "Guidance Mode"
            layoutAdminControls.visibility = View.GONE
            layoutUserGuidance.visibility = View.VISIBLE
            setupUserGuidanceControls()
        }
    }

    private fun setupAdminHoldControls() {
        bindHoldButton(findViewById(R.id.btnMoveFront), "forward", STEP_LINEAR_CM, "Front")
        bindHoldButton(findViewById(R.id.btnMoveBack), "backward", STEP_LINEAR_CM, "Back")
        bindHoldButton(findViewById(R.id.btnMoveLeft), "left", STEP_TURN_DEG, "Left")
        bindHoldButton(findViewById(R.id.btnMoveRight), "right", STEP_TURN_DEG, "Right")

        btnRecordRoute.setOnClickListener {
            if (isRecordingRoute) {
                showStopRecordingDialog()
            } else {
                showStartRecordingDialog()
            }
        }
        btnSavedRoutes.setOnClickListener { showSavedRoutesDialog() }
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

    private fun refreshRobotController(cameraUrl: String) {
        val defaultBridge = BuildConfig.ROBOT_BRIDGE_URL.trim()
        val resolvedBridge = if (defaultBridge.contains("10.0.2.2") && cameraUrl.isNotBlank()) {
            try {
                val uri = java.net.URI(cameraUrl)
                val host = uri.host
                if (!host.isNullOrBlank() && host != "10.0.2.2") {
                    val scheme = if (uri.scheme.isNullOrBlank()) "http" else uri.scheme
                    val port = if (uri.port > 0) uri.port else 8088
                    "$scheme://$host:$port"
                } else {
                    defaultBridge
                }
            } catch (_: Exception) {
                defaultBridge
            }
        } else {
            defaultBridge
        }
        robotController = DamanRobotController(baseUrl = resolvedBridge)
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
        val headers = mapOf("ngrok-skip-browser-warning" to "true")
        webView.loadUrl(url, headers)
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
                        btnRecordRoute.text = "■ Save Path"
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
        btnRecordRoute.text = "● Record Path"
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
        val input = EditText(this).apply {
            hint = "http://<ROBOT_IP>:8080/video_feed"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setText(currentCameraUrl())
            setPadding(48, 32, 48, 32)
        }

        AlertDialog.Builder(this)
            .setTitle("Robot Camera Stream URL")
            .setMessage("Enter the robot's live camera URL (saved on this device). Leave blank to use gradle.properties.")
            .setView(input)
            .setPositiveButton("Connect") { _, _ ->
                PreferencesHelper.setRobotCameraUrl(this, input.text?.toString().orEmpty())
                loadCameraStream()
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    override fun onPause() {
        super.onPause()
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
