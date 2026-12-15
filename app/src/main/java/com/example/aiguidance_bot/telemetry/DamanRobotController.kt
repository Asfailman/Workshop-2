package com.example.aiguidance_bot.telemetry

import com.example.aiguidance_bot.BuildConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.coroutineContext
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.roundToInt

data class DamanCommand(
    val command: String,
    val amount: Int,
    val speed: Int = DamanRobotController.DEFAULT_SPEED
)

data class WaypointSegment(
    val nodeId: String,
    val segmentDistanceM: Double,
    val headingDeg: Double
)

data class PatrolMapPoint(
    val label: String,
    val xPct: Double,
    val yPct: Double,
    val floor: Int = 1,
    val locationId: String? = null
)

data class DamanDispatchSummary(
    val success: Boolean,
    val executedCount: Int,
    val totalCommands: Int,
    val message: String
)

/**
 * Pure Kotlin planner converting 3D-map robot_waypoints or closed-loop patrol points
 * [A, B, C, D] -> A into DAMAN-safe base commands within BridgeServer limits
 * (forward/backward: 2..50 cm, left/right: 1..90 deg, speed: 1..600).
 */
object DamanWaypointPlanner {
    const val LINEAR_MIN_CM = 2
    const val LINEAR_MAX_CM = 50
    const val TURN_MIN_DEG = 1
    const val TURN_MAX_DEG = 90
    const val SPEED_MIN = 1
    const val SPEED_MAX = 600
    const val PCT_TO_METERS = 1.45

    fun clampSpeed(speed: Int): Int = speed.coerceIn(SPEED_MIN, SPEED_MAX)

    fun normalizeAngleDeg(angleDeg: Double): Double {
        var wrapped = (angleDeg + 180.0) % 360.0
        if (wrapped < 0.0) wrapped += 360.0
        wrapped -= 180.0
        return if (wrapped == -180.0) 180.0 else wrapped
    }

    fun chunkTurn(deltaDeg: Double, speed: Int = DamanRobotController.DEFAULT_SPEED): List<DamanCommand> {
        val safeSpeed = clampSpeed(speed)
        val rounded = normalizeAngleDeg(deltaDeg).roundToInt()
        if (rounded == 0) return emptyList()

        val cmd = if (rounded > 0) "right" else "left"
        var remaining = abs(rounded)
        val out = mutableListOf<DamanCommand>()
        while (remaining >= TURN_MIN_DEG) {
            val step = min(TURN_MAX_DEG, remaining)
            out.add(DamanCommand(cmd, step, safeSpeed))
            remaining -= step
        }
        return out
    }

    fun chunkForward(distanceM: Double, speed: Int = DamanRobotController.DEFAULT_SPEED): List<DamanCommand> {
        val safeSpeed = clampSpeed(speed)
        val totalCm = (distanceM.coerceAtLeast(0.0) * 100.0).roundToInt()
        if (totalCm < LINEAR_MIN_CM) return emptyList()

        val out = mutableListOf<DamanCommand>()
        var remaining = totalCm
        while (remaining >= LINEAR_MIN_CM) {
            val step = if (remaining > LINEAR_MAX_CM && (remaining - LINEAR_MAX_CM) < LINEAR_MIN_CM) {
                LINEAR_MAX_CM - (LINEAR_MIN_CM - (remaining - LINEAR_MAX_CM))
            } else {
                min(LINEAR_MAX_CM, remaining)
            }
            out.add(DamanCommand("forward", step, safeSpeed))
            remaining -= step
        }
        return out
    }

    fun plan(
        waypoints: List<WaypointSegment>,
        speed: Int = DamanRobotController.DEFAULT_SPEED
    ): List<DamanCommand> {
        val safeSpeed = clampSpeed(speed)
        val commands = mutableListOf<DamanCommand>()
        var currentHeading: Double? = null

        for (wp in waypoints) {
            if (wp.segmentDistanceM <= 0.0) continue
            val prev = currentHeading
            if (prev == null) {
                currentHeading = wp.headingDeg
            } else {
                val delta = normalizeAngleDeg(wp.headingDeg - prev)
                commands.addAll(chunkTurn(delta, safeSpeed))
                currentHeading = wp.headingDeg
            }
            commands.addAll(chunkForward(wp.segmentDistanceM, safeSpeed))
        }

        commands.add(DamanCommand("stop", 0, safeSpeed))
        return commands
    }

    /**
     * Compile ordered map points [A, B, C, D] into a closed patrol loop returning to A
     * and realigning back to [initialHeadingDeg] so continuous laps do not drift angularly.
     */
    fun planClosedLoop(
        points: List<PatrolMapPoint>,
        initialHeadingDeg: Double = 0.0,
        speed: Int = DamanRobotController.DEFAULT_SPEED,
        pctToMeters: Double = PCT_TO_METERS
    ): List<DamanCommand> {
        require(points.size >= 2) { "At least 2 points are required for a patrol loop." }
        val distinctFloors = points.map { it.floor }.toSet()
        require(distinctFloors.size <= 1) {
            "Multi-floor patrol loops ($distinctFloors) are blocked for safety (stairs)."
        }

        val metricPts = points.map { Pair(it.xPct * pctToMeters, it.yPct * pctToMeters) }.toMutableList()
        val first = metricPts.first()
        val last = metricPts.last()
        if (hypot(last.first - first.first, last.second - first.second) > 0.05) {
            metricPts.add(first)
        }

        val safeSpeed = clampSpeed(speed)
        val commands = mutableListOf<DamanCommand>()
        var currentHeading = initialHeadingDeg

        for (i in 1 until metricPts.size) {
            val dx = metricPts[i].first - metricPts[i - 1].first
            val dy = metricPts[i].second - metricPts[i - 1].second
            val segM = hypot(dx, dy)
            if (segM < (LINEAR_MIN_CM / 100.0)) continue

            val targetHeading = Math.toDegrees(atan2(dy, dx))
            val delta = normalizeAngleDeg(targetHeading - currentHeading)
            commands.addAll(chunkTurn(delta, safeSpeed))
            currentHeading = targetHeading
            commands.addAll(chunkForward(segM, safeSpeed))
        }

        val realignDelta = normalizeAngleDeg(initialHeadingDeg - currentHeading)
        commands.addAll(chunkTurn(realignDelta, safeSpeed))
        return commands
    }
}

/**
 * HTTP client targeting either the local Mock DAMAN BridgeServer (simulation mode)
 * or the physical DAMAN BridgeServer on port 8088 (`POST /manual/base`), plus
 * backend patrol loop endpoints (`/api/v1/robot/patrol/...`).
 */
class DamanRobotController(
    private val baseUrlProvider: () -> String,
    private val backendBaseUrlProvider: () -> String = { BuildConfig.WORKSHOP_BACKEND_URL },
    private val defaultSpeed: Int = DEFAULT_SPEED
) {
    constructor(
        baseUrl: String = BuildConfig.ROBOT_BRIDGE_URL,
        backendBaseUrl: String = BuildConfig.WORKSHOP_BACKEND_URL,
        defaultSpeed: Int = DEFAULT_SPEED
    ) : this({ baseUrl }, { backendBaseUrl }, defaultSpeed)
    companion object {
        const val DEFAULT_SPEED = 200
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()
    }

    private val client = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .writeTimeout(10, TimeUnit.SECONDS)
        .readTimeout(25, TimeUnit.SECONDS)
        .callTimeout(30, TimeUnit.SECONDS)
        .build()

    private fun backendRobotUrl(path: String): String {
        val base = backendBaseUrlProvider().trim().trimEnd('/')
        return "$base/api/v1/robot/$path"
    }

    suspend fun sendCommand(command: DamanCommand): Result<String> = withContext(Dispatchers.IO) {
        try {
            val safeAmount = when (command.command) {
                "forward", "backward" -> command.amount.coerceIn(
                    DamanWaypointPlanner.LINEAR_MIN_CM,
                    DamanWaypointPlanner.LINEAR_MAX_CM
                )
                "left", "right" -> command.amount.coerceIn(
                    DamanWaypointPlanner.TURN_MIN_DEG,
                    DamanWaypointPlanner.TURN_MAX_DEG
                )
                else -> 0
            }
            val safeSpeed = DamanWaypointPlanner.clampSpeed(command.speed)

            val baseUrl = baseUrlProvider().trim().trimEnd('/')
            if (isReemanBridgeUrl(baseUrl)) {
                val (vx, vth) = when (command.command) {
                    "forward" -> 0.3 to 0.0
                    "backward" -> -0.3 to 0.0
                    "left" -> 0.0 to 0.5
                    "right" -> 0.0 to -0.5
                    else -> 0.0 to 0.0
                }
                val reemanPayload = JSONObject()
                    .put("vx", vx)
                    .put("vth", vth)
                    .toString()
                val reemanUrl = "$baseUrl/cmd/speed"
                val reemanReq = Request.Builder()
                    .url(reemanUrl)
                    .post(reemanPayload.toRequestBody(JSON_MEDIA_TYPE))
                    .build()
                client.newCall(reemanReq).execute().use { response ->
                    val body = response.body?.string().orEmpty()
                    if (!response.isSuccessful) {
                        return@withContext Result.failure(
                            IOException("Reeman HTTP ${response.code}: $body")
                        )
                    }
                    return@withContext Result.success(body)
                }
            }

            val payload = JSONObject()
                .put("command", command.command)
                .put("amount", safeAmount)
                .put("speed", safeSpeed)
                .toString()

            val targetUrl = "$baseUrl/manual/base"
            val request = Request.Builder()
                .url(targetUrl)
                .post(payload.toRequestBody(JSON_MEDIA_TYPE))
                .build()

            client.newCall(request).execute().use { response ->
                val body = response.body?.string().orEmpty()
                if (!response.isSuccessful) {
                    return@withContext Result.failure(
                        IOException("Bridge HTTP ${response.code}: $body")
                    )
                }
                Result.success(body)
            }
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    suspend fun stop(): Result<String> {
        val res = sendCommand(DamanCommand("stop", 0, defaultSpeed))
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl)) {
            postJsonToUrl("$baseUrl/cmd/cancel_goal", JSONObject())
        }
        return res
    }

    fun isReemanBridgeUrl(baseUrl: String = baseUrlProvider().trim().trimEnd('/')): Boolean {
        return baseUrl.isNotBlank() && !baseUrl.contains(":8088")
    }

    suspend fun returnToCharge(
        point: String = "charging_pile",
        dockType: Int = 0
    ): Result<JSONObject> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl)) {
            val payload = JSONObject()
                .put("type", dockType)
                .put("point", point)
            return postJsonToUrl("$baseUrl/cmd/charge", payload)
        }
        val payload = JSONObject()
            .put("type", dockType)
            .put("point", point)
        return postJsonToUrl(backendRobotUrl("charge"), payload)
    }

    suspend fun fetchReemanPose(): Result<JSONObject> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        return getJsonFromUrl("$baseUrl/reeman/pose")
    }

    suspend fun fetchReemanBatteryStatus(): Result<JSONObject> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        return getJsonFromUrl("$baseUrl/reeman/base_encode")
    }

    suspend fun dispatchSequence(
        commands: List<DamanCommand>,
        stepDelayMs: Long = 60L,
        onProgress: (executed: Int, total: Int, command: DamanCommand) -> Unit = { _, _, _ -> }
    ): DamanDispatchSummary {
        if (commands.isEmpty()) {
            return DamanDispatchSummary(false, 0, 0, "No movement commands to dispatch.")
        }

        var executed = 0
        for ((index, cmd) in commands.withIndex()) {
            val result = sendCommand(cmd)
            if (result.isFailure) {
                val err = result.exceptionOrNull()?.message ?: "Bridge unreachable"
                return DamanDispatchSummary(
                    success = false,
                    executedCount = executed,
                    totalCommands = commands.size,
                    message = "Failed at step ${index + 1}/${commands.size}: $err"
                )
            }
            executed += 1
            onProgress(executed, commands.size, cmd)
            if (stepDelayMs > 0 && index < commands.lastIndex) {
                delay(stepDelayMs)
            }
        }

        return DamanDispatchSummary(
            success = true,
            executedCount = executed,
            totalCommands = commands.size,
            message = "Executed $executed/${commands.size} commands"
        )
    }

    /**
     * Direct client-side fallback continuous loop if the backend patrol runner is unreachable.
     */
    suspend fun runLocalPatrolLoop(
        commands: List<DamanCommand>,
        stepDelayMs: Long = 80L,
        dwellMs: Long = 500L,
        onLapProgress: (lap: Int, step: Int, total: Int, cmd: DamanCommand) -> Unit
    ): Result<Unit> {
        if (commands.isEmpty()) return Result.failure(IllegalArgumentException("No patrol commands."))
        var lap = 1
        while (coroutineContext.isActive) {
            for ((idx, cmd) in commands.withIndex()) {
                if (!coroutineContext.isActive) break
                val res = sendCommand(cmd)
                if (res.isFailure) {
                    stop()
                    return Result.failure(res.exceptionOrNull() ?: IOException("Bridge failed"))
                }
                onLapProgress(lap, idx + 1, commands.size, cmd)
                if (stepDelayMs > 0) delay(stepDelayMs)
            }
            if (dwellMs > 0 && coroutineContext.isActive) delay(dwellMs)
            lap += 1
        }
        stop()
        return Result.success(Unit)
    }

    private suspend fun postJsonToUrl(url: String, jsonBody: JSONObject): Result<JSONObject> =
        withContext(Dispatchers.IO) {
            try {
                val request = Request.Builder()
                    .url(url)
                    .addHeader("ngrok-skip-browser-warning", "true")
                    .post(jsonBody.toString().toRequestBody(JSON_MEDIA_TYPE))
                    .build()

                client.newCall(request).execute().use { response ->
                    val raw = response.body?.string().orEmpty()
                    if (!response.isSuccessful) {
                        return@withContext Result.failure(IOException("HTTP ${response.code}: $raw"))
                    }
                    Result.success(if (raw.isNotBlank()) JSONObject(raw) else JSONObject())
                }
            } catch (e: Exception) {
                Result.failure(e)
            }
        }

    private suspend fun getJsonFromUrl(url: String): Result<JSONObject> =
        withContext(Dispatchers.IO) {
            try {
                val request = Request.Builder()
                    .url(url)
                    .addHeader("ngrok-skip-browser-warning", "true")
                    .get()
                    .build()

                client.newCall(request).execute().use { response ->
                    val raw = response.body?.string().orEmpty()
                    if (!response.isSuccessful) {
                        return@withContext Result.failure(IOException("HTTP ${response.code}: $raw"))
                    }
                    Result.success(if (raw.isNotBlank()) JSONObject(raw) else JSONObject())
                }
            } catch (e: Exception) {
                Result.failure(e)
            }
        }

    private suspend fun postBackendJson(path: String, jsonBody: JSONObject): Result<JSONObject> =
        postJsonToUrl(backendRobotUrl(path), jsonBody)

    private suspend fun getBackendJson(path: String): Result<JSONObject> =
        getJsonFromUrl(backendRobotUrl(path))

    private suspend fun deleteBackendJson(path: String): Result<JSONObject> =
        withContext(Dispatchers.IO) {
            try {
                val request = Request.Builder()
                    .url(backendRobotUrl(path))
                    .addHeader("ngrok-skip-browser-warning", "true")
                    .delete()
                    .build()

                client.newCall(request).execute().use { response ->
                    val raw = response.body?.string().orEmpty()
                    if (!response.isSuccessful) {
                        return@withContext Result.failure(IOException("HTTP ${response.code}: $raw"))
                    }
                    Result.success(if (raw.isNotBlank()) JSONObject(raw) else JSONObject())
                }
            } catch (e: Exception) {
                Result.failure(e)
            }
        }

    private suspend fun postBridgeJson(path: String, jsonBody: JSONObject): Result<JSONObject> {
        val base = baseUrlProvider().trim().trimEnd('/')
        val cleanPath = path.trimStart('/')
        return postJsonToUrl("$base/$cleanPath", jsonBody)
    }

    suspend fun startBackendRecording(name: String): Result<JSONObject> =
        postBackendJson("patrol/record/start", JSONObject().put("name", name))

    suspend fun sendBackendTeleop(command: String, amount: Int, speed: Int = defaultSpeed): Result<JSONObject> =
        postBackendJson(
            "teleop",
            JSONObject()
                .put("command", command)
                .put("amount", amount)
                .put("speed", speed)
        )

    suspend fun stopBackendRecording(autoCloseLoop: Boolean = true): Result<JSONObject> =
        postBackendJson(
            "patrol/record/stop",
            JSONObject().put("auto_close_loop", autoCloseLoop)
        )

    suspend fun startRouteRecording(
        startId: String,
        startName: String,
        endId: String,
        endName: String,
        name: String? = null
    ): Result<JSONObject> {
        val body = JSONObject()
            .put("start_id", startId)
            .put("start_name", startName)
            .put("end_id", endId)
            .put("end_name", endName)
        if (!name.isNullOrBlank()) body.put("name", name)
        return postBackendJson("routes/record/start", body)
    }

    suspend fun recordRouteCommand(
        command: String,
        amount: Int,
        speed: Int = defaultSpeed
    ): Result<JSONObject> =
        postBackendJson(
            "routes/record/command",
            JSONObject()
                .put("command", command)
                .put("amount", amount)
                .put("speed", speed)
        )

    suspend fun stopRouteRecording(generateReverse: Boolean = true): Result<JSONObject> =
        postBackendJson(
            "routes/record/stop",
            JSONObject()
                .put("generate_reverse", generateReverse)
                .put("speed", defaultSpeed)
        )

    suspend fun cancelRouteRecording(): Result<JSONObject> =
        postBackendJson("routes/record/cancel", JSONObject())

    suspend fun listRecordedRoutes(): Result<JSONObject> =
        getBackendJson("routes")

    suspend fun deleteRecordedRoute(name: String): Result<JSONObject> {
        val encoded = java.net.URLEncoder.encode(name, "UTF-8").replace("+", "%20")
        return deleteBackendJson("routes/$encoded")
    }

    suspend fun startGuidance(
        startId: String,
        startName: String,
        destinationId: String,
        destinationName: String,
        autoReturn: Boolean = true
    ): Result<JSONObject> =
        postBackendJson(
            "guidance/start",
            JSONObject()
                .put("start_id", startId)
                .put("start_name", startName)
                .put("destination_id", destinationId)
                .put("destination_name", destinationName)
                .put("auto_return", autoReturn)
                .put("speed", defaultSpeed)
        )

    suspend fun getGuidanceStatus(): Result<JSONObject> =
        getBackendJson("guidance/status")

    suspend fun stopGuidance(): Result<JSONObject> =
        postBackendJson("guidance/stop", JSONObject())

    suspend fun saveBackendPointsPatrol(name: String, points: List<PatrolMapPoint>): Result<JSONObject> {
        val arr = JSONArray()
        points.forEach { pt ->
            arr.put(
                JSONObject()
                    .put("label", pt.label)
                    .put("x_pct", pt.xPct)
                    .put("y_pct", pt.yPct)
                    .put("floor", pt.floor)
                    .apply { if (!pt.locationId.isNullOrBlank()) put("location_id", pt.locationId) }
            )
        }
        return postBackendJson(
            "patrol/save",
            JSONObject()
                .put("name", name)
                .put("points", arr)
        )
    }

    suspend fun startBackendPatrol(name: String, maxLaps: Int? = null): Result<JSONObject> {
        val body = JSONObject().put("name", name)
        if (maxLaps != null) body.put("max_laps", maxLaps)
        return postBackendJson("patrol/start", body)
    }

    suspend fun stopBackendPatrol(): Result<JSONObject> =
        postBackendJson("patrol/stop", JSONObject())

    suspend fun sendBackendGesture(
        gesture: String = "hands_up",
        holdSeconds: Double = 1.5
    ): Result<JSONObject> =
        postBackendJson(
            "gesture",
            JSONObject()
                .put("gesture", gesture)
                .put("hold_seconds", holdSeconds)
        )

    suspend fun summonRobotToUser(
        bearingDeg: Double,
        estimatedDistanceCm: Double,
        stopDistanceCm: Double = 15.0,
        speed: Int = 80,
        stepDelayS: Double = 0.12,
        gesture: String = "hands_up",
        dryRun: Boolean = false
    ): Result<JSONObject> {
        val safeSpeed = DamanWaypointPlanner.clampSpeed(speed)
        val body = JSONObject()
            .put("bearing_deg", bearingDeg)
            .put("estimated_distance_cm", estimatedDistanceCm)
            .put("stop_distance_cm", stopDistanceCm)
            .put("speed", safeSpeed)
            .put("step_delay_s", stepDelayS)
            .put("gesture", gesture)
            .put("dry_run", dryRun)
        val backendRes = postBackendJson("summon", body)
        if (backendRes.isSuccess) return backendRes
        return postBridgeJson("sim/summon", body)
    }

    suspend fun returnToPatrolPath(
        resumePatrol: Boolean = true,
        dryRun: Boolean = false
    ): Result<JSONObject> {
        val body = JSONObject()
            .put("speed", defaultSpeed)
            .put("resume_patrol", resumePatrol)
            .put("dry_run", dryRun)
        val backendRes = postBackendJson("return", body)
        if (backendRes.isSuccess) return backendRes
        return postBridgeJson("sim/return", body)
    }

    suspend fun pingSimulatorActivity(idleTimeoutSeconds: Double): Result<JSONObject> =
        postBridgeJson(
            "sim/ping_activity",
            JSONObject().put("idle_timeout_s", idleTimeoutSeconds)
        )

    suspend fun reportObstacle(
        blocked: Boolean,
        source: String = "tablet_camera",
        distanceCm: Double? = null,
        leftClear: Boolean = true,
        rightClear: Boolean = true
    ): Result<JSONObject> {
        val body = JSONObject()
            .put("blocked", blocked)
            .put("source", source)
            .put("left_clear", leftClear)
            .put("right_clear", rightClear)
        if (distanceCm != null) {
            body.put("distance_cm", distanceCm)
        }
        return postBackendJson("obstacle", body)
    }
}
