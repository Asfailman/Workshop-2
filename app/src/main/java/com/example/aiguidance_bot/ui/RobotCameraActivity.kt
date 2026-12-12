package com.example.aiguidance_bot.ui

import android.annotation.SuppressLint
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
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.example.aiguidance_bot.BuildConfig
import com.example.aiguidance_bot.R
import com.example.aiguidance_bot.data.PreferencesHelper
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

    private val robotController by lazy {
        DamanRobotController(
            baseUrlProvider = { PreferencesHelper.getRobotBridgeUrl(this, BuildConfig.ROBOT_BRIDGE_URL) }
        )
    }
    private var holdJob: Job? = null
    private var activeDirection: String? = null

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
            tvControlStatus.text = "Bridge: ${currentBridgeUrl().ifBlank { "Not set" }} • Hold to move"
            setupAdminHoldControls()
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
        val headers = mapOf("ngrok-skip-browser-warning" to "true")
        webView.loadUrl(url, headers)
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

        val bridgeInput: EditText? = if (BuildConfig.IS_ADMIN) {
            val bridgeLabel = TextView(this).apply {
                text = "Robot Bridge Control URL"
                textSize = 13f
                setPadding(0, 24, 0, 0)
            }
            val input = EditText(this).apply {
                hint = "http://192.168.1.50:8088"
                inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
                setText(currentBridgeUrl())
            }
            container.addView(bridgeLabel)
            container.addView(input)
            input
        } else {
            null
        }

        val dialogTitle = if (BuildConfig.IS_ADMIN) "Robot URLs (Camera & Bridge)" else "Robot Camera Stream URL"
        val dialogMessage = if (BuildConfig.IS_ADMIN) {
            "Enter the robot tablet camera URL (port 8090) and robot bridge URL (port 8088). Leave blank to use gradle.properties."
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
        stopHoldMovement()
        webView.stopLoading()
        webView.destroy()
        super.onDestroy()
    }
}
