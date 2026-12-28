package com.example.aiguidance_bot.ui

import android.annotation.SuppressLint
import android.os.Bundle
import android.view.View
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.example.aiguidance_bot.BuildConfig
import com.example.aiguidance_bot.R
import com.example.aiguidance_bot.telemetry.ConversationIdleManager
import com.example.aiguidance_bot.telemetry.DamanCommand
import com.example.aiguidance_bot.telemetry.DamanRobotController
import com.example.aiguidance_bot.telemetry.DamanWaypointPlanner
import com.example.aiguidance_bot.telemetry.PatrolMapPoint
import com.example.aiguidance_bot.telemetry.RobotNavigationBridge
import com.example.aiguidance_bot.utils.MapShareQrHelper
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import org.json.JSONObject
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.roundToInt
import kotlin.math.sin

/**
 * Hosts the hardware-accelerated WebView, injects ftmk_map.geojson from assets,
 * and registers the AndroidBridge JavaScript interface for Robot Telemetry,
 * Map-Point Closed-Loop Patrols (A -> B -> C -> D -> A), and Live Teleop Recording.
 */
class InteractiveMapActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private lateinit var tvDistance: TextView
    private lateinit var tvTime: TextView
    private lateinit var tvWaypoints: TextView
    private lateinit var tvSimStatus: TextView
    private lateinit var tvPatrolPoints: TextView
    private lateinit var btnSimulateDispatch: Button
    private lateinit var btnRobotStop: Button
    private lateinit var btnAddPatrolPoint: Button
    private lateinit var btnClearPatrol: Button
    private lateinit var btnStartPatrolLoop: Button
    private lateinit var btnToggleTeleop: Button
    private lateinit var layoutTeleopControls: LinearLayout
    private lateinit var btnTeleopRecord: Button

    private val robotController = DamanRobotController()
    private var latestPlannedCommands: List<DamanCommand> = emptyList()
    private var latestSelectedPoint: PatrolMapPoint? = null
    private val patrolPoints = mutableListOf<PatrolMapPoint>()
    private var dispatchJob: Job? = null

    // Live teleop recording state (works with backend patrol API or local bridge fallback)
    private var isRecordingTeleop = false
    private val recordedTeleopCommands = mutableListOf<DamanCommand>()
    private var recX = 0.0
    private var recY = 0.0
    private var recHeading = 0.0

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_interactive_map)

        tvDistance = findViewById(R.id.tvDistance)
        tvTime = findViewById(R.id.tvTime)
        tvWaypoints = findViewById(R.id.tvWaypoints)
        tvSimStatus = findViewById(R.id.tvSimStatus)
        tvPatrolPoints = findViewById(R.id.tvPatrolPoints)
        btnSimulateDispatch = findViewById(R.id.btnSimulateDispatch)
        btnRobotStop = findViewById(R.id.btnRobotStop)
        btnAddPatrolPoint = findViewById(R.id.btnAddPatrolPoint)
        btnClearPatrol = findViewById(R.id.btnClearPatrol)
        btnStartPatrolLoop = findViewById(R.id.btnStartPatrolLoop)
        btnToggleTeleop = findViewById(R.id.btnToggleTeleop)
        layoutTeleopControls = findViewById(R.id.layoutTeleopControls)
        btnTeleopRecord = findViewById(R.id.btnTeleopRecord)
        webView = findViewById(R.id.webViewInteractiveMap)

        val modeLabel = if (BuildConfig.ROBOT_SIMULATION_MODE) "Sim" else "HW"
        tvSimStatus.text = "$modeLabel Mode: Ready (select a route)"

        findViewById<ImageButton>(R.id.btnBack).setOnClickListener { finish() }
        findViewById<Button>(R.id.btnMapQr).setOnClickListener {
            MapShareQrHelper.showQrDialog(
                context = this,
                startName = intent.getStringExtra("START_NAME"),
                destinationName = intent.getStringExtra("DESTINATION_NAME")
            )
        }
        btnSimulateDispatch.setOnClickListener { dispatchPlannedRoute(modeLabel) }

        val cardIdleTimer = findViewById<View>(R.id.cardIdleTimer)
        val tvIdleTimer = findViewById<TextView>(R.id.tvIdleTimer)
        findViewById<Button>(R.id.btnReturnNow).setOnClickListener {
            ConversationIdleManager.triggerReturnNow(fromThankYou = true)
            finish()
        }
        ConversationIdleManager.resetIfActive()
        lifecycleScope.launch {
            var sawActive = ConversationIdleManager.state.value.active
            ConversationIdleManager.state.collect { st ->
                cardIdleTimer.visibility = if (st.active) View.VISIBLE else View.GONE
                tvIdleTimer.text = "⏱️ Idle: ${st.remainingSeconds}s"
                if (st.active) {
                    sawActive = true
                } else if (sawActive) {
                    finish()
                }
            }
        }
        btnRobotStop.setOnClickListener { stopRobot(modeLabel) }
        btnAddPatrolPoint.setOnClickListener { addSelectedMapPoint(modeLabel) }
        btnClearPatrol.setOnClickListener { clearPatrolPoints() }
        btnStartPatrolLoop.setOnClickListener { startPointsPatrolLoop(modeLabel) }
        btnToggleTeleop.setOnClickListener {
            layoutTeleopControls.visibility =
                if (layoutTeleopControls.visibility == View.VISIBLE) View.GONE else View.VISIBLE
        }

        setupTeleopButtons(modeLabel)
        setupWebView()
    }

    private fun setupTeleopButtons(modeLabel: String) {
        findViewById<Button>(R.id.btnTeleopLeft).setOnClickListener {
            sendTeleopCommand(modeLabel, "left", 45)
        }
        findViewById<Button>(R.id.btnTeleopFwd).setOnClickListener {
            sendTeleopCommand(modeLabel, "forward", 50)
        }
        findViewById<Button>(R.id.btnTeleopBack).setOnClickListener {
            sendTeleopCommand(modeLabel, "backward", 30)
        }
        findViewById<Button>(R.id.btnTeleopRight).setOnClickListener {
            sendTeleopCommand(modeLabel, "right", 45)
        }
        btnTeleopRecord.setOnClickListener {
            toggleTeleopRecording(modeLabel)
        }
    }

    private fun sendTeleopCommand(modeLabel: String, command: String, amount: Int) {
        lifecycleScope.launch {
            val cmd = DamanCommand(command, amount, DamanRobotController.DEFAULT_SPEED)
            val backendRes = robotController.sendBackendTeleop(command, amount)
            val ok = if (backendRes.isSuccess) true else robotController.sendCommand(cmd).isSuccess
            if (ok && isRecordingTeleop) {
                recordedTeleopCommands.add(cmd)
                trackLocalTeleopPose(command, amount)
                tvPatrolPoints.text = "Recording (${recordedTeleopCommands.size} cmds): $command $amount"
            }
            tvSimStatus.text = if (ok) {
                "$modeLabel Teleop: $command $amount"
            } else {
                "$modeLabel Teleop failed (bridge unreachable)"
            }
        }
    }

    private fun trackLocalTeleopPose(command: String, amount: Int) {
        when (command) {
            "forward" -> {
                val dist = amount / 100.0
                val rad = Math.toRadians(recHeading)
                recX += dist * cos(rad)
                recY += dist * sin(rad)
            }
            "backward" -> {
                val dist = amount / 100.0
                val rad = Math.toRadians(recHeading)
                recX -= dist * cos(rad)
                recY -= dist * sin(rad)
            }
            "right" -> recHeading = (recHeading + amount) % 360.0
            "left" -> recHeading = (recHeading - amount + 360.0) % 360.0
        }
    }

    private fun toggleTeleopRecording(modeLabel: String) {
        lifecycleScope.launch {
            if (!isRecordingTeleop) {
                isRecordingTeleop = true
                recordedTeleopCommands.clear()
                recX = 0.0
                recY = 0.0
                recHeading = 0.0
                robotController.startBackendRecording("teleop_patrol")
                btnTeleopRecord.text = "■ Save&Loop"
                tvPatrolPoints.text = "Recording teleop... drive A→B→C→D, tap Save&Loop"
                tvSimStatus.text = "$modeLabel: Teleop recording started"
            } else {
                isRecordingTeleop = false
                btnTeleopRecord.text = "● Rec"
                val stopRec = robotController.stopBackendRecording(autoCloseLoop = true)
                if (stopRec.isSuccess) {
                    val startRes = robotController.startBackendPatrol("teleop_patrol")
                    if (startRes.isSuccess) {
                        tvSimStatus.text = "$modeLabel: Non-stop teleop patrol running!"
                        return@launch
                    }
                }
                // Local fallback if backend server is offline: close loop back to A & run locally
                if (recordedTeleopCommands.isEmpty()) {
                    tvSimStatus.text = "$modeLabel: No teleop moves recorded"
                    return@launch
                }
                val closedLoop = buildClosedLocalTeleopCommands()
                startLocalLoopJob(modeLabel, closedLoop)
            }
        }
    }

    private fun buildClosedLocalTeleopCommands(): List<DamanCommand> {
        val cmds = recordedTeleopCommands.toMutableList()
        var heading = recHeading
        val returnDist = hypot(-recX, -recY)
        if (returnDist >= 0.02) {
            val returnHeading = Math.toDegrees(atan2(-recY, -recX))
            cmds.addAll(DamanWaypointPlanner.chunkTurn(returnHeading - heading))
            cmds.addAll(DamanWaypointPlanner.chunkForward(returnDist))
            heading = returnHeading
        }
        val realign = DamanWaypointPlanner.normalizeAngleDeg(0.0 - heading)
        cmds.addAll(DamanWaypointPlanner.chunkTurn(realign))
        return cmds
    }

    private fun addSelectedMapPoint(modeLabel: String) {
        val pt = latestSelectedPoint
        if (pt == null) {
            tvSimStatus.text = "$modeLabel: Tap a room on the map first"
            return
        }
        if (patrolPoints.isNotEmpty() && patrolPoints.first().floor != pt.floor) {
            tvSimStatus.text = "$modeLabel: Keep patrol points on same floor (Aras ${patrolPoints.first().floor})"
            return
        }
        patrolPoints.add(pt)
        refreshPatrolPointsLabel()
    }

    private fun clearPatrolPoints() {
        patrolPoints.clear()
        refreshPatrolPointsLabel()
    }

    private fun refreshPatrolPointsLabel() {
        if (patrolPoints.isEmpty()) {
            tvPatrolPoints.text = "Patrol Loop: tap map points"
            btnStartPatrolLoop.isEnabled = false
        } else {
            val seq = patrolPoints.joinToString(" → ") { it.label } +
                if (patrolPoints.size >= 2) " → ${patrolPoints.first().label} ↻" else ""
            tvPatrolPoints.text = "Loop (${patrolPoints.size}): $seq"
            btnStartPatrolLoop.isEnabled = patrolPoints.size >= 2
        }
    }

    private fun startPointsPatrolLoop(modeLabel: String) {
        if (patrolPoints.size < 2) return
        val pointsCopy = patrolPoints.toList()
        dispatchJob?.cancel()
        btnSimulateDispatch.isEnabled = false
        btnStartPatrolLoop.isEnabled = false
        tvSimStatus.text = "$modeLabel: Starting non-stop loop (${pointsCopy.size} pts)..."

        lifecycleScope.launch {
            val saveRes = robotController.saveBackendPointsPatrol("map_patrol", pointsCopy)
            if (saveRes.isSuccess) {
                val startRes = robotController.startBackendPatrol("map_patrol")
                if (startRes.isSuccess) {
                    tvSimStatus.text = "$modeLabel: Non-stop patrol running (${pointsCopy.size} pts)"
                    btnStartPatrolLoop.isEnabled = true
                    return@launch
                }
            }
            // Fallback to local closed-loop coroutine if backend is not reachable
            val localCommands = runCatching { DamanWaypointPlanner.planClosedLoop(pointsCopy) }
                .getOrElse {
                    tvSimStatus.text = "$modeLabel Error: ${it.message}"
                    btnStartPatrolLoop.isEnabled = true
                    return@launch
                }
            startLocalLoopJob(modeLabel, localCommands)
        }
    }

    private fun startLocalLoopJob(modeLabel: String, commands: List<DamanCommand>) {
        dispatchJob?.cancel()
        dispatchJob = lifecycleScope.launch {
            val res = robotController.runLocalPatrolLoop(commands) { lap, step, total, cmd ->
                runOnUiThread {
                    tvSimStatus.text = "$modeLabel Loop #$lap: $step/$total (${cmd.command} ${cmd.amount})"
                }
            }
            if (res.isFailure) {
                tvSimStatus.text = "$modeLabel Loop stopped: ${res.exceptionOrNull()?.message ?: "error"}"
            }
            btnStartPatrolLoop.isEnabled = patrolPoints.size >= 2
            btnSimulateDispatch.isEnabled = latestPlannedCommands.isNotEmpty()
        }
    }

    private fun dispatchPlannedRoute(modeLabel: String) {
        val commands = latestPlannedCommands
        if (commands.isEmpty()) return

        dispatchJob?.cancel()
        btnSimulateDispatch.isEnabled = false
        tvSimStatus.text = "$modeLabel: Sending ${commands.size} cmds..."

        dispatchJob = lifecycleScope.launch {
            val summary = robotController.dispatchSequence(commands) { executed, total, cmd ->
                runOnUiThread {
                    tvSimStatus.text = "$modeLabel: $executed/$total (${cmd.command} ${cmd.amount})"
                }
            }
            tvSimStatus.text = if (summary.success) {
                "$modeLabel Done: ${summary.message}"
            } else {
                "$modeLabel Error: ${summary.message}"
            }
            btnSimulateDispatch.isEnabled = latestPlannedCommands.isNotEmpty()
        }
    }

    private fun stopRobot(modeLabel: String) {
        dispatchJob?.cancel()
        lifecycleScope.launch {
            robotController.stopBackendPatrol()
            val res = robotController.stop()
            tvSimStatus.text = if (res.isSuccess) {
                "$modeLabel: STOP sent (patrol halted)"
            } else {
                "$modeLabel Stop failed: ${res.exceptionOrNull()?.message ?: "unreachable"}"
            }
            btnSimulateDispatch.isEnabled = latestPlannedCommands.isNotEmpty()
            btnStartPatrolLoop.isEnabled = patrolPoints.size >= 2
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setupWebView() {
        webView.setLayerType(View.LAYER_TYPE_HARDWARE, null)

        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = true
            cacheMode = WebSettings.LOAD_DEFAULT
            builtInZoomControls = false
            displayZoomControls = false
            useWideViewPort = true
            loadWithOverviewMode = true
            textZoom = 100
            minimumFontSize = 1
        }

        val modeLabel = if (BuildConfig.ROBOT_SIMULATION_MODE) "Sim" else "HW"

        val bridge = RobotNavigationBridge(
            onTelemetryDetailed = { snapshot ->
                runOnUiThread {
                    latestPlannedCommands = snapshot.plannedCommands
                    latestSelectedPoint = snapshot.selectedPoint
                    btnSimulateDispatch.isEnabled = snapshot.plannedCommands.isNotEmpty()
                    val selectedName = snapshot.selectedPoint?.label ?: "route"
                    tvSimStatus.text = "$modeLabel Queue: ${snapshot.plannedCommands.size} cmds ($selectedName)"
                }
            }
        ) { distanceMeters, estimatedSeconds, waypointsCount ->
            runOnUiThread {
                val roundedMeters = distanceMeters.roundToInt()
                val estMinutes = if (roundedMeters == 0) 0 else maxOf(1, (estimatedSeconds / 60.0).roundToInt())
                tvDistance.text = "Distance: $roundedMeters m"
                tvTime.text = "ETA: ~$estMinutes min ($estimatedSeconds sec)"
                tvWaypoints.text = "Waypoints: $waypointsCount"
            }
        }

        webView.addJavascriptInterface(bridge, "AndroidBridge")

        webView.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                val targetStart = intent.getStringExtra("START_NAME")
                val targetDestination = intent.getStringExtra("DESTINATION_NAME")
                val script = when {
                    !targetStart.isNullOrEmpty() && !targetDestination.isNullOrEmpty() -> {
                        val escapedStart = JSONObject.quote(targetStart)
                        val escapedDestination = JSONObject.quote(targetDestination)
                        "window.navigateBetweenFacilities($escapedStart, $escapedDestination);"
                    }
                    !targetDestination.isNullOrEmpty() -> {
                        val escapedDestination = JSONObject.quote(targetDestination)
                        "window.navigateToFacilityByName($escapedDestination);"
                    }
                    else -> null
                }
                if (script != null) {
                    webView.evaluateJavascript(script, null)
                    webView.postDelayed({
                        webView.evaluateJavascript(script, null)
                    }, 350)
                }
            }
        }

        webView.loadUrl("file:///android_asset/ftmk_map.html")
    }

    override fun onUserInteraction() {
        super.onUserInteraction()
        ConversationIdleManager.resetIfActive()
    }

    override fun onDestroy() {
        dispatchJob?.cancel()
        webView.stopLoading()
        webView.removeJavascriptInterface("AndroidBridge")
        webView.destroy()
        super.onDestroy()
    }
}
