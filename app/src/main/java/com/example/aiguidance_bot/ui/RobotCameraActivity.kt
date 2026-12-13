package com.example.aiguidance_bot.ui

import android.annotation.SuppressLint
import android.content.res.ColorStateList
import android.graphics.Color
import android.os.Bundle
import android.text.InputType
import android.view.MotionEvent
import android.view.View
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.example.aiguidance_bot.BuildConfig
import com.example.aiguidance_bot.R
import com.example.aiguidance_bot.data.PreferencesHelper
import com.example.aiguidance_bot.telemetry.AdminRobotApiClient
import com.example.aiguidance_bot.telemetry.AdminTelemetrySnapshot
import com.example.aiguidance_bot.telemetry.DamanCommand
import com.example.aiguidance_bot.telemetry.DamanRobotController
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
        private const val TELEMETRY_POLL_INTERVAL_MS = 2000L
        private const val CAMERA_RECONNECT_DELAY_MS = 3000L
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
    private lateinit var tvHudBridge: TextView
    private lateinit var tvHudPatrol: TextView
    private lateinit var tvHudObstacle: TextView
    private lateinit var btnAdminRecordPatrol: Button
    private lateinit var btnAdminPatrolToggle: Button
    private lateinit var btnAdminEStop: Button

    private val robotController by lazy {
        DamanRobotController(
            baseUrlProvider = { PreferencesHelper.getRobotBridgeUrl(this, BuildConfig.ROBOT_BRIDGE_URL) }
        )
    }
    private val adminApiClient by lazy {
        AdminRobotApiClient(
            baseUrlProvider = { PreferencesHelper.getBackendUrl(this, BuildConfig.WORKSHOP_BACKEND_URL) }
        )
    }
    private var holdJob: Job? = null
    private var telemetryJob: Job? = null
    private var cameraReconnectJob: Job? = null
    private var activeDirection: String? = null
    private var isRecordingActive: Boolean = false
    private var isPatrolRunning: Boolean = false

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_robot_camera)

        webView = findViewById(R.id.webViewRobotCamera)
        layoutPlaceholder = findViewById(R.id.layoutCameraPlaceholder)
        tvCameraTitle = findViewById(R.id.tvCameraTitle)
        tvCameraStatus = findViewById(R.id.tvCameraStatus)
        tvPlaceholderTitle = findViewById(R.id.tvPlaceholderTitle)
        tvPlaceholderSubtitle = findViewById(R.id.tvPlaceholderSubtitle)
        layoutAdminControls = findViewById(R.id.layoutAdminControls)
        tvControlStatus = findViewById(R.id.tvControlStatus)
        tvHudBridge = findViewById(R.id.tvHudBridge)
        tvHudPatrol = findViewById(R.id.tvHudPatrol)
        tvHudObstacle = findViewById(R.id.tvHudObstacle)
        btnAdminRecordPatrol = findViewById(R.id.btnAdminRecordPatrol)
        btnAdminPatrolToggle = findViewById(R.id.btnAdminPatrolToggle)
        btnAdminEStop = findViewById(R.id.btnAdminEStop)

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
                        subtitle = "Retrying automatically every 3s... Check that the robot stream URL is reachable on your network."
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
            tvControlStatus.text = "Bridge: ${currentBridgeUrl().ifBlank { "Not set" }} • Hold to move"
            setupAdminHoldControls()
            setupAdminHudActions()
        } else {
            tvCameraTitle.text = "Robot Camera View"
            tvCameraStatus.text = "View-Only Mode"
            layoutAdminControls.visibility = View.GONE
        }
    }

    private fun setupAdminHoldControls() {
        bindHoldButton(findViewById(R.id.btnMoveFront), "forward", STEP_LINEAR_CM, "Front")
        bindHoldButton(findViewById(R.id.btnMoveBack), "backward", STEP_LINEAR_CM, "Back")
        bindHoldButton(findViewById(R.id.btnMoveLeft), "left", STEP_TURN_DEG, "Left")
        bindHoldButton(findViewById(R.id.btnMoveRight), "right", STEP_TURN_DEG, "Right")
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
                if (isRecordingActive) {
                    val res = adminApiClient.sendTeleop(
                        command = command,
                        amount = amount,
                        speed = DamanRobotController.DEFAULT_SPEED
                    )
                    if (res.isFailure) {
                        val err = res.exceptionOrNull()?.message ?: "Backend unreachable"
                        tvControlStatus.text = "Record $label failed: $err"
                    } else {
                        tvControlStatus.text = "● Recording $label via backend"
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
                        tvControlStatus.text = "Move $label failed (${currentBridgeUrl()}): $err • Tap URL to set IP:8088"
                    } else {
                        tvControlStatus.text = "Moving: $label (${currentBridgeUrl()})"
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

    private fun currentCameraUrl(): String {
        return PreferencesHelper.getRobotCameraUrl(this, BuildConfig.ROBOT_CAMERA_URL)
    }

    private fun currentBridgeUrl(): String {
        return PreferencesHelper.getRobotBridgeUrl(this, BuildConfig.ROBOT_BRIDGE_URL)
    }

    private fun currentBackendUrl(): String {
        return PreferencesHelper.getBackendUrl(this, BuildConfig.WORKSHOP_BACKEND_URL)
    }

    private fun setupAdminHudActions() {
        btnAdminEStop.setOnClickListener { triggerEmergencyStop() }
        btnAdminRecordPatrol.setOnClickListener { handleRecordPatrolClick() }
        btnAdminPatrolToggle.setOnClickListener { handlePatrolToggleClick() }
    }

    private fun startTelemetryPolling() {
        if (!BuildConfig.IS_ADMIN) return
        telemetryJob?.cancel()
        telemetryJob = lifecycleScope.launch {
            while (isActive) {
                val snap = adminApiClient.fetchTelemetry()
                applyTelemetrySnapshot(snap)
                delay(TELEMETRY_POLL_INTERVAL_MS)
            }
        }
    }

    private fun stopTelemetryPolling() {
        telemetryJob?.cancel()
        telemetryJob = null
    }

    private fun refreshTelemetryOnce() {
        if (!BuildConfig.IS_ADMIN) return
        lifecycleScope.launch {
            applyTelemetrySnapshot(adminApiClient.fetchTelemetry())
        }
    }

    private fun applyTelemetrySnapshot(snap: AdminTelemetrySnapshot) {
        isRecordingActive = snap.isRecording
        isPatrolRunning = snap.patrolState == "RUNNING"

        if (!snap.backendOnline) {
            tvHudBridge.text = "Backend: Offline"
            tvHudBridge.setTextColor(Color.parseColor("#FBBF24"))
        } else if (snap.bridgeOnline) {
            tvHudBridge.text = "Bridge: Online (${snap.robotMode})"
            tvHudBridge.setTextColor(Color.parseColor("#34D399"))
        } else {
            tvHudBridge.text = "Bridge: Offline"
            tvHudBridge.setTextColor(Color.parseColor("#F87171"))
        }

        if (snap.isRecording) {
            tvHudPatrol.text = "● REC (${snap.recordingCommandCount} steps)"
            tvHudPatrol.setTextColor(Color.parseColor("#F87171"))
            btnAdminRecordPatrol.text = "■ Save Loop"
            btnAdminRecordPatrol.backgroundTintList = ColorStateList.valueOf(Color.parseColor("#B91C1C"))
        } else {
            btnAdminRecordPatrol.text = "● Record"
            btnAdminRecordPatrol.backgroundTintList = ColorStateList.valueOf(Color.parseColor("#334155"))
            if (isPatrolRunning) {
                val label = snap.activePatrolName ?: "Patrol"
                tvHudPatrol.text = "▶ $label • L${snap.lapsCompleted}"
                tvHudPatrol.setTextColor(Color.parseColor("#34D399"))
            } else {
                tvHudPatrol.text = "Patrol: ${snap.patrolState}"
                tvHudPatrol.setTextColor(Color.parseColor("#CBD5E1"))
            }
        }

        if (isPatrolRunning) {
            btnAdminPatrolToggle.text = "■ Stop Patrol"
            btnAdminPatrolToggle.backgroundTintList = ColorStateList.valueOf(Color.parseColor("#B45309"))
        } else {
            btnAdminPatrolToggle.text = "▶ Patrol"
            btnAdminPatrolToggle.backgroundTintList = ColorStateList.valueOf(Color.parseColor("#0F766E"))
        }

        if (snap.obstacleBlocked || snap.obstacleAvoiding) {
            val distText = snap.obstacleDistanceCm?.let { " ${it.toInt()}cm" } ?: ""
            tvHudObstacle.text = "Obstacle$distText"
            tvHudObstacle.setTextColor(Color.parseColor("#FBBF24"))
        } else {
            tvHudObstacle.text = "Clear"
            tvHudObstacle.setTextColor(Color.parseColor("#34D399"))
        }
    }

    private fun triggerEmergencyStop() {
        activeDirection = null
        holdJob?.cancel()
        holdJob = null
        tvControlStatus.text = "E-STOP triggered!"

        lifecycleScope.launch {
            val bridgeRes = robotController.stop()
            val backendRes = adminApiClient.emergencyStop()
            val statusMsg = when {
                bridgeRes.isSuccess && backendRes.isSuccess -> "E-STOP sent (Bridge + Backend halted)"
                backendRes.isSuccess -> "E-STOP sent (Backend patrol halted)"
                bridgeRes.isSuccess -> "E-STOP sent (Bridge stopped)"
                else -> "E-STOP failed — check Bridge & Backend URLs"
            }
            tvControlStatus.text = statusMsg
            refreshTelemetryOnce()
        }
    }

    private fun handleRecordPatrolClick() {
        if (!isRecordingActive) {
            val nameInput = EditText(this).apply {
                hint = "e.g. lobby_loop_1"
                setText("patrol_1")
                setSelection(text.length)
            }
            val container = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(48, 24, 48, 8)
                addView(nameInput)
            }
            AlertDialog.Builder(this)
                .setTitle("Record Patrol Path")
                .setMessage("Enter a name, then drive A -> B -> C -> D using the teleop buttons. Tap 'Save Loop' when done to auto-close back to A.")
                .setView(container)
                .setPositiveButton("Start Recording") { _, _ ->
                    val patrolName = nameInput.text?.toString()?.trim().orEmpty()
                    if (patrolName.isEmpty()) {
                        Toast.makeText(this, "Patrol name is required", Toast.LENGTH_SHORT).show()
                        return@setPositiveButton
                    }
                    lifecycleScope.launch {
                        val res = adminApiClient.startRecording(patrolName)
                        if (res.isSuccess) {
                            isRecordingActive = true
                            tvControlStatus.text = "● Recording '$patrolName' — drive with teleop buttons"
                            refreshTelemetryOnce()
                        } else {
                            Toast.makeText(
                                this@RobotCameraActivity,
                                "Record failed: ${res.exceptionOrNull()?.message}",
                                Toast.LENGTH_LONG
                            ).show()
                        }
                    }
                }
                .setNegativeButton("Cancel", null)
                .show()
        } else {
            lifecycleScope.launch {
                val res = adminApiClient.stopRecording(autoCloseLoop = true)
                if (res.isSuccess) {
                    isRecordingActive = false
                    val summary = res.getOrNull().orEmpty()
                    tvControlStatus.text = "Saved closed loop: $summary"
                    Toast.makeText(this@RobotCameraActivity, "Saved: $summary", Toast.LENGTH_LONG).show()
                    refreshTelemetryOnce()
                } else {
                    Toast.makeText(
                        this@RobotCameraActivity,
                        "Save failed: ${res.exceptionOrNull()?.message}",
                        Toast.LENGTH_LONG
                    ).show()
                }
            }
        }
    }

    private fun handlePatrolToggleClick() {
        if (isPatrolRunning) {
            lifecycleScope.launch {
                val res = adminApiClient.stopPatrol()
                if (res.isSuccess) {
                    tvControlStatus.text = "Patrol stopped"
                    refreshTelemetryOnce()
                } else {
                    Toast.makeText(
                        this@RobotCameraActivity,
                        "Stop patrol failed: ${res.exceptionOrNull()?.message}",
                        Toast.LENGTH_LONG
                    ).show()
                }
            }
            return
        }

        lifecycleScope.launch {
            val listRes = adminApiClient.listPatrols()
            if (listRes.isFailure) {
                Toast.makeText(
                    this@RobotCameraActivity,
                    "Failed to load patrols: ${listRes.exceptionOrNull()?.message}",
                    Toast.LENGTH_LONG
                ).show()
                return@launch
            }
            val patrols = listRes.getOrDefault(emptyList())
            if (patrols.isEmpty()) {
                Toast.makeText(
                    this@RobotCameraActivity,
                    "No saved patrols yet. Tap '● Record' first!",
                    Toast.LENGTH_LONG
                ).show()
                return@launch
            }
            val labels = patrols.map {
                val dist = String.format("%.1fm", it.totalDistanceM)
                "${it.name} (${it.commandCount} steps, $dist)"
            }.toTypedArray()

            AlertDialog.Builder(this@RobotCameraActivity)
                .setTitle("Start Patrol Loop")
                .setItems(labels) { _, which ->
                    val chosen = patrols[which]
                    lifecycleScope.launch {
                        val startRes = adminApiClient.startPatrol(chosen.name)
                        if (startRes.isSuccess) {
                            tvControlStatus.text = "▶ Patrol '${chosen.name}' running"
                            refreshTelemetryOnce()
                        } else {
                            Toast.makeText(
                                this@RobotCameraActivity,
                                "Start failed: ${startRes.exceptionOrNull()?.message}",
                                Toast.LENGTH_LONG
                            ).show()
                        }
                    }
                }
                .setNegativeButton("Cancel", null)
                .show()
        }
    }

    private fun loadCameraStream() {
        val url = currentCameraUrl()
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
            hint = "http://<TABLET_IP>:8090/video_feed"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setText(currentCameraUrl())
        }
        container.addView(cameraLabel)
        container.addView(cameraInput)

        val bridgeInput: EditText?
        val backendInput: EditText?
        if (BuildConfig.IS_ADMIN) {
            val bridgeLabel = TextView(this).apply {
                text = "Robot Bridge Control URL"
                textSize = 13f
                setPadding(0, 24, 0, 0)
            }
            val bInput = EditText(this).apply {
                hint = "http://192.168.1.50:8088"
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
                setText(currentBridgeUrl())
            }
            container.addView(bridgeLabel)
            container.addView(bInput)
            bridgeInput = bInput

            val backendLabel = TextView(this).apply {
                text = "FastAPI Backend URL"
                textSize = 13f
                setPadding(0, 24, 0, 0)
            }
            val apiInput = EditText(this).apply {
                hint = "http://192.168.1.100:8000"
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
            "Enter the robot camera URL (8090), bridge URL (8088), and FastAPI backend URL (8000). Leave blank to use gradle.properties."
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
                    tvControlStatus.text = "Bridge: ${currentBridgeUrl().ifBlank { "Not set" }} • Hold to move"
                }
                if (backendInput != null) {
                    PreferencesHelper.setBackendUrl(this, backendInput.text?.toString().orEmpty())
                    refreshTelemetryOnce()
                }
                loadCameraStream()
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    override fun onResume() {
        super.onResume()
        startTelemetryPolling()
        if (currentCameraUrl().isNotBlank()) {
            loadCameraStream()
        }
    }

    override fun onPause() {
        super.onPause()
        cameraReconnectJob?.cancel()
        cameraReconnectJob = null
        stopTelemetryPolling()
        // Safety failsafe: stop robot if admin leaves screen while holding a button
        stopHoldMovement()
    }

    override fun onStop() {
        super.onStop()
        stopHoldMovement()
    }

    override fun onDestroy() {
        stopHoldMovement()
        webView.stopLoading()
        webView.destroy()
        super.onDestroy()
    }
}
