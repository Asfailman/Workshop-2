package com.example.aiguidance_bot.telemetry

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

data class AdminTelemetrySnapshot(
    val backendOnline: Boolean = false,
    val bridgeOnline: Boolean = false,
    val robotMode: String = "unknown",
    val patrolState: String = "IDLE",
    val activePatrolName: String? = null,
    val lapsCompleted: Int = 0,
    val currentStepIndex: Int = 0,
    val totalSteps: Int = 0,
    val obstacleBlocked: Boolean = false,
    val obstacleAvoiding: Boolean = false,
    val obstacleDistanceCm: Double? = null,
    val isRecording: Boolean = false,
    val recordingName: String? = null,
    val recordingCommandCount: Int = 0,
    val lastError: String? = null
)

data class SavedPatrolSummary(
    val name: String,
    val commandCount: Int,
    val totalDistanceM: Double
)

object AdminRobotJsonParser {

    fun parseTelemetry(
        robotStatusJson: String?,
        patrolStatusJson: String?
    ): AdminTelemetrySnapshot {
        var backendOnline = false
        var bridgeOnline = false
        var robotMode = "unknown"

        if (!robotStatusJson.isNullOrBlank()) {
            val statusObj = JSONObject(robotStatusJson)
            backendOnline = true
            robotMode = statusObj.optString("mode", "unknown")
            val bridgeObj = statusObj.optJSONObject("bridge")
            bridgeOnline = bridgeObj?.optBoolean("reachable", false) == true
        }

        if (patrolStatusJson.isNullOrBlank()) {
            return AdminTelemetrySnapshot(
                backendOnline = backendOnline,
                bridgeOnline = bridgeOnline,
                robotMode = robotMode
            )
        }

        val patrolObj = JSONObject(patrolStatusJson)
        backendOnline = true
        if (robotMode == "unknown") {
            robotMode = patrolObj.optString("mode", "unknown")
        }

        val obstacleObj = patrolObj.optJSONObject("obstacle")
        val recordingObj = patrolObj.optJSONObject("recording")

        val distanceCm = if (obstacleObj != null && !obstacleObj.isNull("distance_cm")) {
            obstacleObj.optDouble("distance_cm")
        } else {
            null
        }

        return AdminTelemetrySnapshot(
            backendOnline = backendOnline,
            bridgeOnline = bridgeOnline,
            robotMode = robotMode,
            patrolState = patrolObj.optString("state", "IDLE"),
            activePatrolName = patrolObj.optString("active_patrol_name", "").ifBlank { null },
            lapsCompleted = patrolObj.optInt("laps_completed", 0),
            currentStepIndex = patrolObj.optInt("current_step_index", 0),
            totalSteps = patrolObj.optInt("total_steps", 0),
            obstacleBlocked = obstacleObj?.optBoolean("blocked", false) == true,
            obstacleAvoiding = obstacleObj?.optBoolean("avoiding", false) == true,
            obstacleDistanceCm = distanceCm,
            isRecording = recordingObj?.optBoolean("recording", false) == true,
            recordingName = recordingObj?.optString("name", "")?.ifBlank { null },
            recordingCommandCount = recordingObj?.optInt("command_count", 0) ?: 0,
            lastError = patrolObj.optString("last_error", "").ifBlank { null }
        )
    }

    fun parsePatrolList(patrolListJson: String): List<SavedPatrolSummary> {
        val root = JSONObject(patrolListJson)
        val arr = root.optJSONArray("patrols") ?: return emptyList()
        val result = mutableListOf<SavedPatrolSummary>()
        for (i in 0 until arr.length()) {
            val item = arr.optJSONObject(i) ?: continue
            val name = item.optString("name", "").trim()
            if (name.isEmpty()) continue
            result.add(
                SavedPatrolSummary(
                    name = name,
                    commandCount = item.optInt("command_count", 0),
                    totalDistanceM = item.optDouble("total_distance_m", 0.0)
                )
            )
        }
        return result
    }
}

/**
 * HTTP client for the FastAPI robot telemetry, E-Stop, teleop recording, and patrol endpoints.
 */
class AdminRobotApiClient(
    private val baseUrlProvider: () -> String,
    private val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(3, TimeUnit.SECONDS)
        .writeTimeout(4, TimeUnit.SECONDS)
        .readTimeout(5, TimeUnit.SECONDS)
        .callTimeout(6, TimeUnit.SECONDS)
        .build()
) {

    private fun normalizedBaseUrl(): String {
        return baseUrlProvider().trim().trimEnd('/')
    }

    private fun endpoint(path: String): String {
        val base = normalizedBaseUrl()
        if (base.isEmpty()) throw IllegalStateException("Backend URL is not configured.")
        return "$base/api/v1/robot$path"
    }

    private fun getJson(path: String): String {
        val request = Request.Builder()
            .url(endpoint(path))
            .addHeader("ngrok-skip-browser-warning", "true")
            .get()
            .build()
        client.newCall(request).execute().use { response ->
            val body = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw IOException("HTTP ${response.code}: $body")
            }
            return body
        }
    }

    private fun postJson(path: String, payload: JSONObject = JSONObject()): String {
        val body = payload.toString().toRequestBody("application/json; charset=utf-8".toMediaType())
        val request = Request.Builder()
            .url(endpoint(path))
            .addHeader("ngrok-skip-browser-warning", "true")
            .post(body)
            .build()
        client.newCall(request).execute().use { response ->
            val respBody = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw IOException("HTTP ${response.code}: $respBody")
            }
            return respBody
        }
    }

    suspend fun fetchTelemetry(): AdminTelemetrySnapshot = withContext(Dispatchers.IO) {
        if (normalizedBaseUrl().isEmpty()) {
            return@withContext AdminTelemetrySnapshot()
        }
        val statusJson = runCatching { getJson("/status") }.getOrNull()
        val patrolJson = runCatching { getJson("/patrol/status") }.getOrNull()
        runCatching {
            AdminRobotJsonParser.parseTelemetry(statusJson, patrolJson)
        }.getOrElse {
            AdminTelemetrySnapshot(lastError = it.message)
        }
    }

    suspend fun listPatrols(): Result<List<SavedPatrolSummary>> = withContext(Dispatchers.IO) {
        runCatching {
            val raw = getJson("/patrol/list")
            AdminRobotJsonParser.parsePatrolList(raw)
        }
    }

    suspend fun sendTeleop(
        command: String,
        amount: Int,
        speed: Int = DamanRobotController.DEFAULT_SPEED
    ): Result<Boolean> = withContext(Dispatchers.IO) {
        runCatching {
            val payload = JSONObject().apply {
                put("command", command)
                put("amount", amount)
                put("speed", speed)
            }
            val raw = postJson("/teleop", payload)
            val root = JSONObject(raw)
            val dispatch = root.optJSONObject("dispatch")
            val dispatchStatus = dispatch?.optString("status", "")
            if (dispatchStatus == "error" || dispatchStatus == "unreachable") {
                throw IOException(dispatch.optString("error", "Robot bridge unreachable"))
            }
            val recording = root.optJSONObject("recording")
            recording?.optBoolean("recording", false) == true
        }
    }

    suspend fun emergencyStop(): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            postJson("/stop")
            Unit
        }
    }

    suspend fun startRecording(name: String): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            val payload = JSONObject().apply { put("name", name.trim()) }
            postJson("/patrol/record/start", payload)
            Unit
        }
    }

    suspend fun stopRecording(autoCloseLoop: Boolean = true): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            val payload = JSONObject().apply {
                put("auto_close_loop", autoCloseLoop)
                put("dwell_seconds", 0.5)
                put("speed", DamanRobotController.DEFAULT_SPEED)
            }
            val raw = postJson("/patrol/record/stop", payload)
            val obj = JSONObject(raw)
            val name = obj.optString("name", "patrol")
            val cmdCount = obj.optInt("command_count", 0)
            "$name ($cmdCount steps)"
        }
    }

    suspend fun startPatrol(name: String): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            val payload = JSONObject().apply {
                put("name", name)
                put("step_delay_s", 0.08)
            }
            postJson("/patrol/start", payload)
            Unit
        }
    }

    suspend fun stopPatrol(): Result<Unit> = withContext(Dispatchers.IO) {
        runCatching {
            postJson("/patrol/stop")
            Unit
        }
    }
}
