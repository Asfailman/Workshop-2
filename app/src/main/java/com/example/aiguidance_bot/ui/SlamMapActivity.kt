package com.example.aiguidance_bot.ui

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Bundle
import android.text.InputType
import android.util.Base64
import android.view.MotionEvent
import android.view.View
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.lifecycleScope
import com.example.aiguidance_bot.BuildConfig
import com.example.aiguidance_bot.R
import com.example.aiguidance_bot.data.PreferencesHelper
import com.example.aiguidance_bot.telemetry.AdminRobotApiClient
import com.example.aiguidance_bot.telemetry.DamanCommand
import com.example.aiguidance_bot.telemetry.DamanRobotController
import com.example.aiguidance_bot.telemetry.LoopSavePoint
import com.example.aiguidance_bot.telemetry.ReemanMapProjection
import com.example.aiguidance_bot.telemetry.ReemanSavedMap
import com.example.aiguidance_bot.telemetry.ReemanSavedPosition
import com.example.aiguidance_bot.telemetry.ReemanSpeedMath
import com.example.aiguidance_bot.telemetry.SpeakingInfoPoint
import com.example.aiguidance_bot.telemetry.SpeakingTourSavePoint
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
        MOVE_CHARGING_PORT,
        ADD_LOOP_POINT,
        SPEAKING_PATH_POINT,
        SPEAKING_INFO_POINT
    }

    private enum class BottomTab {
        LOOP,
        SPEAKING
    }

    private enum class MoveTargetKind {
        LOOP,
        SPEAKING_PATH,
        SPEAKING_INFO
    }

    private data class PendingMoveTarget(
        val kind: MoveTargetKind,
        val index: Int
    )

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
    private lateinit var btnMaps: Button
    private lateinit var btnList: Button
    private lateinit var btnSpeed: Button
    private lateinit var btnEStop: Button
    private lateinit var slamMapView: SlamMapView
    private lateinit var tvStatus: TextView

    private lateinit var layoutRelocateBar: LinearLayout
    private lateinit var tvRelocateHeading: TextView
    private lateinit var btnRelocMinus15: Button
    private lateinit var btnRelocPlus15: Button
    private lateinit var btnRelocPlus90: Button
    private lateinit var btnRelocFlip180: Button
    private lateinit var btnRelocSavedPoint: Button
    private lateinit var btnRelocCancel: Button
    private lateinit var btnRelocConfirm: Button

    private lateinit var btnZoomIn: Button
    private lateinit var btnZoomOut: Button
    private lateinit var btnZoomReset: Button

    private lateinit var cbLayerPosition: CheckBox
    private lateinit var cbLayerLidar: CheckBox
    private lateinit var cbLayerWalls: CheckBox
    private lateinit var rgTapMode: RadioGroup
    private lateinit var rbAddLoopPoint: RadioButton
    private lateinit var rbSpeakingPathPoint: RadioButton
    private lateinit var rbSpeakingInfoPoint: RadioButton
    private lateinit var btnTabLoop: Button
    private lateinit var btnTabSpeaking: Button
    private lateinit var layoutLoopControls: LinearLayout
    private lateinit var layoutSpeakingControls: LinearLayout
    private lateinit var btnLoopToggle: Button
    private lateinit var btnLoopSave: Button
    private lateinit var btnLoopSaves: Button
    private lateinit var btnLoopPoints: Button
    private lateinit var btnLoopClear: Button
    private lateinit var btnSpeakingToggle: Button
    private lateinit var btnSpeakingSave: Button
    private lateinit var btnSpeakingSaves: Button
    private lateinit var btnSpeakingPoints: Button
    private lateinit var btnSpeakingClear: Button

    private lateinit var robotController: DamanRobotController

    private var tapActionMode: TapActionMode = TapActionMode.DROP_AND_GO
    private var activeBottomTab: BottomTab = BottomTab.LOOP
    private var pendingMoveTarget: PendingMoveTarget? = null
    private var isBuildMode: Boolean = false
    private var isBackendLoopRunning: Boolean = false
    private var backendRunningMode: String = ""
    private var loopEpoch: Long = 0L
    private var speakingEpoch: Long = 0L
    private var activeLoopSaveId: String? = null
    private var activeLoopSaveName: String? = null
    private var activeSpeakingSaveId: String? = null
    private var activeSpeakingSaveName: String? = null
    private var currentMapBitmap: Bitmap? = null
    private var latestPositions: List<ReemanSavedPosition> = emptyList()
    private var latestWallPts: List<Pair<Float, Float>> = emptyList()
    private var latestRobotThetaRad: Double = 0.0
    private var telemetryTickCount: Int = 0
    private var isMapPollInFlight: Boolean = false
    private var isTelemetryPollInFlight: Boolean = false
    private var manualSpeedMps: Float = ReemanSpeedMath.DEFAULT_MANUAL_SPEED_MPS
    private var pathSpeedMps: Float = ReemanSpeedMath.DEFAULT_PATH_SPEED_MPS
    private val loopWaypoints = mutableListOf<ReemanSavedPosition>()
    private val speakingPathPoints = mutableListOf<ReemanSavedPosition>()
    private val speakingInfoPoints = mutableListOf<SpeakingInfoPoint>()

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
        manualSpeedMps = PreferencesHelper.getManualSpeedMps(this)
        pathSpeedMps = PreferencesHelper.getPathSpeedMps(this)

        bindViews()
        applySystemWindowInsets()
        setupTopBarControls()
        setupMapCallbacks()
        setupFloatingControls()
        setupRelocateControls()
        setupDpadControls()
        updateModeUi()
    }

    private fun applySystemWindowInsets() {
        val root = findViewById<View>(R.id.slamMapRoot)
        val topBar = findViewById<View>(R.id.slamTopBar)
        val mapContainer = findViewById<View>(R.id.slamMapContainer)

        val topBarBaseLeft = topBar.paddingLeft
        val topBarBaseTop = topBar.paddingTop
        val topBarBaseRight = topBar.paddingRight
        val topBarBaseBottom = topBar.paddingBottom

        val containerBaseLeft = mapContainer.paddingLeft
        val containerBaseTop = mapContainer.paddingTop
        val containerBaseRight = mapContainer.paddingRight
        val containerBaseBottom = mapContainer.paddingBottom

        ViewCompat.setOnApplyWindowInsetsListener(root) { _, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout()
            )
            topBar.setPadding(
                topBarBaseLeft + bars.left,
                topBarBaseTop + bars.top,
                topBarBaseRight + bars.right,
                topBarBaseBottom
            )
            mapContainer.setPadding(
                containerBaseLeft + bars.left,
                containerBaseTop,
                containerBaseRight + bars.right,
                containerBaseBottom + bars.bottom
            )
            insets
        }
        ViewCompat.requestApplyInsets(root)
    }

    override fun onStart() {
        super.onStart()
        startPolling()
        if (loopWaypoints.isEmpty()) {
            val capturedLoopEpoch = loopEpoch
            lifecycleScope.launch {
                val res = robotController.fetchLoopPath()
                val pts = res.getOrNull()
                if (pts != null &&
                    capturedLoopEpoch == loopEpoch &&
                    pts.isNotEmpty() &&
                    loopWaypoints.isEmpty()
                ) {
                    loopWaypoints.addAll(pts)
                    slamMapView.setLoopWaypoints(loopWaypoints, -1)
                    updateLoopButtonUi()
                }
            }
        }
        if (speakingPathPoints.isEmpty() && speakingInfoPoints.isEmpty()) {
            val capturedSpeakingEpoch = speakingEpoch
            lifecycleScope.launch {
                val res = robotController.fetchSpeakingTour()
                val tour = res.getOrNull()
                if (tour != null &&
                    capturedSpeakingEpoch == speakingEpoch &&
                    (tour.pathPoints.isNotEmpty() || tour.infoPoints.isNotEmpty()) &&
                    speakingPathPoints.isEmpty() &&
                    speakingInfoPoints.isEmpty()
                ) {
                    speakingPathPoints.addAll(tour.pathPoints)
                    speakingInfoPoints.addAll(tour.infoPoints)
                    slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                    updateSpeakingButtonUi()
                    tvStatus.text = "Loaded speaking tour (${speakingPathPoints.size} path, ${speakingInfoPoints.size} info)"
                }
            }
        }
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
        btnMaps = findViewById(R.id.btnSlamMaps)
        btnList = findViewById(R.id.btnSlamList)
        btnSpeed = findViewById(R.id.btnSlamSpeed)
        btnEStop = findViewById(R.id.btnSlamEStop)
        slamMapView = findViewById(R.id.slamMapView)
        tvStatus = findViewById(R.id.tvSlamStatus)

        layoutRelocateBar = findViewById(R.id.layoutRelocateBar)
        tvRelocateHeading = findViewById(R.id.tvRelocateHeading)
        btnRelocMinus15 = findViewById(R.id.btnRelocMinus15)
        btnRelocPlus15 = findViewById(R.id.btnRelocPlus15)
        btnRelocPlus90 = findViewById(R.id.btnRelocPlus90)
        btnRelocFlip180 = findViewById(R.id.btnRelocFlip180)
        btnRelocSavedPoint = findViewById(R.id.btnRelocSavedPoint)
        btnRelocCancel = findViewById(R.id.btnRelocCancel)
        btnRelocConfirm = findViewById(R.id.btnRelocConfirm)

        btnZoomIn = findViewById(R.id.btnZoomIn)
        btnZoomOut = findViewById(R.id.btnZoomOut)
        btnZoomReset = findViewById(R.id.btnZoomReset)

        cbLayerPosition = findViewById(R.id.cbLayerPosition)
        cbLayerLidar = findViewById(R.id.cbLayerLidar)
        cbLayerWalls = findViewById(R.id.cbLayerWalls)
        rgTapMode = findViewById(R.id.rgTapMode)
        rbAddLoopPoint = findViewById(R.id.rbAddLoopPoint)
        rbSpeakingPathPoint = findViewById(R.id.rbSpeakingPathPoint)
        rbSpeakingInfoPoint = findViewById(R.id.rbSpeakingInfoPoint)
        btnTabLoop = findViewById(R.id.btnTabLoop)
        btnTabSpeaking = findViewById(R.id.btnTabSpeaking)
        layoutLoopControls = findViewById(R.id.layoutLoopControls)
        layoutSpeakingControls = findViewById(R.id.layoutSpeakingControls)
        btnLoopToggle = findViewById(R.id.btnLoopToggle)
        btnLoopSave = findViewById(R.id.btnLoopSave)
        btnLoopSaves = findViewById(R.id.btnLoopSaves)
        btnLoopPoints = findViewById(R.id.btnLoopPoints)
        btnLoopClear = findViewById(R.id.btnLoopClear)
        btnSpeakingToggle = findViewById(R.id.btnSpeakingToggle)
        btnSpeakingSave = findViewById(R.id.btnSpeakingSave)
        btnSpeakingSaves = findViewById(R.id.btnSpeakingSaves)
        btnSpeakingPoints = findViewById(R.id.btnSpeakingPoints)
        btnSpeakingClear = findViewById(R.id.btnSpeakingClear)
    }

    private fun setupTopBarControls() {
        btnBack.setOnClickListener { finish() }

        btnModeToggle.setOnClickListener {
            val targetMode = if (isBuildMode) MODE_NAVIGATION else MODE_BUILD_MAP
            val targetLabel = if (targetMode == MODE_BUILD_MAP) "Build Map" else "Navi Mode"
            runActionButton(btnModeToggle, "Switching to $targetLabel...") {
                val res = robotController.setReemanMode(targetMode)
                if (res.isSuccess) {
                    isBuildMode = (targetMode == MODE_BUILD_MAP)
                    updateModeUi()
                    tvStatus.text = "Switched to $targetLabel"
                    if (targetMode == MODE_NAVIGATION) {
                        pollMapOnce()
                        pollTelemetryOnce()
                    }
                } else {
                    // Reeman often restarts ROS nodes during Build <-> Navi transitions; verify
                    // live mode before reporting failure in case the transition actually succeeded.
                    val actualMode = robotController.fetchReemanMode().getOrNull()
                    if (actualMode == targetMode) {
                        isBuildMode = (targetMode == MODE_BUILD_MAP)
                        updateModeUi()
                        tvStatus.text = "Switched to $targetLabel"
                        if (targetMode == MODE_NAVIGATION) {
                            pollMapOnce()
                            pollTelemetryOnce()
                        }
                    } else {
                        val err = res.exceptionOrNull()?.message ?: "unreachable"
                        tvStatus.text = "Mode switch failed: $err"
                        Toast.makeText(
                            this@SlamMapActivity,
                            "Mode switch failed: $err",
                            Toast.LENGTH_LONG
                        ).show()
                    }
                }
            }
        }

        btnSaveMap.setOnClickListener {
            lifecycleScope.launch {
                val liveMode = robotController.fetchReemanMode().getOrNull()
                if (liveMode != null) {
                    isBuildMode = (liveMode == MODE_BUILD_MAP)
                    updateModeUi()
                }
                if (!isBuildMode) {
                    AlertDialog.Builder(this@SlamMapActivity)
                        .setTitle("Not in Build Map Mode")
                        .setMessage("You are currently in Navi Mode. Switch to Build Map mode first, or save the active map as-is with a name?")
                        .setPositiveButton("Save Anyway") { _, _ -> showSaveNamedMapDialog() }
                        .setNeutralButton("Switch to Build") { _, _ -> btnModeToggle.performClick() }
                        .setNegativeButton("Cancel", null)
                        .show()
                } else {
                    showSaveNamedMapDialog()
                }
            }
        }

        btnMaps.setOnClickListener { showSavedMapsDialog() }

        btnList.setOnClickListener { showCalibrationListDialog() }

        btnSpeed.setOnClickListener { showSpeedControlDialog() }

        btnEStop.setOnClickListener { triggerEmergencyStop() }
    }

    private fun progressToSpeedMps(progress: Int): Float {
        return ReemanSpeedMath.clampSpeedMps(
            ReemanSpeedMath.SPEED_MPS_MIN + (progress.coerceIn(0, 14) * 0.05f)
        )
    }

    private fun speedMpsToProgress(speedMps: Float): Int {
        val safe = ReemanSpeedMath.clampSpeedMps(speedMps)
        return Math.round((safe - ReemanSpeedMath.SPEED_MPS_MIN) / 0.05f).coerceIn(0, 14)
    }

    private fun showSpeedControlDialog() {
        val view = layoutInflater.inflate(R.layout.dialog_robot_speed, null)
        val seekManual = view.findViewById<SeekBar>(R.id.seekManualSpeed)
        val seekPath = view.findViewById<SeekBar>(R.id.seekPathSpeed)
        val tvManualVal = view.findViewById<TextView>(R.id.tvManualSpeedValue)
        val tvTurnNote = view.findViewById<TextView>(R.id.tvManualTurnNote)
        val tvPathVal = view.findViewById<TextView>(R.id.tvPathSpeedValue)
        val btnReset = view.findViewById<Button>(R.id.btnSpeedReset)
        val btnCancel = view.findViewById<Button>(R.id.btnSpeedCancel)
        val btnApply = view.findViewById<Button>(R.id.btnSpeedApply)

        fun updateManualLabels(speed: Float) {
            tvManualVal.text = String.format(Locale.US, "%.2f m/s", speed)
            val turnRad = ReemanSpeedMath.autoScaleAngularRad(speed)
            tvTurnNote.text = String.format(Locale.US, "Turn speed auto-scales: %.2f rad/s", turnRad)
        }

        fun updatePathLabel(speed: Float) {
            tvPathVal.text = String.format(Locale.US, "%.2f m/s", speed)
        }

        seekManual.progress = speedMpsToProgress(manualSpeedMps)
        seekPath.progress = speedMpsToProgress(pathSpeedMps)
        updateManualLabels(progressToSpeedMps(seekManual.progress))
        updatePathLabel(progressToSpeedMps(seekPath.progress))

        seekManual.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(seekBar: SeekBar?, progress: Int, fromUser: Boolean) {
                updateManualLabels(progressToSpeedMps(progress))
            }
            override fun onStartTrackingTouch(seekBar: SeekBar?) {}
            override fun onStopTrackingTouch(seekBar: SeekBar?) {}
        })

        seekPath.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(seekBar: SeekBar?, progress: Int, fromUser: Boolean) {
                updatePathLabel(progressToSpeedMps(progress))
            }
            override fun onStartTrackingTouch(seekBar: SeekBar?) {}
            override fun onStopTrackingTouch(seekBar: SeekBar?) {}
        })

        val dialog = AlertDialog.Builder(this)
            .setView(view)
            .create()

        btnReset.setOnClickListener {
            seekManual.progress = speedMpsToProgress(ReemanSpeedMath.DEFAULT_MANUAL_SPEED_MPS)
            seekPath.progress = speedMpsToProgress(ReemanSpeedMath.DEFAULT_PATH_SPEED_MPS)
        }

        btnCancel.setOnClickListener { dialog.dismiss() }

        btnApply.setOnClickListener {
            val newManual = progressToSpeedMps(seekManual.progress)
            val newPath = progressToSpeedMps(seekPath.progress)
            manualSpeedMps = newManual
            pathSpeedMps = newPath
            PreferencesHelper.setManualSpeedMps(this, newManual)
            PreferencesHelper.setPathSpeedMps(this, newPath)
            dialog.dismiss()

            tvStatus.text = String.format(
                Locale.US,
                "Applying speed: Manual %.2f • Path %.2f m/s...",
                newManual,
                newPath
            )
            lifecycleScope.launch {
                val res = robotController.setReemanPathSpeed(newPath, manualSpeedMps = newManual)
                if (res.isSuccess) {
                    tvStatus.text = String.format(
                        Locale.US,
                        "Speed saved: Manual %.2f • Path %.2f m/s",
                        newManual,
                        newPath
                    )
                } else {
                    val err = res.exceptionOrNull()?.message ?: "unreachable"
                    tvStatus.text = String.format(
                        Locale.US,
                        "Saved locally (Manual %.2f • Path %.2f); robot update failed: %s",
                        newManual,
                        newPath,
                        err
                    )
                }
            }
        }

        dialog.show()
    }

    private fun runActionButton(button: Button, busyText: String, action: suspend () -> Unit) {
        tvStatus.text = busyText
        button.isEnabled = false
        button.alpha = 0.6f
        lifecycleScope.launch {
            try {
                action()
            } finally {
                button.isEnabled = true
                button.alpha = 1f
            }
        }
    }

    private fun showSaveNamedMapDialog() {
        val input = EditText(this).apply {
            hint = "e.g. AI Lab 4"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS
        }
        AlertDialog.Builder(this)
            .setTitle("Save SLAM Map")
            .setMessage("Give this map a friendly name. It will be saved on the robot and backed up to your PC.")
            .setView(input)
            .setPositiveButton("Save") { _, _ ->
                val mapName = input.text?.toString()?.trim().orEmpty()
                if (mapName.isEmpty()) {
                    Toast.makeText(this, "Please enter a map name", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                runActionButton(btnSaveMap, "Saving map \"$mapName\"...") {
                    val res = robotController.saveNamedReemanMap(mapName)
                    if (res.isSuccess) {
                        isBuildMode = false
                        updateModeUi()
                        tvStatus.text = "Saved \"$mapName\" (robot + PC backup)"
                        Toast.makeText(
                            this@SlamMapActivity,
                            "Saved \"$mapName\"",
                            Toast.LENGTH_SHORT
                        ).show()
                        pollMapOnce()
                        pollTelemetryOnce()
                    } else {
                        val err = res.exceptionOrNull()?.message ?: "unreachable"
                        tvStatus.text = "Save map failed: $err"
                        Toast.makeText(
                            this@SlamMapActivity,
                            "Save map failed: $err",
                            Toast.LENGTH_LONG
                        ).show()
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showSavedMapsDialog() {
        tvStatus.text = "Loading saved maps..."
        lifecycleScope.launch {
            val res = robotController.fetchReemanMaps()
            if (res.isFailure) {
                val err = res.exceptionOrNull()?.message ?: "backend unreachable"
                tvStatus.text = "Maps load failed: $err"
                Toast.makeText(this@SlamMapActivity, "Failed to load maps: $err", Toast.LENGTH_SHORT).show()
                return@launch
            }
            val maps = res.getOrDefault(emptyList())
            if (maps.isEmpty()) {
                tvStatus.text = "No saved maps found"
                AlertDialog.Builder(this@SlamMapActivity)
                    .setTitle("Saved Maps")
                    .setMessage("No maps saved yet. Switch to Build Map, drive around, then tap Save Map.")
                    .setPositiveButton("OK", null)
                    .show()
                return@launch
            }
            val labels = maps.map { map ->
                buildString {
                    append(map.displayName())
                    if (map.isActive) append("  [ACTIVE]")
                    append("\n")
                    if (map.width > 0 && map.height > 0) {
                        append("${map.width}×${map.height} • ")
                    }
                    append(
                        when {
                            map.source == "both" -> "Robot + PC Backup"
                            map.source == "backup" -> "PC Backup only"
                            else -> "Robot"
                        }
                    )
                }
            }.toTypedArray()
            tvStatus.text = "Loaded ${maps.size} saved maps"
            AlertDialog.Builder(this@SlamMapActivity)
                .setTitle("Saved SLAM Maps (${maps.size})")
                .setItems(labels) { _, idx ->
                    showSavedMapActionsDialog(maps[idx])
                }
                .setNegativeButton("Close", null)
                .show()
        }
    }

    private fun showSavedMapActionsDialog(map: ReemanSavedMap) {
        val actions = arrayOf("Apply Map on Robot", "Rename Map", "Delete Map")
        AlertDialog.Builder(this)
            .setTitle(map.displayName())
            .setItems(actions) { _, idx ->
                when (idx) {
                    0 -> {
                        tvStatus.text = "Applying \"${map.displayName()}\"..."
                        lifecycleScope.launch {
                            val res = robotController.applyReemanMap(map.id)
                            if (res.isSuccess) {
                                tvStatus.text = "Applied map \"${map.displayName()}\""
                                Toast.makeText(
                                    this@SlamMapActivity,
                                    "Loaded \"${map.displayName()}\"",
                                    Toast.LENGTH_SHORT
                                ).show()
                                pollMapOnce()
                                pollTelemetryOnce()
                            } else {
                                val err = res.exceptionOrNull()?.message ?: "failed"
                                tvStatus.text = "Apply failed: $err"
                                Toast.makeText(this@SlamMapActivity, "Apply failed: $err", Toast.LENGTH_SHORT).show()
                            }
                        }
                    }
                    1 -> {
                        val input = EditText(this).apply {
                            setText(map.alias)
                            hint = "New map name (e.g. AI Lab 2)"
                            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS
                        }
                        AlertDialog.Builder(this)
                            .setTitle("Rename \"${map.displayName()}\"")
                            .setView(input)
                            .setPositiveButton("Rename") { _, _ ->
                                val newName = input.text?.toString()?.trim().orEmpty()
                                if (newName.isEmpty()) {
                                    Toast.makeText(this, "Name cannot be empty", Toast.LENGTH_SHORT).show()
                                    return@setPositiveButton
                                }
                                lifecycleScope.launch {
                                    val res = robotController.renameReemanMap(map.id, newName)
                                    if (res.isSuccess) {
                                        tvStatus.text = "Renamed to \"$newName\""
                                        Toast.makeText(this@SlamMapActivity, "Renamed to \"$newName\"", Toast.LENGTH_SHORT).show()
                                    } else {
                                        val err = res.exceptionOrNull()?.message ?: "failed"
                                        tvStatus.text = "Rename failed: $err"
                                    }
                                }
                            }
                            .setNegativeButton("Cancel", null)
                            .show()
                    }
                    2 -> {
                        val cbDeleteBackup = CheckBox(this).apply {
                            text = "Also delete PC backup copy"
                            isChecked = false
                        }
                        AlertDialog.Builder(this)
                            .setTitle("Delete \"${map.displayName()}\"?")
                            .setMessage("This removes the map from the robot.")
                            .apply { if (map.hasBackup) setView(cbDeleteBackup) }
                            .setPositiveButton("Delete") { _, _ ->
                                lifecycleScope.launch {
                                    val res = robotController.deleteReemanMap(
                                        map.id,
                                        deleteBackup = cbDeleteBackup.isChecked
                                    )
                                    if (res.isSuccess) {
                                        tvStatus.text = "Deleted \"${map.displayName()}\""
                                        Toast.makeText(this@SlamMapActivity, "Map deleted", Toast.LENGTH_SHORT).show()
                                    } else {
                                        val err = res.exceptionOrNull()?.message ?: "failed"
                                        tvStatus.text = "Delete failed: $err"
                                    }
                                }
                            }
                            .setNegativeButton("Cancel", null)
                            .show()
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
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
            val moveTarget = pendingMoveTarget
            if (moveTarget != null) {
                applyPendingMove(moveTarget, wx, wy)
            } else when (tapActionMode) {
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
                    slamMapView.setRelocatePreview(wx.toFloat(), wy.toFloat(), latestRobotThetaRad)
                    showRelocateBar(latestRobotThetaRad)
                    tvStatus.text = String.format(
                        Locale.US,
                        "Relocate preview (%.2f, %.2f) — drag arrow or Confirm",
                        wx,
                        wy
                    )
                }
                TapActionMode.MOVE_CHARGING_PORT -> {
                    val existingDockTheta = latestPositions
                        .firstOrNull { it.name.equals("charging_pile", ignoreCase = true) }
                        ?.let { Math.toRadians(it.thetaDeg) }
                        ?: latestRobotThetaRad
                    slamMapView.setRelocatePreview(wx.toFloat(), wy.toFloat(), existingDockTheta)
                    showRelocateBar(existingDockTheta)
                    tvStatus.text = String.format(
                        Locale.US,
                        "Charging port preview (%.2f, %.2f) — drag arrow or Save Dock",
                        wx,
                        wy
                    )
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
                TapActionMode.SPEAKING_PATH_POINT -> {
                    val pathPt = ReemanSavedPosition(
                        name = "P${speakingPathPoints.size + 1}",
                        x = wx,
                        y = wy,
                        thetaDeg = 0.0
                    )
                    addSpeakingPathPoint(pathPt)
                }
                TapActionMode.SPEAKING_INFO_POINT -> {
                    showAddSpeakingInfoPointDialog(
                        wx = wx,
                        wy = wy,
                        defaultLabel = "I${speakingInfoPoints.size + 1}"
                    )
                }
            }
        }

        slamMapView.onSavedPositionTapped = { pos ->
            when (tapActionMode) {
                TapActionMode.ADD_LOOP_POINT -> addWaypointToLoop(pos)
                TapActionMode.SPEAKING_PATH_POINT -> {
                    addSpeakingPathPoint(
                        ReemanSavedPosition(
                            name = pos.name,
                            x = pos.x,
                            y = pos.y,
                            thetaDeg = pos.thetaDeg
                        )
                    )
                }
                TapActionMode.SPEAKING_INFO_POINT -> {
                    showAddSpeakingInfoPointDialog(
                        wx = pos.x,
                        wy = pos.y,
                        defaultLabel = pos.name,
                        defaultSpeech = pos.speechText.orEmpty()
                    )
                }
                else -> showSavedPositionActionDialog(pos)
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
                R.id.rbMoveChargingPort -> TapActionMode.MOVE_CHARGING_PORT
                R.id.rbAddLoopPoint -> TapActionMode.ADD_LOOP_POINT
                R.id.rbSpeakingPathPoint -> TapActionMode.SPEAKING_PATH_POINT
                R.id.rbSpeakingInfoPoint -> TapActionMode.SPEAKING_INFO_POINT
                else -> TapActionMode.DROP_AND_GO
            }
            val inVisualPlacement = (tapActionMode == TapActionMode.RELOCATE ||
                tapActionMode == TapActionMode.MOVE_CHARGING_PORT)
            slamMapView.isRelocateDragEnabled = inVisualPlacement
            if (!inVisualPlacement) {
                clearRelocatePreview()
            } else if (tapActionMode == TapActionMode.MOVE_CHARGING_PORT) {
                btnRelocSavedPoint.text = "Robot Pose"
                btnRelocConfirm.text = "Save Dock"
                tvStatus.text = "Tap map to place charging_pile, drag arrow to set dock angle"
            } else {
                btnRelocSavedPoint.text = "Saved Pt"
                btnRelocConfirm.text = "Confirm"
                tvStatus.text = "Tap map to place robot, drag arrow to set direction"
            }
        }

        btnTabLoop.setOnClickListener { selectBottomTab(BottomTab.LOOP) }
        btnTabSpeaking.setOnClickListener { selectBottomTab(BottomTab.SPEAKING) }

        btnLoopToggle.setOnClickListener {
            if (isLoopRunning()) {
                stopWaypointLoop(cancelRobotNav = true)
            } else {
                startWaypointLoop()
            }
        }

        btnLoopSave.setOnClickListener { handleLoopSaveClick() }

        btnLoopSaves.setOnClickListener { showLoopSavesDialog() }

        btnLoopPoints.setOnClickListener { showLoopPointsDialog() }

        btnLoopClear.setOnClickListener {
            AlertDialog.Builder(this)
                .setTitle("Clear Loop Waypoints?")
                .setMessage("This will stop any active loop and clear the points on screen. Your saved loop points will NOT be deleted.")
                .setPositiveButton("Clear") { _, _ ->
                    loopEpoch++
                    clearPendingMove()
                    val wasRunning = isLoopRunning()
                    stopWaypointLoop(cancelRobotNav = wasRunning)
                    loopWaypoints.clear()
                    activeLoopSaveId = null
                    activeLoopSaveName = null
                    slamMapView.setLoopWaypoints(emptyList(), -1)
                    updateLoopButtonUi()
                    tvStatus.text = "Loop screen cleared (saved points kept)"
                }
                .setNegativeButton("Cancel", null)
                .show()
        }

        btnSpeakingPoints.setOnClickListener { showSpeakingPointsDialog() }

        btnSpeakingToggle.setOnClickListener {
            if (isSpeakingRunning()) {
                stopSpeakingTour(cancelRobotNav = true)
            } else {
                startSpeakingTour()
            }
        }

        btnSpeakingSave.setOnClickListener { handleSpeakingSaveClick() }

        btnSpeakingSaves.setOnClickListener { showSpeakingSavesDialog() }

        btnSpeakingClear.setOnClickListener {
            AlertDialog.Builder(this)
                .setTitle("Clear Speaking Tour?")
                .setMessage("This will stop any active speaking tour and clear the path & info points on screen. Your saved speaking tours will NOT be deleted.")
                .setPositiveButton("Clear") { _, _ ->
                    speakingEpoch++
                    clearPendingMove()
                    val wasRunning = isSpeakingRunning()
                    stopSpeakingTour(cancelRobotNav = false)
                    speakingPathPoints.clear()
                    speakingInfoPoints.clear()
                    activeSpeakingSaveId = null
                    activeSpeakingSaveName = null
                    slamMapView.setSpeakingTourOverlays(emptyList(), emptyList(), -1)
                    updateSpeakingButtonUi()
                    if (wasRunning) {
                        lifecycleScope.launch {
                            withContext(NonCancellable) {
                                robotController.stopReemanLoop()
                                robotController.cancelReemanNavigation()
                                robotController.stop()
                            }
                        }
                    }
                    tvStatus.text = "Speaking screen cleared (saved tours kept)"
                }
                .setNegativeButton("Cancel", null)
                .show()
        }

        selectBottomTab(BottomTab.LOOP)
        updateLoopButtonUi()
        updateSpeakingButtonUi()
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
                        speed = DamanRobotController.DEFAULT_SPEED,
                        linearSpeedMps = manualSpeedMps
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

    private fun setupRelocateControls() {
        slamMapView.onRelocateHeadingChanged = { thetaRad ->
            updateRelocateHeadingLabel(thetaRad)
        }
        val nudge: (Double) -> Unit = nudge@{ deltaDeg ->
            val preview = slamMapView.getRelocatePreview() ?: return@nudge
            val newTheta = SlamMapGestureMath.normalizeAngleRad(preview.third + Math.toRadians(deltaDeg))
            slamMapView.setRelocatePreview(preview.first, preview.second, newTheta)
            updateRelocateHeadingLabel(newTheta)
        }
        btnRelocMinus15.setOnClickListener { nudge(-15.0) }
        btnRelocPlus15.setOnClickListener { nudge(15.0) }
        btnRelocPlus90.setOnClickListener { nudge(90.0) }
        btnRelocFlip180.setOnClickListener { nudge(180.0) }
        btnRelocCancel.setOnClickListener {
            clearRelocatePreview()
            tvStatus.text = "Relocate canceled"
        }
        btnRelocSavedPoint.setOnClickListener {
            if (tapActionMode == TapActionMode.MOVE_CHARGING_PORT) {
                tvStatus.text = "Reading current robot pose for charging_pile..."
                lifecycleScope.launch {
                    val poseJson = robotController.fetchReemanPose().getOrNull()
                    if (poseJson == null || !poseJson.has("x") || !poseJson.has("y")) {
                        Toast.makeText(
                            this@SlamMapActivity,
                            "Failed to read current robot pose",
                            Toast.LENGTH_SHORT
                        ).show()
                        return@launch
                    }
                    val x = poseJson.optDouble("x", 0.0)
                    val y = poseJson.optDouble("y", 0.0)
                    val thetaRad = poseJson.optDouble("theta", 0.0)
                    slamMapView.setRelocatePreview(x.toFloat(), y.toFloat(), thetaRad)
                    showRelocateBar(thetaRad)
                    tvStatus.text = "Previewing charging_pile at robot pose — tap Save Dock"
                }
                return@setOnClickListener
            }
            if (latestPositions.isEmpty()) {
                Toast.makeText(this, "No saved positions yet", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            val names = latestPositions.map {
                String.format(Locale.US, "%s (%.2f, %.2f, %.0f°)", it.name, it.x, it.y, it.thetaDeg)
            }.toTypedArray()
            AlertDialog.Builder(this)
                .setTitle("Relocate to Saved Point")
                .setItems(names) { _, idx ->
                    val pos = latestPositions[idx]
                    val thetaRad = Math.toRadians(pos.thetaDeg)
                    slamMapView.setRelocatePreview(pos.x.toFloat(), pos.y.toFloat(), thetaRad)
                    showRelocateBar(thetaRad)
                    tvStatus.text = "Previewing ${pos.name} — tap Confirm to relocate"
                }
                .setNegativeButton("Cancel", null)
                .show()
        }
        btnRelocConfirm.setOnClickListener {
            val preview = slamMapView.getRelocatePreview() ?: return@setOnClickListener
            val (wx, wy, thetaRad) = preview
            val thetaDeg = Math.toDegrees(SlamMapGestureMath.normalizeAngleRad(thetaRad))
            if (tapActionMode == TapActionMode.MOVE_CHARGING_PORT) {
                runActionButton(
                    btnRelocConfirm,
                    String.format(Locale.US, "Saving charging_pile at (%.2f, %.2f, %.0f°)...", wx, wy, thetaDeg)
                ) {
                    val res = robotController.saveReemanPosition(
                        "charging_pile",
                        wx.toDouble(),
                        wy.toDouble(),
                        thetaDeg
                    )
                    if (res.isSuccess) {
                        clearRelocatePreview()
                        tvStatus.text = String.format(
                            Locale.US,
                            "⚡ charging_pile moved to (%.2f, %.2f, %.0f°)",
                            wx,
                            wy,
                            thetaDeg
                        )
                        Toast.makeText(this@SlamMapActivity, "Charging port updated", Toast.LENGTH_SHORT).show()
                        telemetryTickCount = 0
                        pollTelemetryOnce()
                    } else {
                        val err = res.exceptionOrNull()?.message ?: "unreachable"
                        tvStatus.text = "Save charging port failed: $err"
                        Toast.makeText(
                            this@SlamMapActivity,
                            "Save charging port failed: $err",
                            Toast.LENGTH_SHORT
                        ).show()
                    }
                }
                return@setOnClickListener
            }
            runActionButton(
                btnRelocConfirm,
                String.format(Locale.US, "Relocating to (%.2f, %.2f, %.0f°)...", wx, wy, thetaDeg)
            ) {
                val res = robotController.relocateReemanPose(wx.toDouble(), wy.toDouble(), thetaRad)
                if (res.isSuccess) {
                    clearRelocatePreview()
                    tvStatus.text = String.format(
                        Locale.US,
                        "Relocated to (%.2f, %.2f, %.0f°)",
                        wx,
                        wy,
                        thetaDeg
                    )
                    Toast.makeText(this@SlamMapActivity, "Robot relocated", Toast.LENGTH_SHORT).show()
                } else {
                    val err = res.exceptionOrNull()?.message ?: "unreachable"
                    tvStatus.text = "Relocate failed: $err"
                    Toast.makeText(this@SlamMapActivity, "Relocate failed: $err", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    private fun showRelocateBar(thetaRad: Double) {
        updateRelocateHeadingLabel(thetaRad)
        layoutRelocateBar.visibility = View.VISIBLE
    }

    private fun updateRelocateHeadingLabel(thetaRad: Double) {
        val deg = Math.toDegrees(SlamMapGestureMath.normalizeAngleRad(thetaRad))
        tvRelocateHeading.text = String.format(Locale.US, "Drag arrow or nudge • Heading: %.0f°", deg)
    }

    private fun clearRelocatePreview() {
        slamMapView.setRelocatePreview(null, null, 0.0)
        layoutRelocateBar.visibility = View.GONE
    }

    private suspend fun pollMapOnce() {
        if (isMapPollInFlight) return
        isMapPollInFlight = true
        try {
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
        } finally {
            isMapPollInFlight = false
        }
    }

    private suspend fun pollTelemetryOnce() {
        if (isTelemetryPollInFlight) return
        isTelemetryPollInFlight = true
        val capturedLoopEpoch = loopEpoch
        val capturedSpeakingEpoch = speakingEpoch
        val refreshStaticLayers = (telemetryTickCount % 3 == 0) || latestPositions.isEmpty()
        telemetryTickCount++
        try {
        coroutineScope {
            val poseDeferred = async(Dispatchers.IO) { robotController.fetchReemanPose() }
            val laserDeferred = async(Dispatchers.IO) { robotController.fetchReemanLaser() }
            val wallsDeferred = if (refreshStaticLayers) {
                async(Dispatchers.IO) { robotController.fetchReemanWalls() }
            } else null
            val positionsDeferred = if (refreshStaticLayers) {
                async(Dispatchers.IO) { robotController.fetchReemanPositions() }
            } else null
            val batteryDeferred = async(Dispatchers.IO) { robotController.fetchReemanBatteryStatus() }
            val loopDeferred = async(Dispatchers.IO) { robotController.fetchReemanLoopStatus() }

            val poseJson = poseDeferred.await().getOrNull()
            val laserPts = laserDeferred.await().getOrDefault(emptyList())
            val wallPts = if (wallsDeferred != null) {
                val res = wallsDeferred.await()
                if (res.isSuccess) {
                    latestWallPts = res.getOrDefault(emptyList())
                }
                latestWallPts
            } else {
                latestWallPts
            }
            val positions = if (positionsDeferred != null) {
                val positionsRes = positionsDeferred.await()
                if (positionsRes.isSuccess) {
                    latestPositions = positionsRes.getOrDefault(emptyList())
                }
                latestPositions
            } else {
                latestPositions
            }

            val poseX = poseJson?.takeIf { it.has("x") }?.optDouble("x", Double.NaN)
                ?.toFloat()?.takeIf { it.isFinite() }
            val poseY = poseJson?.takeIf { it.has("y") }?.optDouble("y", Double.NaN)
                ?.toFloat()?.takeIf { it.isFinite() }
            val thetaRad = poseJson?.optDouble("theta", 0.0)
                ?.toFloat()?.takeIf { it.isFinite() } ?: 0f
            latestRobotThetaRad = thetaRad.toDouble()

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
                    tvBattery.text = "Battery: $battery%$suffix • ${robotController.activeRouteLabel()}"
                }
            }

            loopDeferred.await().getOrNull()?.let { loopJson ->
                val running = loopJson.optBoolean("running", false)
                val charging = loopJson.optBoolean("charging", false)
                val mode = loopJson.optString("mode", "loop")
                val statusTxt = loopJson.optString("status_text", "")
                if (running) {
                    val activeIdx = loopJson.optInt("active_index", -1)
                    if (mode == "speaking") {
                        if (capturedSpeakingEpoch == speakingEpoch) {
                            isBackendLoopRunning = true
                            backendRunningMode = mode
                            val ptsArr = loopJson.optJSONArray("points")
                            if (ptsArr != null && ptsArr.length() > 0 && speakingPathPoints.isEmpty()) {
                                speakingPathPoints.addAll(DamanRobotController.parseReemanLoopPoints(ptsArr))
                            }
                            val infoArr = loopJson.optJSONArray("info_points")
                            if (infoArr != null && infoArr.length() > 0 && speakingInfoPoints.isEmpty()) {
                                speakingInfoPoints.addAll(DamanRobotController.parseSpeakingInfoPoints(infoArr))
                            }
                            slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, activeIdx)
                            if (statusTxt.isNotBlank()) tvStatus.text = statusTxt
                        }
                        if (capturedLoopEpoch == loopEpoch && waypointLoopJob?.isActive != true) {
                            slamMapView.setLoopWaypoints(loopWaypoints, -1)
                        }
                    } else {
                        if (capturedLoopEpoch == loopEpoch) {
                            isBackendLoopRunning = true
                            backendRunningMode = mode
                            val ptsArr = loopJson.optJSONArray("points")
                            if (ptsArr != null && ptsArr.length() > 0 && loopWaypoints.isEmpty()) {
                                loopWaypoints.addAll(DamanRobotController.parseReemanLoopPoints(ptsArr))
                            }
                            slamMapView.setLoopWaypoints(loopWaypoints, activeIdx)
                            if (statusTxt.isNotBlank()) tvStatus.text = statusTxt
                        }
                        if (capturedSpeakingEpoch == speakingEpoch) {
                            slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                        }
                    }
                } else {
                    if (capturedLoopEpoch == loopEpoch && capturedSpeakingEpoch == speakingEpoch) {
                        isBackendLoopRunning = false
                        backendRunningMode = ""
                    }
                    if (charging) {
                        if (capturedLoopEpoch == loopEpoch && capturedSpeakingEpoch == speakingEpoch) {
                            tvStatus.text = if (statusTxt.isNotBlank()) statusTxt else "⚡ Charging at dock..."
                        }
                        if (capturedSpeakingEpoch == speakingEpoch) {
                            slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                        }
                    } else {
                        if (capturedLoopEpoch == loopEpoch && waypointLoopJob?.isActive != true) {
                            slamMapView.setLoopWaypoints(loopWaypoints, -1)
                        }
                        if (capturedSpeakingEpoch == speakingEpoch) {
                            slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                        }
                    }
                }
                updateLoopButtonUi()
                updateSpeakingButtonUi()
            }
        }
        } finally {
            isTelemetryPollInFlight = false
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

    private fun selectBottomTab(tab: BottomTab) {
        clearPendingMove()
        activeBottomTab = tab
        val isLoop = (tab == BottomTab.LOOP)

        rbAddLoopPoint.visibility = if (isLoop) View.VISIBLE else View.GONE
        rbSpeakingPathPoint.visibility = if (isLoop) View.GONE else View.VISIBLE
        rbSpeakingInfoPoint.visibility = if (isLoop) View.GONE else View.VISIBLE

        layoutLoopControls.visibility = if (isLoop) View.VISIBLE else View.GONE
        layoutSpeakingControls.visibility = if (isLoop) View.GONE else View.VISIBLE

        btnTabLoop.backgroundTintList = android.content.res.ColorStateList.valueOf(
            android.graphics.Color.parseColor(if (isLoop) "#0F766E" else "#334155")
        )
        btnTabLoop.setTextColor(
            android.graphics.Color.parseColor(if (isLoop) "#FFFFFF" else "#CBD5E1")
        )
        btnTabSpeaking.backgroundTintList = android.content.res.ColorStateList.valueOf(
            android.graphics.Color.parseColor(if (isLoop) "#334155" else "#D97706")
        )
        btnTabSpeaking.setTextColor(
            android.graphics.Color.parseColor(if (isLoop) "#CBD5E1" else "#FFFFFF")
        )

        if (isLoop && (tapActionMode == TapActionMode.SPEAKING_PATH_POINT || tapActionMode == TapActionMode.SPEAKING_INFO_POINT)) {
            rgTapMode.check(R.id.rbAddLoopPoint)
        } else if (!isLoop && tapActionMode == TapActionMode.ADD_LOOP_POINT) {
            rgTapMode.check(R.id.rbSpeakingPathPoint)
        }
    }

    private fun clearPendingMove() {
        pendingMoveTarget = null
        slamMapView.setEditingHighlight(null, -1)
    }

    private fun startPendingMove(kind: MoveTargetKind, index: Int, label: String) {
        pendingMoveTarget = PendingMoveTarget(kind, index)
        val kindTag = when (kind) {
            MoveTargetKind.LOOP -> "loop"
            MoveTargetKind.SPEAKING_PATH -> "speaking_path"
            MoveTargetKind.SPEAKING_INFO -> "speaking_info"
        }
        slamMapView.setEditingHighlight(kindTag, index)
        tvStatus.text = "Tap the map to move $label"
        Toast.makeText(this, "Tap new spot on map for $label", Toast.LENGTH_SHORT).show()
    }

    private fun applyPendingMove(target: PendingMoveTarget, wx: Double, wy: Double) {
        val label: String
        when (target.kind) {
            MoveTargetKind.LOOP -> {
                val updated = PointListEditor.reposition(loopWaypoints, target.index, wx, wy)
                loopWaypoints.clear()
                loopWaypoints.addAll(updated)
                slamMapView.setLoopWaypoints(loopWaypoints, -1)
                label = loopWaypoints.getOrNull(target.index)?.name ?: "point"
            }
            MoveTargetKind.SPEAKING_PATH -> {
                val updated = PointListEditor.reposition(speakingPathPoints, target.index, wx, wy)
                speakingPathPoints.clear()
                speakingPathPoints.addAll(updated)
                slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                label = speakingPathPoints.getOrNull(target.index)?.name ?: "path point"
            }
            MoveTargetKind.SPEAKING_INFO -> {
                val updated = PointListEditor.repositionInfo(speakingInfoPoints, target.index, wx, wy)
                speakingInfoPoints.clear()
                speakingInfoPoints.addAll(updated)
                slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                label = speakingInfoPoints.getOrNull(target.index)?.name ?: "info point"
            }
        }
        clearPendingMove()
        tvStatus.text = String.format(Locale.US, "Moved %s to (%.2f, %.2f) — tap Save to keep", label, wx, wy)
    }

    private fun showLoopPointsDialog() {
        if (isLoopRunning()) {
            Toast.makeText(this, "Stop the active loop before editing points.", Toast.LENGTH_SHORT).show()
            return
        }
        if (loopWaypoints.isEmpty()) {
            Toast.makeText(this, "No loop points yet.", Toast.LENGTH_SHORT).show()
            return
        }
        val labels = loopWaypoints.mapIndexed { i, pt ->
            String.format(Locale.US, "%d. %s (%.2f, %.2f)", i + 1, pt.name, pt.x, pt.y)
        }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle("Loop Points (${loopWaypoints.size})")
            .setItems(labels) { _, idx -> showLoopPointActionsDialog(idx) }
            .setNegativeButton("Close", null)
            .show()
    }

    private fun showLoopPointActionsDialog(idx: Int) {
        val pt = loopWaypoints.getOrNull(idx) ?: return
        val actions = mutableListOf("Move on Map")
        if (idx > 0) actions.add("Move Up")
        if (idx < loopWaypoints.lastIndex) actions.add("Move Down")
        actions.add("Delete")
        AlertDialog.Builder(this)
            .setTitle("${idx + 1}. ${pt.name}")
            .setItems(actions.toTypedArray()) { _, which ->
                when (actions[which]) {
                    "Move on Map" -> startPendingMove(MoveTargetKind.LOOP, idx, pt.name)
                    "Move Up" -> {
                        val updated = PointListEditor.movePosition(loopWaypoints, idx, idx - 1, "W")
                        loopWaypoints.clear()
                        loopWaypoints.addAll(updated)
                        slamMapView.setLoopWaypoints(loopWaypoints, -1)
                        updateLoopButtonUi()
                        showLoopPointsDialog()
                    }
                    "Move Down" -> {
                        val updated = PointListEditor.movePosition(loopWaypoints, idx, idx + 1, "W")
                        loopWaypoints.clear()
                        loopWaypoints.addAll(updated)
                        slamMapView.setLoopWaypoints(loopWaypoints, -1)
                        updateLoopButtonUi()
                        showLoopPointsDialog()
                    }
                    "Delete" -> {
                        clearPendingMove()
                        val updated = PointListEditor.deleteAndRenumberPositions(loopWaypoints, idx, "W")
                        loopWaypoints.clear()
                        loopWaypoints.addAll(updated)
                        slamMapView.setLoopWaypoints(loopWaypoints, -1)
                        updateLoopButtonUi()
                        tvStatus.text = "Deleted loop point • ${loopWaypoints.size} remaining (tap Save to keep)"
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showSpeakingPointsDialog() {
        if (isSpeakingRunning()) {
            Toast.makeText(this, "Stop the speaking tour before editing points.", Toast.LENGTH_SHORT).show()
            return
        }
        if (speakingPathPoints.isEmpty() && speakingInfoPoints.isEmpty()) {
            Toast.makeText(this, "No speaking tour points yet.", Toast.LENGTH_SHORT).show()
            return
        }
        val labels = mutableListOf<String>()
        val entries = mutableListOf<Pair<MoveTargetKind, Int>>()
        speakingPathPoints.forEachIndexed { i, pt ->
            labels.add(String.format(Locale.US, "[Path %d] %s (%.2f, %.2f)", i + 1, pt.name, pt.x, pt.y))
            entries.add(MoveTargetKind.SPEAKING_PATH to i)
        }
        speakingInfoPoints.forEachIndexed { i, ip ->
            labels.add(String.format(Locale.US, "[Info %d] %s (%.2f, %.2f)", i + 1, ip.name, ip.x, ip.y))
            entries.add(MoveTargetKind.SPEAKING_INFO to i)
        }
        AlertDialog.Builder(this)
            .setTitle("Speaking Tour Points")
            .setItems(labels.toTypedArray()) { _, which ->
                val (kind, idx) = entries[which]
                if (kind == MoveTargetKind.SPEAKING_PATH) {
                    showSpeakingPathActionsDialog(idx)
                } else {
                    showSpeakingInfoActionsDialog(idx)
                }
            }
            .setNegativeButton("Close", null)
            .show()
    }

    private fun showSpeakingPathActionsDialog(idx: Int) {
        val pt = speakingPathPoints.getOrNull(idx) ?: return
        val actions = mutableListOf("Move on Map")
        if (idx > 0) actions.add("Move Up")
        if (idx < speakingPathPoints.lastIndex) actions.add("Move Down")
        actions.add("Delete")
        AlertDialog.Builder(this)
            .setTitle("Path ${idx + 1}: ${pt.name}")
            .setItems(actions.toTypedArray()) { _, which ->
                when (actions[which]) {
                    "Move on Map" -> startPendingMove(MoveTargetKind.SPEAKING_PATH, idx, pt.name)
                    "Move Up" -> {
                        val updated = PointListEditor.movePosition(speakingPathPoints, idx, idx - 1, "P")
                        speakingPathPoints.clear()
                        speakingPathPoints.addAll(updated)
                        slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                        updateSpeakingButtonUi()
                        showSpeakingPointsDialog()
                    }
                    "Move Down" -> {
                        val updated = PointListEditor.movePosition(speakingPathPoints, idx, idx + 1, "P")
                        speakingPathPoints.clear()
                        speakingPathPoints.addAll(updated)
                        slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                        updateSpeakingButtonUi()
                        showSpeakingPointsDialog()
                    }
                    "Delete" -> {
                        clearPendingMove()
                        val updated = PointListEditor.deleteAndRenumberPositions(speakingPathPoints, idx, "P")
                        speakingPathPoints.clear()
                        speakingPathPoints.addAll(updated)
                        slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                        updateSpeakingButtonUi()
                        tvStatus.text = "Deleted path point • ${speakingPathPoints.size} path left (tap Save to keep)"
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showSpeakingInfoActionsDialog(idx: Int) {
        val ip = speakingInfoPoints.getOrNull(idx) ?: return
        val actions = mutableListOf("Move on Map", "Edit Label / Speech")
        if (idx > 0) actions.add("Move Up")
        if (idx < speakingInfoPoints.lastIndex) actions.add("Move Down")
        actions.add("Delete")
        AlertDialog.Builder(this)
            .setTitle("Info ${idx + 1}: ${ip.name}")
            .setItems(actions.toTypedArray()) { _, which ->
                when (actions[which]) {
                    "Move on Map" -> startPendingMove(MoveTargetKind.SPEAKING_INFO, idx, ip.name)
                    "Edit Label / Speech" -> showEditSpeakingInfoPointDialog(idx)
                    "Move Up" -> {
                        val updated = PointListEditor.moveInfoPoint(speakingInfoPoints, idx, idx - 1, "I")
                        speakingInfoPoints.clear()
                        speakingInfoPoints.addAll(updated)
                        slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                        showSpeakingPointsDialog()
                    }
                    "Move Down" -> {
                        val updated = PointListEditor.moveInfoPoint(speakingInfoPoints, idx, idx + 1, "I")
                        speakingInfoPoints.clear()
                        speakingInfoPoints.addAll(updated)
                        slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                        showSpeakingPointsDialog()
                    }
                    "Delete" -> {
                        clearPendingMove()
                        val updated = PointListEditor.deleteAndRenumberInfoPoints(speakingInfoPoints, idx, "I")
                        speakingInfoPoints.clear()
                        speakingInfoPoints.addAll(updated)
                        slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                        updateSpeakingButtonUi()
                        tvStatus.text = "Deleted info point • ${speakingInfoPoints.size} info left (tap Save to keep)"
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showEditSpeakingInfoPointDialog(idx: Int) {
        val ip = speakingInfoPoints.getOrNull(idx) ?: return
        val padPx = (16 * resources.displayMetrics.density).toInt()
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padPx, padPx / 2, padPx, 0)
        }
        val labelInput = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT
            hint = "Info label"
            setText(ip.name)
        }
        val speechInput = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            hint = "What should the robot say?"
            minLines = 2
            setText(ip.speechText)
        }
        container.addView(labelInput)
        container.addView(speechInput)

        AlertDialog.Builder(this)
            .setTitle("Edit Info Point")
            .setView(container)
            .setPositiveButton("Update") { _, _ ->
                val label = labelInput.text?.toString()?.trim().orEmpty().ifEmpty { ip.name }
                val speech = speechInput.text?.toString()?.trim().orEmpty()
                if (speech.isEmpty()) {
                    Toast.makeText(this, "Speech text cannot be empty", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                speakingInfoPoints[idx] = ip.copy(name = label, speechText = speech)
                slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                tvStatus.text = "Updated info point '$label' (tap Save to keep)"
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun isLoopRunning(): Boolean =
        (isBackendLoopRunning && backendRunningMode != "speaking") || waypointLoopJob?.isActive == true

    private fun isSpeakingRunning(): Boolean =
        isBackendLoopRunning && backendRunningMode == "speaking"

    private fun showAddSpeakingInfoPointDialog(
        wx: Double,
        wy: Double,
        defaultLabel: String,
        defaultSpeech: String = ""
    ) {
        val padPx = (16 * resources.displayMetrics.density).toInt()
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padPx, padPx / 2, padPx, 0)
        }
        val labelInput = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT
            hint = "Info label (e.g. Booth 1)"
            setText(defaultLabel)
            selectAll()
        }
        val speechInput = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            hint = "What should the robot say near here?"
            minLines = 2
            setText(defaultSpeech)
        }
        container.addView(labelInput)
        container.addView(speechInput)

        AlertDialog.Builder(this)
            .setTitle("Add Speaking Info Point")
            .setMessage(String.format(Locale.US, "At (%.2f, %.2f):", wx, wy))
            .setView(container)
            .setPositiveButton("Add") { _, _ ->
                val label = labelInput.text?.toString()?.trim().orEmpty().ifEmpty { defaultLabel }
                val speech = speechInput.text?.toString()?.trim().orEmpty()
                if (speech.isEmpty()) {
                    Toast.makeText(this, "Speech text cannot be empty", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                val infoPt = SpeakingInfoPoint(
                    name = label,
                    x = wx,
                    y = wy,
                    speechText = speech
                )
                speakingInfoPoints.add(infoPt)
                slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                updateSpeakingButtonUi()
                tvStatus.text = String.format(
                    Locale.US,
                    "Added info #%d (%s) • %d path, %d info",
                    speakingInfoPoints.size,
                    infoPt.name,
                    speakingPathPoints.size,
                    speakingInfoPoints.size
                )
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun addSpeakingPathPoint(pathPt: ReemanSavedPosition) {
        speakingPathPoints.add(pathPt)
        slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
        updateSpeakingButtonUi()
        tvStatus.text = String.format(
            Locale.US,
            "Added path #%d (%s) • %d path, %d info",
            speakingPathPoints.size,
            pathPt.name,
            speakingPathPoints.size,
            speakingInfoPoints.size
        )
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
        val running = isLoopRunning()
        btnLoopToggle.text = if (running) {
            "■ Stop Loop"
        } else {
            "▶ Loop (${loopWaypoints.size})"
        }
        btnLoopToggle.backgroundTintList = android.content.res.ColorStateList.valueOf(
            android.graphics.Color.parseColor(if (running) "#DC2626" else "#0F766E")
        )
    }

    private fun updateSpeakingButtonUi() {
        val running = isSpeakingRunning()
        btnSpeakingToggle.text = if (running) {
            "■ Stop"
        } else {
            "▶ Speak (${speakingPathPoints.size})"
        }
        btnSpeakingToggle.backgroundTintList = android.content.res.ColorStateList.valueOf(
            android.graphics.Color.parseColor(if (running) "#DC2626" else "#D97706")
        )
    }

    private fun startSpeakingTour() {
        if (speakingPathPoints.size < 2) {
            Toast.makeText(
                this,
                "Add at least 2 path points (+ Path Pt) to start speaking tour.",
                Toast.LENGTH_SHORT
            ).show()
            return
        }
        if (isBuildMode) {
            Toast.makeText(this, "Switch to Navi Mode before starting the speaking tour.", Toast.LENGTH_SHORT).show()
            return
        }

        waypointLoopJob?.cancel()
        val pathSnapshot = speakingPathPoints.toList()
        val infoSnapshot = speakingInfoPoints.toList()
        tvStatus.text = "Starting speaking tour (${pathSnapshot.size} path, ${infoSnapshot.size} info)..."
        lifecycleScope.launch {
            val res = robotController.startSpeakingTour(pathSnapshot, infoSnapshot)
            if (res.isSuccess) {
                isBackendLoopRunning = true
                backendRunningMode = "speaking"
                updateSpeakingButtonUi()
                updateLoopButtonUi()
                slamMapView.setSpeakingTourOverlays(pathSnapshot, infoSnapshot, activePathIndex = 0)
                tvStatus.text = "Speaking tour running (${pathSnapshot.size} path, ${infoSnapshot.size} info)"
            } else {
                val err = res.exceptionOrNull()?.message ?: "unreachable"
                tvStatus.text = "Start speaking tour failed: $err"
                Toast.makeText(
                    this@SlamMapActivity,
                    "Start speaking tour failed: $err",
                    Toast.LENGTH_SHORT
                ).show()
            }
        }
    }

    private fun stopSpeakingTour(cancelRobotNav: Boolean) {
        if (backendRunningMode == "speaking") {
            isBackendLoopRunning = false
            backendRunningMode = ""
        }
        slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
        slamMapView.setPendingTarget(null, null)
        updateSpeakingButtonUi()
        if (cancelRobotNav) {
            tvStatus.text = "Speaking tour stopped"
            lifecycleScope.launch {
                withContext(NonCancellable) {
                    robotController.stopReemanLoop()
                    robotController.cancelReemanNavigation()
                    robotController.stop()
                }
            }
        }
    }

    private fun startWaypointLoop() {
        if (loopWaypoints.size < 2) {
            Toast.makeText(this, "Add at least 2 loop points (+ Loop Pt) to start repeating.", Toast.LENGTH_SHORT).show()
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
                backendRunningMode = "loop"
                updateLoopButtonUi()
                updateSpeakingButtonUi()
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
        if (backendRunningMode != "speaking") {
            isBackendLoopRunning = false
            backendRunningMode = ""
        }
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

    private fun promptForSaveName(title: String, initialText: String = "", onSave: (String) -> Unit) {
        val input = EditText(this).apply {
            hint = "e.g. Morning Patrol"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS
            if (initialText.isNotEmpty()) {
                setText(initialText)
                selectAll()
            }
        }
        AlertDialog.Builder(this)
            .setTitle(title)
            .setView(input)
            .setPositiveButton("Save") { _, _ ->
                val name = input.text?.toString()?.trim().orEmpty()
                if (name.isEmpty()) {
                    Toast.makeText(this, "Save point name cannot be empty", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                onSave(name)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun handleLoopSaveClick() {
        val snapshot = loopWaypoints.toList()
        if (snapshot.isEmpty()) {
            Toast.makeText(this, "Add at least 1 loop point before saving.", Toast.LENGTH_SHORT).show()
            return
        }
        val currentId = activeLoopSaveId
        val currentName = activeLoopSaveName
        if (!currentId.isNullOrBlank() && !currentName.isNullOrBlank()) {
            AlertDialog.Builder(this)
                .setTitle("Save Loop Points")
                .setItems(arrayOf("Update \"$currentName\"", "Save as New...")) { _, which ->
                    if (which == 0) {
                        performLoopSave(currentName, snapshot, currentId)
                    } else {
                        promptForSaveName("Save Loop As", currentName) { newName ->
                            performLoopSave(newName, snapshot, null)
                        }
                    }
                }
                .setNegativeButton("Cancel", null)
                .show()
        } else {
            promptForSaveName("Save Loop Points") { name ->
                performLoopSave(name, snapshot, null)
            }
        }
    }

    private fun performLoopSave(name: String, snapshot: List<ReemanSavedPosition>, saveId: String?) {
        tvStatus.text = "Saving loop \"$name\" (${snapshot.size} pts)..."
        lifecycleScope.launch {
            val res = robotController.saveLoopSavePoint(name, snapshot, saveId)
            val saved = res.getOrNull()
            if (saved != null) {
                activeLoopSaveId = saved.id
                activeLoopSaveName = saved.name
                robotController.saveLoopPath(snapshot)
                tvStatus.text = "Saved loop \"${saved.name}\" (${saved.points.size} pts)"
                Toast.makeText(this@SlamMapActivity, "Saved \"${saved.name}\"", Toast.LENGTH_SHORT).show()
            } else {
                val err = res.exceptionOrNull()?.message ?: "unreachable"
                tvStatus.text = "Save loop failed: $err"
                Toast.makeText(this@SlamMapActivity, "Save loop failed: $err", Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun showLoopSavesDialog() {
        tvStatus.text = "Loading loop saves..."
        lifecycleScope.launch {
            val res = robotController.fetchLoopSavePoints()
            val saves = res.getOrNull()
            if (saves == null) {
                val err = res.exceptionOrNull()?.message ?: "backend unreachable"
                tvStatus.text = "Load saves failed: $err"
                Toast.makeText(this@SlamMapActivity, "Failed to load saves: $err", Toast.LENGTH_SHORT).show()
                return@launch
            }
            if (saves.isEmpty()) {
                tvStatus.text = "No saved loop points yet"
                Toast.makeText(this@SlamMapActivity, "No saved loop points yet", Toast.LENGTH_SHORT).show()
                return@launch
            }
            val labels = saves.map { s ->
                val activeTag = if (s.id == activeLoopSaveId) "  [LOADED]" else ""
                "${s.name}$activeTag — ${s.points.size} pts"
            }.toTypedArray()
            AlertDialog.Builder(this@SlamMapActivity)
                .setTitle("Loop Save Points (${saves.size})")
                .setItems(labels) { _, idx -> showLoopSaveActionsDialog(saves[idx]) }
                .setNegativeButton("Close", null)
                .show()
        }
    }

    private fun showLoopSaveActionsDialog(save: LoopSavePoint) {
        AlertDialog.Builder(this)
            .setTitle(save.name)
            .setItems(arrayOf("Load", "Rename", "Delete")) { _, which ->
                when (which) {
                    0 -> {
                        loopEpoch++
                        clearPendingMove()
                        val wasRunning = isLoopRunning()
                        stopWaypointLoop(cancelRobotNav = wasRunning)
                        loopWaypoints.clear()
                        loopWaypoints.addAll(save.points)
                        activeLoopSaveId = save.id
                        activeLoopSaveName = save.name
                        slamMapView.setLoopWaypoints(loopWaypoints, -1)
                        updateLoopButtonUi()
                        tvStatus.text = "Loaded loop \"${save.name}\" (${save.points.size} pts)"
                        lifecycleScope.launch {
                            robotController.saveLoopPath(save.points)
                        }
                    }
                    1 -> {
                        promptForSaveName("Rename Loop Save", save.name) { newName ->
                            lifecycleScope.launch {
                                val res = robotController.renameLoopSavePoint(save.id, newName)
                                if (res.isSuccess) {
                                    if (activeLoopSaveId == save.id) activeLoopSaveName = newName
                                    tvStatus.text = "Renamed loop save to \"$newName\""
                                    Toast.makeText(this@SlamMapActivity, "Renamed to \"$newName\"", Toast.LENGTH_SHORT).show()
                                } else {
                                    val err = res.exceptionOrNull()?.message ?: "failed"
                                    tvStatus.text = "Rename failed: $err"
                                }
                            }
                        }
                    }
                    2 -> {
                        AlertDialog.Builder(this)
                            .setTitle("Delete \"${save.name}\"?")
                            .setMessage("This removes this saved loop point from the server.")
                            .setPositiveButton("Delete") { _, _ ->
                                lifecycleScope.launch {
                                    val res = robotController.deleteLoopSavePoint(save.id)
                                    if (res.isSuccess) {
                                        if (activeLoopSaveId == save.id) {
                                            activeLoopSaveId = null
                                            activeLoopSaveName = null
                                        }
                                        tvStatus.text = "Deleted loop save \"${save.name}\""
                                        Toast.makeText(this@SlamMapActivity, "Save deleted", Toast.LENGTH_SHORT).show()
                                    } else {
                                        val err = res.exceptionOrNull()?.message ?: "failed"
                                        tvStatus.text = "Delete failed: $err"
                                    }
                                }
                            }
                            .setNegativeButton("Cancel", null)
                            .show()
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun handleSpeakingSaveClick() {
        val pathSnapshot = speakingPathPoints.toList()
        val infoSnapshot = speakingInfoPoints.toList()
        if (pathSnapshot.isEmpty() && infoSnapshot.isEmpty()) {
            Toast.makeText(this, "Add at least 1 path or info point before saving.", Toast.LENGTH_SHORT).show()
            return
        }
        val currentId = activeSpeakingSaveId
        val currentName = activeSpeakingSaveName
        if (!currentId.isNullOrBlank() && !currentName.isNullOrBlank()) {
            AlertDialog.Builder(this)
                .setTitle("Save Speaking Tour")
                .setItems(arrayOf("Update \"$currentName\"", "Save as New...")) { _, which ->
                    if (which == 0) {
                        performSpeakingSave(currentName, pathSnapshot, infoSnapshot, currentId)
                    } else {
                        promptForSaveName("Save Speaking Tour As", currentName) { newName ->
                            performSpeakingSave(newName, pathSnapshot, infoSnapshot, null)
                        }
                    }
                }
                .setNegativeButton("Cancel", null)
                .show()
        } else {
            promptForSaveName("Save Speaking Tour") { name ->
                performSpeakingSave(name, pathSnapshot, infoSnapshot, null)
            }
        }
    }

    private fun performSpeakingSave(
        name: String,
        pathSnapshot: List<ReemanSavedPosition>,
        infoSnapshot: List<SpeakingInfoPoint>,
        saveId: String?
    ) {
        tvStatus.text = "Saving speaking tour \"$name\"..."
        lifecycleScope.launch {
            val res = robotController.saveSpeakingSavePoint(name, pathSnapshot, infoSnapshot, saveId)
            val saved = res.getOrNull()
            if (saved != null) {
                activeSpeakingSaveId = saved.id
                activeSpeakingSaveName = saved.name
                robotController.saveSpeakingTour(pathSnapshot, infoSnapshot)
                tvStatus.text = "Saved tour \"${saved.name}\" (${saved.pathPoints.size} path, ${saved.infoPoints.size} info)"
                Toast.makeText(this@SlamMapActivity, "Saved \"${saved.name}\"", Toast.LENGTH_SHORT).show()
            } else {
                val err = res.exceptionOrNull()?.message ?: "unreachable"
                tvStatus.text = "Save tour failed: $err"
                Toast.makeText(this@SlamMapActivity, "Save tour failed: $err", Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun showSpeakingSavesDialog() {
        tvStatus.text = "Loading speaking tour saves..."
        lifecycleScope.launch {
            val res = robotController.fetchSpeakingSavePoints()
            val saves = res.getOrNull()
            if (saves == null) {
                val err = res.exceptionOrNull()?.message ?: "backend unreachable"
                tvStatus.text = "Load saves failed: $err"
                Toast.makeText(this@SlamMapActivity, "Failed to load saves: $err", Toast.LENGTH_SHORT).show()
                return@launch
            }
            if (saves.isEmpty()) {
                tvStatus.text = "No saved speaking tours yet"
                Toast.makeText(this@SlamMapActivity, "No saved speaking tours yet", Toast.LENGTH_SHORT).show()
                return@launch
            }
            val labels = saves.map { s ->
                val activeTag = if (s.id == activeSpeakingSaveId) "  [LOADED]" else ""
                "${s.name}$activeTag — ${s.pathPoints.size} path, ${s.infoPoints.size} info"
            }.toTypedArray()
            AlertDialog.Builder(this@SlamMapActivity)
                .setTitle("Speaking Tour Saves (${saves.size})")
                .setItems(labels) { _, idx -> showSpeakingSaveActionsDialog(saves[idx]) }
                .setNegativeButton("Close", null)
                .show()
        }
    }

    private fun showSpeakingSaveActionsDialog(save: SpeakingTourSavePoint) {
        AlertDialog.Builder(this)
            .setTitle(save.name)
            .setItems(arrayOf("Load", "Rename", "Delete")) { _, which ->
                when (which) {
                    0 -> {
                        speakingEpoch++
                        clearPendingMove()
                        val wasRunning = isSpeakingRunning()
                        stopSpeakingTour(cancelRobotNav = false)
                        speakingPathPoints.clear()
                        speakingInfoPoints.clear()
                        speakingPathPoints.addAll(save.pathPoints)
                        speakingInfoPoints.addAll(save.infoPoints)
                        activeSpeakingSaveId = save.id
                        activeSpeakingSaveName = save.name
                        slamMapView.setSpeakingTourOverlays(speakingPathPoints, speakingInfoPoints, -1)
                        updateSpeakingButtonUi()
                        tvStatus.text = "Loaded tour \"${save.name}\" (${save.pathPoints.size} path, ${save.infoPoints.size} info)"
                        lifecycleScope.launch {
                            if (wasRunning) {
                                withContext(NonCancellable) {
                                    robotController.stopReemanLoop()
                                    robotController.cancelReemanNavigation()
                                    robotController.stop()
                                }
                            }
                            robotController.saveSpeakingTour(save.pathPoints, save.infoPoints)
                        }
                    }
                    1 -> {
                        promptForSaveName("Rename Speaking Save", save.name) { newName ->
                            lifecycleScope.launch {
                                val res = robotController.renameSpeakingSavePoint(save.id, newName)
                                if (res.isSuccess) {
                                    if (activeSpeakingSaveId == save.id) activeSpeakingSaveName = newName
                                    tvStatus.text = "Renamed speaking save to \"$newName\""
                                    Toast.makeText(this@SlamMapActivity, "Renamed to \"$newName\"", Toast.LENGTH_SHORT).show()
                                } else {
                                    val err = res.exceptionOrNull()?.message ?: "failed"
                                    tvStatus.text = "Rename failed: $err"
                                }
                            }
                        }
                    }
                    2 -> {
                        AlertDialog.Builder(this)
                            .setTitle("Delete \"${save.name}\"?")
                            .setMessage("This removes this saved speaking tour from the server.")
                            .setPositiveButton("Delete") { _, _ ->
                                lifecycleScope.launch {
                                    val res = robotController.deleteSpeakingSavePoint(save.id)
                                    if (res.isSuccess) {
                                        if (activeSpeakingSaveId == save.id) {
                                            activeSpeakingSaveId = null
                                            activeSpeakingSaveName = null
                                        }
                                        tvStatus.text = "Deleted speaking save \"${save.name}\""
                                        Toast.makeText(this@SlamMapActivity, "Save deleted", Toast.LENGTH_SHORT).show()
                                    } else {
                                        val err = res.exceptionOrNull()?.message ?: "failed"
                                        tvStatus.text = "Delete failed: $err"
                                    }
                                }
                            }
                            .setNegativeButton("Cancel", null)
                            .show()
                    }
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun triggerEmergencyStop() {
        loopEpoch++
        speakingEpoch++
        stopWaypointLoop(cancelRobotNav = false)
        stopSpeakingTour(cancelRobotNav = false)
        isBackendLoopRunning = false
        backendRunningMode = ""
        updateLoopButtonUi()
        updateSpeakingButtonUi()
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
