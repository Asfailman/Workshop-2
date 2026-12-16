package com.example.aiguidance_bot.ui

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Bundle
import android.text.InputType
import android.util.Base64
import android.view.MotionEvent
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.ImageButton
import android.widget.RadioGroup
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.example.aiguidance_bot.BuildConfig
import com.example.aiguidance_bot.R
import com.example.aiguidance_bot.data.PreferencesHelper
import com.example.aiguidance_bot.telemetry.AdminRobotApiClient
import com.example.aiguidance_bot.telemetry.DamanCommand
import com.example.aiguidance_bot.telemetry.DamanRobotController
import com.example.aiguidance_bot.telemetry.ReemanMapProjection
import com.example.aiguidance_bot.telemetry.ReemanSavedPosition
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.Locale

/**
 * Full-screen interactive Reeman SLAM map screen for Admin users:
 * live occupancy grid, pose/LiDAR/walls/saved-pins overlays, tap-to-navigate/save/relocate,
 * Navi/Build mode switching, map saving, saved-position list, E-STOP, and hold-to-drive D-pad.
 */
class SlamMapActivity : AppCompatActivity() {

    private enum class TapActionMode {
        DROP_AND_GO,
        SAVE_POINT,
        RELOCATE,
        ADD_LOOP_POINT
    }

    companion object {
        private const val MAP_POLL_INTERVAL_MS = 2_500L
        private const val TELEMETRY_POLL_INTERVAL_MS = 1_000L
        private const val HOLD_PULSE_INTERVAL_MS = 280L
        private const val LOOP_ARRIVAL_RADIUS_M = 0.40
        private const val LOOP_LEG_TIMEOUT_MS = 120_000L
        private const val STEP_LINEAR_CM = 20
        private const val STEP_TURN_DEG = 15
        private const val MODE_BUILD_MAP = 1
        private const val MODE_NAVIGATION = 2
    }

    private lateinit var btnBack: ImageButton
    private lateinit var tvModeTitle: TextView
    private lateinit var tvBattery: TextView
    private lateinit var btnModeToggle: Button
    private lateinit var btnSaveMap: Button
    private lateinit var btnList: Button
    private lateinit var btnEStop: Button
    private lateinit var slamMapView: SlamMapView
    private lateinit var tvStatus: TextView

    private lateinit var btnZoomIn: Button
    private lateinit var btnZoomOut: Button
    private lateinit var btnZoomReset: Button

    private lateinit var cbLayerPosition: CheckBox
    private lateinit var cbLayerLidar: CheckBox
    private lateinit var cbLayerWalls: CheckBox
    private lateinit var rgTapMode: RadioGroup
    private lateinit var btnLoopToggle: Button
    private lateinit var btnLoopClear: Button

    private lateinit var robotController: DamanRobotController

    private var tapActionMode: TapActionMode = TapActionMode.DROP_AND_GO
    private var isBuildMode: Boolean = false
    private var isBackendLoopRunning: Boolean = false
    private var currentMapBitmap: Bitmap? = null
    private var latestPositions: List<ReemanSavedPosition> = emptyList()
    private val loopWaypoints = mutableListOf<ReemanSavedPosition>()

    private var mapPollingJob: Job? = null
    private var telemetryPollingJob: Job? = null
    private var holdJob: Job? = null
    private var waypointLoopJob: Job? = null
    private var activeDirection: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_slam_map)

        robotController = DamanRobotController(
            baseUrlProvider = { currentBridgeUrl() },
            backendBaseUrlProvider = { currentBackendUrl() }
        )

        bindViews()
        setupTopBarControls()
        setupMapCallbacks()
        setupFloatingControls()
        setupDpadControls()
        updateModeUi()
    }

    override fun onStart() {
        super.onStart()
        startPolling()
    }

    override fun onPause() {
        super.onPause()
        stopHoldMovement()
    }

    override fun onStop() {
        super.onStop()
        stopHoldMovement()
        stopPolling()
    }

    override fun onDestroy() {
        super.onDestroy()
        slamMapView.updateMapBitmap(null, null)
        currentMapBitmap?.let { bmp ->
            if (!bmp.isRecycled) bmp.recycle()
        }
        currentMapBitmap = null
    }

    private fun currentBridgeUrl(): String =
        PreferencesHelper.getRobotBridgeUrl(this, BuildConfig.ROBOT_BRIDGE_URL)

    private fun currentBackendUrl(): String =
        PreferencesHelper.getBackendUrl(this, BuildConfig.WORKSHOP_BACKEND_URL)

    private fun bindViews() {
        btnBack = findViewById(R.id.btnSlamBack)
        tvModeTitle = findViewById(R.id.tvSlamModeTitle)
        tvBattery = findViewById(R.id.tvSlamBattery)
        btnModeToggle = findViewById(R.id.btnSlamModeToggle)
        btnSaveMap = findViewById(R.id.btnSlamSaveMap)
        btnList = findViewById(R.id.btnSlamList)
        btnEStop = findViewById(R.id.btnSlamEStop)
        slamMapView = findViewById(R.id.slamMapView)
        tvStatus = findViewById(R.id.tvSlamStatus)

        btnZoomIn = findViewById(R.id.btnZoomIn)
        btnZoomOut = findViewById(R.id.btnZoomOut)
        btnZoomReset = findViewById(R.id.btnZoomReset)

        cbLayerPosition = findViewById(R.id.cbLayerPosition)
        cbLayerLidar = findViewById(R.id.cbLayerLidar)
        cbLayerWalls = findViewById(R.id.cbLayerWalls)
        rgTapMode = findViewById(R.id.rgTapMode)
        btnLoopToggle = findViewById(R.id.btnLoopToggle)
        btnLoopClear = findViewById(R.id.btnLoopClear)
    }

    private fun setupTopBarControls() {
        btnBack.setOnClickListener { finish() }

        btnModeToggle.setOnClickListener {
            val targetMode = if (isBuildMode) MODE_NAVIGATION else MODE_BUILD_MAP
            val targetLabel = if (targetMode == MODE_BUILD_MAP) "Build Map" else "Navi Mode"
            tvStatus.text = "Switching to $targetLabel..."
            lifecycleScope.launch {
                val res = robotController.setReemanMode(targetMode)
                if (res.isSuccess) {
                    isBuildMode = (targetMode == MODE_BUILD_MAP)
                    updateModeUi()
                    tvStatus.text = "Switched to $targetLabel"
                } else {
                    val err = res.exceptionOrNull()?.message ?: "unreachable"
                    tvStatus.text = "Mode switch failed: $err"
                    Toast.makeText(this@SlamMapActivity, "Mode switch failed: $err", Toast.LENGTH_SHORT).show()
                }
            }
        }

        btnSaveMap.setOnClickListener {
            if (!isBuildMode) {
                tvStatus.text = "Switch to Build Map mode first, drive around, then tap Save Map"
                Toast.makeText(
                    this@SlamMapActivity,
                    "Tap 'Switch: Build' first, drive to map, then tap Save Map.",
                    Toast.LENGTH_LONG
                ).show()
                return@setOnClickListener
            }
            tvStatus.text = "Saving generated map..."
            lifecycleScope.launch {
                val res = robotController.saveReemanMap()
                if (res.isSuccess) {
                    isBuildMode = false
                    updateModeUi()
                    tvStatus.text = "Map saved! Switched back to Navi Mode"
                    Toast.makeText(this@SlamMapActivity, "SLAM map saved", Toast.LENGTH_SHORT).show()
                    pollMapOnce()
                    pollTelemetryOnce()
                } else {
                    val err = res.exceptionOrNull()?.message ?: "unreachable"
                    tvStatus.text = "Save map failed: $err"
                    Toast.makeText(this@SlamMapActivity, "Save map failed: $err", Toast.LENGTH_SHORT).show()
                }
            }
        }

        btnList.setOnClickListener { showCalibrationListDialog() }

        btnEStop.setOnClickListener { triggerEmergencyStop() }
    }

    private fun updateModeUi() {
        if (isBuildMode) {
            tvModeTitle.text = "Build Map"
            btnModeToggle.text = "Switch: Navi"
        } else {
            tvModeTitle.text = "Navi Mode"
            btnModeToggle.text = "Switch: Build"
        }
    }

    private fun setupMapCallbacks() {
        slamMapView.onMapWorldTapped = { wx, wy ->
            when (tapActionMode) {
                TapActionMode.DROP_AND_GO -> {
                    slamMapView.setPendingTarget(wx.toFloat(), wy.toFloat())
                    tvStatus.text = String.format(Locale.US, "Navigating to (%.2f, %.2f)...", wx, wy)
                    lifecycleScope.launch {
                        val res = robotController.navigateToReemanPosition(wx, wy, 0.0)
                        if (res.isSuccess) {
                            tvStatus.text = String.format(Locale.US, "Goal sent: (%.2f, %.2f)", wx, wy)
                        } else {
                            val err = res.exceptionOrNull()?.message ?: "unreachable"
                            tvStatus.text = "Navigation failed: $err"
                            slamMapView.setPendingTarget(null, null)
                        }
                    }
                }
                TapActionMode.SAVE_POINT -> showSavePointDialog(wx, wy)
                TapActionMode.RELOCATE -> {
                    tvStatus.text = String.format(Locale.US, "Relocating to (%.2f, %.2f)...", wx, wy)
                    lifecycleScope.launch {
                        val res = robotController.relocateReemanPose(wx, wy, 0.0)
                        if (res.isSuccess) {
                            tvStatus.text = String.format(Locale.US, "Relocated to (%.2f, %.2f)", wx, wy)
                        } else {
                            val err = res.exceptionOrNull()?.message ?: "unreachable"
                            tvStatus.text = "Relocate failed: $err"
                        }
                    }
                }
                TapActionMode.ADD_LOOP_POINT -> {
                    val wp = ReemanSavedPosition(
                        name = "W${loopWaypoints.size + 1}",
                        x = wx,
                        y = wy,
                        thetaDeg = 0.0
                    )
                    addWaypointToLoop(wp)
                }
            }
        }

        slamMapView.onSavedPositionTapped = { pos ->
            if (tapActionMode == TapActionMode.ADD_LOOP_POINT) {
                addWaypointToLoop(pos)
            } else {
                showSavedPositionActionDialog(pos)
            }
        }
    }

    private fun setupFloatingControls() {
        btnZoomIn.setOnClickListener { slamMapView.zoomIn() }
        btnZoomOut.setOnClickListener { slamMapView.zoomOut() }
        btnZoomReset.setOnClickListener { slamMapView.resetExtent() }

        val updateLayers = {
            slamMapView.setLayerVisibility(
                showPositions = cbLayerPosition.isChecked,
                showLaser = cbLayerLidar.isChecked,
                showWalls = cbLayerWalls.isChecked
            )
        }
        cbLayerPosition.setOnCheckedChangeListener { _, _ -> updateLayers() }
        cbLayerLidar.setOnCheckedChangeListener { _, _ -> updateLayers() }
        cbLayerWalls.setOnCheckedChangeListener { _, _ -> updateLayers() }
        updateLayers()

        rgTapMode.setOnCheckedChangeListener { _, checkedId ->
            tapActionMode = when (checkedId) {
                R.id.rbSavePoint -> TapActionMode.SAVE_POINT
                R.id.rbRelocate -> TapActionMode.RELOCATE
                R.id.rbAddLoopPoint -> TapActionMode.ADD_LOOP_POINT
                else -> TapActionMode.DROP_AND_GO
            }
        }

        btnLoopToggle.setOnClickListener {
            if (isBackendLoopRunning || waypointLoopJob?.isActive == true) {
                stopWaypointLoop(cancelRobotNav = true)
            } else {
                startWaypointLoop()
            }
        }

        btnLoopClear.setOnClickListener {
            stopWaypointLoop(cancelRobotNav = false)
            loopWaypoints.clear()
            slamMapView.setLoopWaypoints(emptyList(), -1)
            updateLoopButtonUi()
            tvStatus.text = "Loop waypoints cleared"
        }
        updateLoopButtonUi()
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun setupDpadControls() {
        bindHoldButton(findViewById(R.id.btnDpadUp), "forward", STEP_LINEAR_CM, "Forward")
        bindHoldButton(findViewById(R.id.btnDpadDown), "backward", STEP_LINEAR_CM, "Backward")
        bindHoldButton(findViewById(R.id.btnDpadLeft), "left", STEP_TURN_DEG, "Left")
        bindHoldButton(findViewById(R.id.btnDpadRight), "right", STEP_TURN_DEG, "Right")
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun bindHoldButton(button: Button, command: String, amount: Int, label: String) {
        button.setOnTouchListener { v, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    if (activeDirection != null && activeDirection != command) {
                        return@setOnTouchListener true
                    }
                    v.isPressed = true
                    v.alpha = 0.75f
                    v.scaleX = 0.94f
                    v.scaleY = 0.94f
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
        tvStatus.text = "Moving: $label"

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
                    val err = res.exceptionOrNull()?.message ?: "unreachable"
                    tvStatus.text = "Drive $label failed: $err"
                } else {
                    tvStatus.text = "Moving: $label"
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

        if (wasMoving) {
            tvStatus.text = "Stopped"
            lifecycleScope.launch {
                withContext(NonCancellable) {
                    robotController.stop()
                }
            }
        }
    }

    private fun startPolling() {
        lifecycleScope.launch {
            robotController.fetchReemanMode().getOrNull()?.let { mode ->
                isBuildMode = (mode == MODE_BUILD_MAP)
                updateModeUi()
            }
        }
        if (mapPollingJob?.isActive != true) {
            mapPollingJob = lifecycleScope.launch {
                while (isActive) {
                    pollMapOnce()
                    delay(MAP_POLL_INTERVAL_MS)
                }
            }
        }
        if (telemetryPollingJob?.isActive != true) {
            telemetryPollingJob = lifecycleScope.launch {
                while (isActive) {
                    pollTelemetryOnce()
                    delay(TELEMETRY_POLL_INTERVAL_MS)
                }
            }
        }
    }

    private fun stopPolling() {
        mapPollingJob?.cancel()
        mapPollingJob = null
        telemetryPollingJob?.cancel()
        telemetryPollingJob = null
    }

    private suspend fun pollMapOnce() {
        val mapRes = robotController.fetchReemanMap()
        val meta = mapRes.getOrNull()
        if (meta == null) {
            if (currentMapBitmap == null) {
                val err = mapRes.exceptionOrNull()?.message ?: "map unavailable"
                tvStatus.text = "Waiting for map ($err)"
            }
            return
        }

        val decodedBitmap = withContext(Dispatchers.IO) {
            val cleanBase64 = ReemanMapProjection.stripDataUriPrefix(meta.imageBase64)
            if (cleanBase64.isBlank()) return@withContext null
            runCatching {
                val bytes = Base64.decode(cleanBase64, Base64.DEFAULT)
                BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
            }.getOrNull()
        }

        if (decodedBitmap != null) {
            val previousBitmap = currentMapBitmap
            currentMapBitmap = decodedBitmap
            slamMapView.updateMapBitmap(decodedBitmap, meta)
            if (previousBitmap != null && previousBitmap !== decodedBitmap && !previousBitmap.isRecycled) {
                previousBitmap.recycle()
            }
            if (tvStatus.text.startsWith("Loading map") || tvStatus.text.startsWith("Waiting for map")) {
                tvStatus.text = String.format(
                    Locale.US,
                    "Map %dx%d • %.3fm/px",
                    meta.width,
                    meta.height,
                    meta.resolutionMPerPx
                )
            }
        }
    }

    private suspend fun pollTelemetryOnce() {
        coroutineScope {
            val poseDeferred = async(Dispatchers.IO) { robotController.fetchReemanPose() }
            val laserDeferred = async(Dispatchers.IO) { robotController.fetchReemanLaser() }
            val wallsDeferred = async(Dispatchers.IO) { robotController.fetchReemanWalls() }
            val positionsDeferred = async(Dispatchers.IO) { robotController.fetchReemanPositions() }
            val batteryDeferred = async(Dispatchers.IO) { robotController.fetchReemanBatteryStatus() }
            val loopDeferred = async(Dispatchers.IO) { robotController.fetchReemanLoopStatus() }

            val poseJson = poseDeferred.await().getOrNull()
            val laserPts = laserDeferred.await().getOrDefault(emptyList())
            val wallPts = wallsDeferred.await().getOrDefault(emptyList())
            val positionsRes = positionsDeferred.await()
            val positions = positionsRes.getOrElse { latestPositions }
            if (positionsRes.isSuccess) {
                latestPositions = positions
            }

            val poseX = poseJson?.takeIf { it.has("x") }?.optDouble("x", Double.NaN)
                ?.toFloat()?.takeIf { it.isFinite() }
            val poseY = poseJson?.takeIf { it.has("y") }?.optDouble("y", Double.NaN)
                ?.toFloat()?.takeIf { it.isFinite() }
            val thetaRad = poseJson?.optDouble("theta", 0.0)
                ?.toFloat()?.takeIf { it.isFinite() } ?: 0f

            slamMapView.updateTelemetry(
                poseX = poseX,
                poseY = poseY,
                thetaRad = thetaRad,
                laserPts = laserPts,
                wallPts = wallPts,
                savedPositions = positions
            )

            batteryDeferred.await().getOrNull()?.let { batJson ->
                val battery = batJson.optInt("battery", -1)
                val chargeFlag = batJson.optInt("chargeFlag", 0)
                if (battery in 0..100) {
                    val suffix = if (chargeFlag == 1) " ⚡" else ""
                    tvBattery.text = "Battery: $battery%$suffix"
                }
            }

            loopDeferred.await().getOrNull()?.let { loopJson ->
                val running = loopJson.optBoolean("running", false)
                val charging = loopJson.optBoolean("charging", false)
                val statusTxt = loopJson.optString("status_text", "")
                isBackendLoopRunning = running
                if (running) {
                    val ptsArr = loopJson.optJSONArray("points")
                    if (ptsArr != null && ptsArr.length() > 0 && loopWaypoints.isEmpty()) {
                        for (i in 0 until ptsArr.length()) {
                            val obj = ptsArr.optJSONObject(i) ?: continue
                            loopWaypoints.add(
                                ReemanSavedPosition(
                                    name = obj.optString("name", "W${i + 1}"),
                                    x = obj.optDouble("x", 0.0),
                                    y = obj.optDouble("y", 0.0),
                                    thetaDeg = obj.optDouble("theta_deg", 0.0)
                                )
                            )
                        }
                    }
                    val activeIdx = loopJson.optInt("active_index", -1)
                    slamMapView.setLoopWaypoints(loopWaypoints, activeIdx)
                    if (statusTxt.isNotBlank()) tvStatus.text = statusTxt
                } else if (charging) {
                    tvStatus.text = if (statusTxt.isNotBlank()) statusTxt else "⚡ Charging at dock..."
                } else if (waypointLoopJob?.isActive != true) {
                    slamMapView.setLoopWaypoints(loopWaypoints, -1)
                }
                updateLoopButtonUi()
            }
        }
    }

    private fun showSavePointDialog(wx: Double, wy: Double) {
        val input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT
            hint = "e.g. Point_D or charging_pile"
            setText("Point_${latestPositions.size + 1}")
            selectAll()
        }
        AlertDialog.Builder(this)
            .setTitle("Save Point")
            .setMessage(String.format(Locale.US, "Save world coordinates (%.2f, %.2f) as:", wx, wy))
            .setView(input)
            .setPositiveButton("Save") { _, _ ->
                val name = input.text?.toString()?.trim().orEmpty()
                if (name.isEmpty()) {
                    Toast.makeText(this, "Point name cannot be empty", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                savePointAndRefresh(name, wx, wy, 0.0)
            }
            .setNeutralButton("Set as charging_pile") { _, _ ->
                savePointAndRefresh("charging_pile", wx, wy, 0.0)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun savePointAndRefresh(name: String, wx: Double, wy: Double, thetaDeg: Double) {
        tvStatus.text = "Saving point '$name'..."
        lifecycleScope.launch {
            val res = robotController.saveReemanPosition(name, wx, wy, thetaDeg)
            if (res.isSuccess) {
                tvStatus.text = "Saved '$name'"
                val refreshed = robotController.fetchReemanPositions()
                refreshed.getOrNull()?.let { updated ->
                    latestPositions = updated
                    pollTelemetryOnce()
                }
            } else {
                val err = res.exceptionOrNull()?.message ?: "unreachable"
                tvStatus.text = "Save point failed: $err"
            }
        }
    }

    private fun showSavedPositionActionDialog(pos: ReemanSavedPosition) {
        val isCharger = pos.name.equals("charging_pile", ignoreCase = true)
        val actions = mutableListOf("Navigate Here", "Add to Loop", "Relocate Here")
        if (isCharger) {
            actions.add("Dock Here")
            actions.add("Move Dock to Current Robot Pose")
        }

        AlertDialog.Builder(this)
            .setTitle(pos.name)
            .setItems(actions.toTypedArray()) { _, which ->
                when (actions[which]) {
                    "Navigate Here" -> navigateToSavedPosition(pos)
                    "Add to Loop" -> addWaypointToLoop(pos)
                    "Relocate Here" -> relocateToSavedPosition(pos)
                    "Dock Here" -> dockAtCharger(pos)
                    "Move Dock to Current Robot Pose" -> moveDockToCurrentRobotPose()
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun moveDockToCurrentRobotPose() {
        tvStatus.text = "Reading robot pose for charging_pile..."
        lifecycleScope.launch {
            val poseJson = robotController.fetchReemanPose().getOrNull()
            if (poseJson == null || !poseJson.has("x") || !poseJson.has("y")) {
                tvStatus.text = "Failed to read current robot pose"
                return@launch
            }
            val x = poseJson.optDouble("x", 0.0)
            val y = poseJson.optDouble("y", 0.0)
            val thetaDeg = Math.toDegrees(poseJson.optDouble("theta", 0.0))
            savePointAndRefresh("charging_pile", x, y, thetaDeg)
        }
    }

    private fun showCalibrationListDialog() {
        tvStatus.text = "Loading saved positions..."
        lifecycleScope.launch {
            val res = robotController.fetchReemanPositions()
            val positions = res.getOrElse { latestPositions }
            if (res.isSuccess) {
                latestPositions = positions
            }
            if (positions.isEmpty()) {
                Toast.makeText(this@SlamMapActivity, "No saved positions found", Toast.LENGTH_SHORT).show()
                tvStatus.text = "No saved positions"
                return@launch
            }

            val labels = positions.map { pos ->
                String.format(Locale.US, "%s (%.2f, %.2f)", pos.name, pos.x, pos.y)
            }.toTypedArray()

            AlertDialog.Builder(this@SlamMapActivity)
                .setTitle("Calibration List (${positions.size})")
                .setItems(labels) { _, which ->
                    showSavedPositionActionDialog(positions[which])
                }
                .setNegativeButton("Close", null)
                .show()
        }
    }

    private fun navigateToSavedPosition(pos: ReemanSavedPosition) {
        slamMapView.setPendingTarget(pos.x.toFloat(), pos.y.toFloat())
        tvStatus.text = "Navigating to ${pos.name}..."
        lifecycleScope.launch {
            val res = robotController.navigateToReemanPosition(
                x = pos.x,
                y = pos.y,
                thetaRad = Math.toRadians(pos.thetaDeg)
            )
            if (res.isSuccess) {
                tvStatus.text = "Navigating to ${pos.name}"
            } else {
                val err = res.exceptionOrNull()?.message ?: "unreachable"
                tvStatus.text = "Navigate failed: $err"
                slamMapView.setPendingTarget(null, null)
            }
        }
    }

    private fun relocateToSavedPosition(pos: ReemanSavedPosition) {
        tvStatus.text = "Relocating to ${pos.name}..."
        lifecycleScope.launch {
            val res = robotController.relocateReemanPose(
                x = pos.x,
                y = pos.y,
                thetaRad = Math.toRadians(pos.thetaDeg)
            )
            if (res.isSuccess) {
                tvStatus.text = "Relocated to ${pos.name}"
            } else {
                val err = res.exceptionOrNull()?.message ?: "unreachable"
                tvStatus.text = "Relocate failed: $err"
            }
        }
    }

    private fun dockAtCharger(pos: ReemanSavedPosition) {
        slamMapView.setPendingTarget(pos.x.toFloat(), pos.y.toFloat())
        tvStatus.text = "Docking at ${pos.name}..."
        lifecycleScope.launch {
            val res = robotController.returnToCharge(point = pos.name, dockType = 1)
            if (res.isSuccess) {
                tvStatus.text = "Returning to charger (${pos.name})"
            } else {
                val err = res.exceptionOrNull()?.message ?: "unreachable"
                tvStatus.text = "Dock failed: $err"
            }
        }
    }

    private fun addWaypointToLoop(wp: ReemanSavedPosition) {
        loopWaypoints.add(wp)
        slamMapView.setLoopWaypoints(loopWaypoints, -1)
        updateLoopButtonUi()
        tvStatus.text = String.format(
            Locale.US,
            "Added #%d (%s) to loop (%d pts)",
            loopWaypoints.size,
            wp.name,
            loopWaypoints.size
        )
    }

    private fun updateLoopButtonUi() {
        val running = isBackendLoopRunning || waypointLoopJob?.isActive == true
        btnLoopToggle.text = if (running) {
            "■ Stop Loop"
        } else {
            "▶ Loop (${loopWaypoints.size})"
        }
        btnLoopToggle.backgroundTintList = android.content.res.ColorStateList.valueOf(
            android.graphics.Color.parseColor(if (running) "#DC2626" else "#0F766E")
        )
    }

    private fun startWaypointLoop() {
        if (loopWaypoints.size < 2) {
            Toast.makeText(this, "Add at least 2 points (+ Loop Pt) to start repeating.", Toast.LENGTH_SHORT).show()
            return
        }
        if (isBuildMode) {
            Toast.makeText(this, "Switch to Navi Mode before starting the loop.", Toast.LENGTH_SHORT).show()
            return
        }

        waypointLoopJob?.cancel()
        val snapshot = loopWaypoints.toList()
        tvStatus.text = "Starting repeating loop (${snapshot.size} pts)..."
        lifecycleScope.launch {
            val backendRes = robotController.startReemanLoop(snapshot)
            if (backendRes.isSuccess) {
                isBackendLoopRunning = true
                updateLoopButtonUi()
                slamMapView.setLoopWaypoints(snapshot, activeIndex = 0)
                tvStatus.text = "Loop running in background (${snapshot.size} pts) — safe to close map"
                return@launch
            }

            // Fallback to in-activity loop if backend is unreachable
            waypointLoopJob = lifecycleScope.launch {
            var idx = 0
            var lap = 1
            while (isActive) {
                val wp = snapshot[idx]
                slamMapView.setLoopWaypoints(snapshot, activeIndex = idx)
                slamMapView.setPendingTarget(wp.x.toFloat(), wp.y.toFloat())
                tvStatus.text = "Lap $lap • Point ${idx + 1}/${snapshot.size}: ${wp.name}..."

                val navRes = robotController.navigateToReemanPosition(
                    x = wp.x,
                    y = wp.y,
                    thetaRad = Math.toRadians(wp.thetaDeg)
                )
                if (navRes.isFailure) {
                    tvStatus.text = "Loop nav failed at ${wp.name}: ${navRes.exceptionOrNull()?.message ?: "unreachable"}"
                    break
                }

                val legStart = System.currentTimeMillis()
                var sawActive = false
                while (isActive) {
                    delay(1_000L)
                    val pose = robotController.fetchReemanPose().getOrNull()
                    if (pose != null && pose.has("x") && pose.has("y")) {
                        val dx = pose.optDouble("x", 0.0) - wp.x
                        val dy = pose.optDouble("y", 0.0) - wp.y
                        if (kotlin.math.hypot(dx, dy) <= LOOP_ARRIVAL_RADIUS_M) {
                            break
                        }
                    }
                    val mbStatus = robotController.fetchReemanMovebaseStatus().getOrNull()
                    if (mbStatus != null) {
                        if (mbStatus == 0 || mbStatus == 1) {
                            sawActive = true
                        } else if (mbStatus == 4) {
                            tvStatus.text = "Leg ${idx + 1} (${wp.name}) failed (status 4), advancing..."
                            break
                        } else if (sawActive) {
                            break
                        }
                    }
                    if (System.currentTimeMillis() - legStart >= LOOP_LEG_TIMEOUT_MS) {
                        tvStatus.text = "Leg ${idx + 1} timeout, advancing..."
                        break
                    }
                }
                if (!isActive) break
                delay(800L)
                idx = (idx + 1) % snapshot.size
                if (idx == 0) lap += 1
            }
            slamMapView.setLoopWaypoints(loopWaypoints, -1)
            slamMapView.setPendingTarget(null, null)
            updateLoopButtonUi()
            }
        }
        updateLoopButtonUi()
    }

    private fun stopWaypointLoop(cancelRobotNav: Boolean) {
        waypointLoopJob?.cancel()
        waypointLoopJob = null
        isBackendLoopRunning = false
        slamMapView.setLoopWaypoints(loopWaypoints, -1)
        slamMapView.setPendingTarget(null, null)
        updateLoopButtonUi()
        if (cancelRobotNav) {
            tvStatus.text = "Loop stopped"
            lifecycleScope.launch {
                withContext(NonCancellable) {
                    robotController.stopReemanLoop()
                    robotController.cancelReemanNavigation()
                    robotController.stop()
                }
            }
        }
    }

    private fun triggerEmergencyStop() {
        stopWaypointLoop(cancelRobotNav = false)
        activeDirection = null
        holdJob?.cancel()
        holdJob = null
        slamMapView.setPendingTarget(null, null)
        tvStatus.text = "E-STOP triggered!"

        lifecycleScope.launch {
            val (stopRes, backendRes) = withContext(NonCancellable) {
                coroutineScope {
                    val stopDeferred = async(Dispatchers.IO) { robotController.stop() }
                    val cancelDeferred = async(Dispatchers.IO) { robotController.cancelReemanNavigation() }
                    val api = AdminRobotApiClient(baseUrlProvider = { currentBackendUrl() })
                    val backendDeferred = async(Dispatchers.IO) { api.emergencyStop() }

                    val sRes = stopDeferred.await()
                    cancelDeferred.await()
                    val bRes = backendDeferred.await()
                    sRes to bRes
                }
            }
            tvStatus.text = when {
                stopRes.isSuccess && backendRes.isSuccess -> "E-STOP sent (Bridge + Backend halted)"
                stopRes.isSuccess -> "E-STOP sent (Bridge stopped)"
                backendRes.isSuccess -> "E-STOP sent (Backend halted)"
                else -> "E-STOP failed — check Bridge & Backend URLs"
            }
        }
    }
}
