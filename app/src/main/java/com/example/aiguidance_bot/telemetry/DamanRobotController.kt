package com.example.aiguidance_bot.telemetry

import com.example.aiguidance_bot.BuildConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import okhttp3.Dispatcher
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.URLEncoder
import java.util.Locale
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
    val speed: Int = DamanRobotController.DEFAULT_SPEED,
    val linearSpeedMps: Float? = null
)

object ReemanSpeedMath {
    const val SPEED_MPS_MIN = 0.1f
    const val SPEED_MPS_MAX = 0.8f
    const val DEFAULT_MANUAL_SPEED_MPS = 0.3f
    const val DEFAULT_PATH_SPEED_MPS = 0.4f
    const val ANGULAR_MIN_RAD = 0.2
    const val ANGULAR_MAX_RAD = 1.0
    const val ANGULAR_TO_LINEAR_RATIO = 0.5 / 0.3
    const val RESERVED_SPEED_POLYGON_NAME = "admin_global_speed"

    fun clampSpeedMps(value: Float, default: Float = DEFAULT_MANUAL_SPEED_MPS): Float {
        if (value.isNaN() || value.isInfinite()) return default
        return value.coerceIn(SPEED_MPS_MIN, SPEED_MPS_MAX)
    }

    fun autoScaleAngularRad(linearMps: Float): Double {
        val safeLinear = clampSpeedMps(linearMps, DEFAULT_MANUAL_SPEED_MPS).toDouble()
        val raw = safeLinear * ANGULAR_TO_LINEAR_RATIO
        return (Math.round(raw.coerceIn(ANGULAR_MIN_RAD, ANGULAR_MAX_RAD) * 1000.0) / 1000.0)
    }

    fun computeTeleopVelocity(command: String, linearMps: Float): Pair<Double, Double> {
        val vxMag = Math.round(clampSpeedMps(linearMps, DEFAULT_MANUAL_SPEED_MPS).toDouble() * 1000.0) / 1000.0
        val vthMag = autoScaleAngularRad(linearMps)
        return when (command) {
            "forward" -> vxMag to 0.0
            "backward" -> -vxMag to 0.0
            "left" -> 0.0 to vthMag
            "right" -> 0.0 to -vthMag
            else -> 0.0 to 0.0
        }
    }

    fun buildNavMaxVelPayload(speedMps: Float): JSONObject {
        val safeSpeed = clampSpeedMps(speedMps, DEFAULT_PATH_SPEED_MPS).toDouble()
        val roundedSpeed = Math.round(safeSpeed * 1000.0) / 1000.0
        return JSONObject().put("max_vel", roundedSpeed)
    }

    fun buildUpdatedSpeedPolygons(existing: JSONArray?, speedMps: Double): JSONArray {
        val safeSpeed = clampSpeedMps(speedMps.toFloat(), DEFAULT_PATH_SPEED_MPS).toDouble()
        val roundedSpeed = Math.round(safeSpeed * 1000.0) / 1000.0
        val out = JSONArray()
        if (existing != null) {
            for (i in 0 until existing.length()) {
                val item = existing.optJSONObject(i) ?: continue
                if (item.optString("name") != RESERVED_SPEED_POLYGON_NAME) {
                    out.put(item)
                }
            }
        }
        val pts = JSONArray().apply {
            put(JSONArray().put(-100.0).put(-100.0))
            put(JSONArray().put(100.0).put(-100.0))
            put(JSONArray().put(100.0).put(100.0))
            put(JSONArray().put(-100.0).put(100.0))
            put(JSONArray().put(-100.0).put(-100.0))
        }
        out.put(
            JSONObject()
                .put("name", RESERVED_SPEED_POLYGON_NAME)
                .put("speed", roundedSpeed)
                .put("polygon", pts)
        )
        return out
    }
}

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

data class ReemanSavedPosition(
    val name: String,
    val x: Double,
    val y: Double,
    val thetaDeg: Double,
    val speechText: String? = null
)

data class SpeakingInfoPoint(
    val name: String,
    val x: Double,
    val y: Double,
    val speechText: String,
    val triggerRadiusM: Double = 1.2
)

data class SpeakingTourData(
    val pathPoints: List<ReemanSavedPosition> = emptyList(),
    val infoPoints: List<SpeakingInfoPoint> = emptyList()
)

data class LoopSavePoint(
    val id: String,
    val name: String,
    val points: List<ReemanSavedPosition>,
    val updatedAt: String = ""
)

data class SpeakingTourSavePoint(
    val id: String,
    val name: String,
    val pathPoints: List<ReemanSavedPosition>,
    val infoPoints: List<SpeakingInfoPoint>,
    val updatedAt: String = ""
)

enum class PreferredRoute {
    DIRECT,
    BACKEND
}

/**
 * Tracks whether direct robot HTTP calls recently failed so button taps and polls can
 * immediately route through the backend during the cooldown window instead of stalling.
 */
internal class RoutePreferenceCache(
    private val cooldownMs: Long = 15_000L,
    private val clockMs: () -> Long = System::currentTimeMillis
) {
    @Volatile
    private var preferred: PreferredRoute = PreferredRoute.DIRECT

    @Volatile
    private var directFailedAtMs: Long = 0L

    fun preferBackend(): Boolean {
        if (preferred != PreferredRoute.BACKEND) return false
        val elapsed = clockMs() - directFailedAtMs
        if (elapsed >= cooldownMs) {
            preferred = PreferredRoute.DIRECT
            return false
        }
        return true
    }

    fun recordDirectResult(success: Boolean) {
        if (success) {
            preferred = PreferredRoute.DIRECT
            directFailedAtMs = 0L
        } else {
            preferred = PreferredRoute.BACKEND
            directFailedAtMs = clockMs()
        }
    }

    fun currentLabel(): String = if (preferBackend()) "Backend" else "Direct"
}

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
    private val defaultSpeed: Int = DEFAULT_SPEED,
    private val simulationMode: Boolean = BuildConfig.ROBOT_SIMULATION_MODE
) {
    constructor(
        baseUrl: String = BuildConfig.ROBOT_BRIDGE_URL,
        backendBaseUrl: String = BuildConfig.WORKSHOP_BACKEND_URL,
        defaultSpeed: Int = DEFAULT_SPEED,
        simulationMode: Boolean = BuildConfig.ROBOT_SIMULATION_MODE
    ) : this({ baseUrl }, { backendBaseUrl }, defaultSpeed, simulationMode)
    companion object {
        const val DEFAULT_SPEED = 200
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()

        fun parseReemanLoopPoints(arr: JSONArray?): List<ReemanSavedPosition> {
            if (arr == null) return emptyList()
            val out = ArrayList<ReemanSavedPosition>(arr.length())
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                val name = obj.optString("name", "").trim().ifEmpty { "W${i + 1}" }
                val x = obj.optDouble("x", Double.NaN)
                val y = obj.optDouble("y", Double.NaN)
                if (!x.isFinite() || !y.isFinite()) continue
                val rawTheta = obj.optDouble("theta_deg", 0.0)
                val thetaDeg = if (rawTheta.isFinite()) rawTheta else 0.0
                val speechText = if (obj.has("speech_text") && !obj.isNull("speech_text")) {
                    obj.optString("speech_text", "").trim().ifEmpty { null }
                } else {
                    null
                }
                out.add(
                    ReemanSavedPosition(
                        name = name,
                        x = x,
                        y = y,
                        thetaDeg = thetaDeg,
                        speechText = speechText
                    )
                )
            }
            return out
        }

        fun parseSpeakingInfoPoints(arr: JSONArray?): List<SpeakingInfoPoint> {
            if (arr == null) return emptyList()
            val out = ArrayList<SpeakingInfoPoint>(arr.length())
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                val x = obj.optDouble("x", Double.NaN)
                val y = obj.optDouble("y", Double.NaN)
                if (!x.isFinite() || !y.isFinite()) continue
                val speechText = obj.optString("speech_text", "").trim()
                if (speechText.isEmpty()) continue
                val name = obj.optString("name", "").trim().ifEmpty { "Info ${i + 1}" }
                val rawRadius = obj.optDouble("trigger_radius_m", 1.2)
                val triggerRadiusM = if (rawRadius.isFinite() && rawRadius > 0.0) rawRadius else 1.2
                out.add(
                    SpeakingInfoPoint(
                        name = name,
                        x = x,
                        y = y,
                        speechText = speechText,
                        triggerRadiusM = triggerRadiusM
                    )
                )
            }
            return out
        }

        fun parseLoopSavePoints(arr: JSONArray?): List<LoopSavePoint> {
            if (arr == null) return emptyList()
            val out = ArrayList<LoopSavePoint>(arr.length())
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                val id = obj.optString("id", "").trim()
                val name = obj.optString("name", "").trim()
                if (id.isEmpty() || name.isEmpty()) continue
                out.add(
                    LoopSavePoint(
                        id = id,
                        name = name,
                        points = parseReemanLoopPoints(obj.optJSONArray("points")),
                        updatedAt = obj.optString("updated_at", "").trim()
                    )
                )
            }
            return out
        }

        fun parseSpeakingTourSavePoints(arr: JSONArray?): List<SpeakingTourSavePoint> {
            if (arr == null) return emptyList()
            val out = ArrayList<SpeakingTourSavePoint>(arr.length())
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                val id = obj.optString("id", "").trim()
                val name = obj.optString("name", "").trim()
                if (id.isEmpty() || name.isEmpty()) continue
                out.add(
                    SpeakingTourSavePoint(
                        id = id,
                        name = name,
                        pathPoints = parseReemanLoopPoints(obj.optJSONArray("path_points")),
                        infoPoints = parseSpeakingInfoPoints(obj.optJSONArray("info_points")),
                        updatedAt = obj.optString("updated_at", "").trim()
                    )
                )
            }
            return out
        }
    }

    private val commandClient = OkHttpClient.Builder()
        .dispatcher(Dispatcher().apply {
            maxRequests = 24
            maxRequestsPerHost = 12
        })
        .connectTimeout(2, TimeUnit.SECONDS)
        .writeTimeout(4, TimeUnit.SECONDS)
        .readTimeout(4, TimeUnit.SECONDS)
        .callTimeout(6, TimeUnit.SECONDS)
        .build()

    private val pollingClient = OkHttpClient.Builder()
        .dispatcher(Dispatcher().apply {
            maxRequests = 12
            maxRequestsPerHost = 6
        })
        .connectTimeout(2, TimeUnit.SECONDS)
        .writeTimeout(3, TimeUnit.SECONDS)
        .readTimeout(3, TimeUnit.SECONDS)
        .callTimeout(5, TimeUnit.SECONDS)
        .build()

    // Dedicated client for ROS-restarting operations (mode switch, map save/apply)
    // that legitimately take 5–25s on physical Reeman hardware.
    private val slowCommandClient = OkHttpClient.Builder()
        .dispatcher(Dispatcher().apply {
            maxRequests = 8
            maxRequestsPerHost = 4
        })
        .connectTimeout(3, TimeUnit.SECONDS)
        .writeTimeout(5, TimeUnit.SECONDS)
        .readTimeout(25, TimeUnit.SECONDS)
        .callTimeout(30, TimeUnit.SECONDS)
        .build()

    private val routeCache = RoutePreferenceCache(cooldownMs = 15_000L)

    fun activeRouteLabel(): String = routeCache.currentLabel()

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
                val effectiveLinearMps = command.linearSpeedMps ?: ReemanSpeedMath.DEFAULT_MANUAL_SPEED_MPS
                val (vx, vth) = ReemanSpeedMath.computeTeleopVelocity(command.command, effectiveLinearMps)
                val reemanPayload = JSONObject()
                    .put("vx", vx)
                    .put("vth", vth)
                    .toString()
                val reemanUrl = "$baseUrl/cmd/speed"
                val reemanReq = Request.Builder()
                    .url(reemanUrl)
                    .post(reemanPayload.toRequestBody(JSON_MEDIA_TYPE))
                    .build()
                val directResult = if (!routeCache.preferBackend()) {
                    val res = runCatching {
                        commandClient.newCall(reemanReq).execute().use { response ->
                            val body = response.body?.string().orEmpty()
                            if (!response.isSuccessful) {
                                throw IOException("Reeman HTTP ${response.code}: $body")
                            }
                            body
                        }
                    }
                    routeCache.recordDirectResult(res.isSuccess)
                    res
                } else {
                    Result.failure(IOException("Skipping unreachable direct robot URL"))
                }
                if (directResult.isSuccess) {
                    return@withContext directResult
                }
                // Fall back to FastAPI backend (e.g. when Admin app reaches backend via ngrok)
                val backendRes = sendBackendTeleop(
                    command = command.command,
                    amount = safeAmount,
                    speed = safeSpeed,
                    linearSpeedMps = effectiveLinearMps
                )
                if (backendRes.isSuccess) {
                    return@withContext Result.success(backendRes.getOrThrow().toString())
                }
                return@withContext directResult
            }

            if (baseUrl.isBlank()) {
                val backendRes = sendBackendTeleop(
                    command = command.command,
                    amount = safeAmount,
                    speed = safeSpeed,
                    linearSpeedMps = command.linearSpeedMps
                )
                return@withContext backendRes.map { it.toString() }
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

            commandClient.newCall(request).execute().use { response ->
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
        return baseUrl.isNotBlank() &&
            !baseUrl.contains(":8088") &&
            !baseUrl.contains(":8000") &&
            !baseUrl.contains("ngrok", ignoreCase = true)
    }

    suspend fun returnToCharge(
        point: String = "charging_pile",
        dockType: Int = 1
    ): Result<JSONObject> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        val payload = JSONObject()
            .put("type", dockType)
            .put("point", point)
        // Always try the backend first so it sets `returning_to_charge = true`
        // for the robot chest tablet's sleep/beep screen before dispatching /cmd/charge.
        val backendRes = postJsonToUrl(backendRobotUrl("charge"), payload, commandClient)
        if (backendRes.isSuccess) return backendRes
        // Fallback directly to the Reeman robot only if the backend is unreachable.
        if (isReemanBridgeUrl(baseUrl)) {
            val directRes = postJsonToUrl("$baseUrl/cmd/charge", payload, commandClient)
            val err = directRes.exceptionOrNull()
            if (directRes.isSuccess || err !is java.net.SocketTimeoutException) {
                routeCache.recordDirectResult(directRes.isSuccess)
            }
            if (directRes.isSuccess) return directRes
        }
        return backendRes
    }

    suspend fun fetchReemanPose(): Result<JSONObject> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl) && !routeCache.preferBackend()) {
            val direct = getJsonFromUrl("$baseUrl/reeman/pose", pollingClient)
            routeCache.recordDirectResult(direct.isSuccess)
            if (direct.isSuccess) return direct
        }
        return getJsonFromUrl(backendRobotUrl("pose"), pollingClient).map { wrapper ->
            wrapper.optJSONObject("pose") ?: wrapper
        }
    }

    suspend fun fetchReemanBatteryStatus(): Result<JSONObject> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl) && !routeCache.preferBackend()) {
            val direct = getJsonFromUrl("$baseUrl/reeman/base_encode", pollingClient)
            routeCache.recordDirectResult(direct.isSuccess)
            if (direct.isSuccess) return direct
        }
        return getJsonFromUrl(backendRobotUrl("pose"), pollingClient).map { wrapper ->
            wrapper.optJSONObject("base_status") ?: wrapper
        }
    }

    suspend fun fetchReemanPositions(): Result<List<ReemanSavedPosition>> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl) && !routeCache.preferBackend()) {
            val direct = getJsonFromUrl("$baseUrl/reeman/android_target", pollingClient)
            routeCache.recordDirectResult(direct.isSuccess)
            if (direct.isSuccess) {
                return Result.success(parseReemanPositions(direct.getOrThrow()))
            }
        }
        return getJsonFromUrl(backendRobotUrl("positions"), pollingClient).map { wrapper ->
            val targetObj = wrapper.optJSONObject("positions") ?: wrapper
            parseReemanPositions(targetObj)
        }
    }

    suspend fun navigateToReemanPosition(
        x: Double,
        y: Double,
        thetaRad: Double
    ): Result<JSONObject> {
        val payload = JSONObject()
            .put("x", x)
            .put("y", y)
            .put("theta", thetaRad)
        return postDirectOrBackend(directPath = "cmd/nav", backendPath = "nav", payload = payload)
    }

    suspend fun cancelReemanNavigation(): Result<JSONObject> =
        postDirectOrBackend(directPath = "cmd/cancel_goal", backendPath = "nav/cancel", payload = JSONObject())

    suspend fun resumeReemanNavigation(): Result<JSONObject> =
        postDirectOrBackend(directPath = "cmd/resume_nav", backendPath = "nav/resume", payload = JSONObject())

    suspend fun relocateReemanPose(
        x: Double,
        y: Double,
        thetaRad: Double
    ): Result<JSONObject> {
        val payload = JSONObject()
            .put("x", x)
            .put("y", y)
            .put("theta", thetaRad)
        return postDirectOrBackend(directPath = "cmd/reloc_pose", backendPath = "reloc", payload = payload)
    }

    suspend fun fetchReemanMap(): Result<ReemanMapMetadata> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl) && !routeCache.preferBackend()) {
            val direct = getJsonFromUrl("$baseUrl/reeman/map", pollingClient)
            routeCache.recordDirectResult(direct.isSuccess)
            if (direct.isSuccess) {
                ReemanMapProjection.parseMapJson(direct.getOrThrow())?.let {
                    return Result.success(it)
                }
                val history = getJsonFromUrl("$baseUrl/reeman/history_map", pollingClient)
                if (history.isSuccess) {
                    val first = history.getOrThrow().optJSONArray("maps")?.optJSONObject(0)
                    if (first != null) {
                        ReemanMapProjection.parseMapJson(first)?.let {
                            return Result.success(it)
                        }
                    }
                }
            }
        }
        return getJsonFromUrl(backendRobotUrl("map"), pollingClient).mapCatching { wrapper ->
            ReemanMapProjection.parseMapJson(wrapper)
                ?: throw IOException("Invalid map metadata in response")
        }
    }

    suspend fun fetchReemanLaser(): Result<List<Pair<Float, Float>>> =
        fetchReemanCoordinates(directPath = "reeman/laser", backendPath = "laser")

    suspend fun fetchReemanWalls(): Result<List<Pair<Float, Float>>> =
        fetchReemanCoordinates(directPath = "reeman/restrict_layer", backendPath = "walls")

    private suspend fun fetchReemanCoordinates(
        directPath: String,
        backendPath: String
    ): Result<List<Pair<Float, Float>>> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl) && !routeCache.preferBackend()) {
            val direct = getJsonFromUrl("$baseUrl/$directPath", pollingClient)
            routeCache.recordDirectResult(direct.isSuccess)
            if (direct.isSuccess) {
                return Result.success(parseCoordinatesList(direct.getOrThrow()))
            }
        }
        return getJsonFromUrl(backendRobotUrl(backendPath), pollingClient).map { parseCoordinatesList(it) }
    }

    suspend fun fetchReemanMode(): Result<Int> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl) && !routeCache.preferBackend()) {
            val direct = getJsonFromUrl("$baseUrl/reeman/get_mode", pollingClient)
            routeCache.recordDirectResult(direct.isSuccess)
            if (direct.isSuccess) {
                return Result.success(direct.getOrThrow().optInt("mode", 2))
            }
        }
        return getJsonFromUrl(backendRobotUrl("mode"), pollingClient).map { it.optInt("mode", 2) }
    }

    suspend fun fetchReemanMovebaseStatus(): Result<Int> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl) && !routeCache.preferBackend()) {
            val direct = getJsonFromUrl("$baseUrl/reeman/movebase_status", pollingClient)
            routeCache.recordDirectResult(direct.isSuccess)
            if (direct.isSuccess) {
                return Result.success(direct.getOrThrow().optInt("status", 0))
            }
        }
        return getJsonFromUrl(backendRobotUrl("movebase_status"), pollingClient).map { it.optInt("status", 0) }
    }

    suspend fun startReemanLoop(points: List<ReemanSavedPosition>): Result<JSONObject> =
        postJsonToUrl(
            backendRobotUrl("reeman/loop/start"),
            JSONObject()
                .put("points", serializeReemanPoints(points, includeEmptySpeech = false))
                .put("mode", "loop")
        )

    suspend fun startSpeakingTour(
        pathPoints: List<ReemanSavedPosition>,
        infoPoints: List<SpeakingInfoPoint>
    ): Result<JSONObject> =
        postJsonToUrl(
            backendRobotUrl("reeman/loop/start"),
            JSONObject()
                .put("points", serializeReemanPoints(pathPoints, includeEmptySpeech = false))
                .put("info_points", serializeSpeakingInfoPoints(infoPoints))
                .put("mode", "speaking")
        )

    suspend fun stopReemanLoop(): Result<JSONObject> =
        postJsonToUrl(backendRobotUrl("reeman/loop/stop"), JSONObject())

    suspend fun fetchReemanLoopStatus(): Result<JSONObject> =
        getJsonFromUrl(backendRobotUrl("reeman/loop/status"))

    suspend fun saveSpeakingTour(
        pathPoints: List<ReemanSavedPosition>,
        infoPoints: List<SpeakingInfoPoint> = emptyList()
    ): Result<JSONObject> =
        postBackendJson(
            "reeman/speaking-tour",
            JSONObject()
                .put("path_points", serializeReemanPoints(pathPoints, includeEmptySpeech = false))
                .put("info_points", serializeSpeakingInfoPoints(infoPoints))
        )

    private fun serializeReemanPoints(
        points: List<ReemanSavedPosition>,
        includeEmptySpeech: Boolean
    ): JSONArray {
        val arr = JSONArray()
        for (pt in points) {
            val obj = JSONObject()
                .put("name", pt.name)
                .put("x", pt.x)
                .put("y", pt.y)
                .put("theta_deg", pt.thetaDeg)
            val speech = pt.speechText?.trim()
            if (!speech.isNullOrEmpty()) {
                obj.put("speech_text", speech)
            } else if (includeEmptySpeech) {
                obj.put("speech_text", "")
            }
            arr.put(obj)
        }
        return arr
    }

    private fun serializeSpeakingInfoPoints(infoPoints: List<SpeakingInfoPoint>): JSONArray {
        val arr = JSONArray()
        for (ip in infoPoints) {
            arr.put(
                JSONObject()
                    .put("name", ip.name)
                    .put("x", ip.x)
                    .put("y", ip.y)
                    .put("speech_text", ip.speechText.trim())
                    .put("trigger_radius_m", ip.triggerRadiusM)
            )
        }
        return arr
    }

    suspend fun fetchSpeakingTour(): Result<SpeakingTourData> =
        getBackendJson("reeman/speaking-tour").map { json ->
            val pathArr = json.optJSONArray("path_points") ?: json.optJSONArray("points")
            SpeakingTourData(
                pathPoints = parseReemanLoopPoints(pathArr),
                infoPoints = parseSpeakingInfoPoints(json.optJSONArray("info_points"))
            )
        }

    suspend fun clearSpeakingTour(): Result<JSONObject> =
        deleteBackendJson("reeman/speaking-tour")

    suspend fun saveLoopPath(points: List<ReemanSavedPosition>): Result<JSONObject> =
        postBackendJson(
            "reeman/loop-path",
            JSONObject().put("points", serializeReemanPoints(points, includeEmptySpeech = false))
        )

    suspend fun fetchLoopPath(): Result<List<ReemanSavedPosition>> =
        getBackendJson("reeman/loop-path").map { json ->
            parseReemanLoopPoints(json.optJSONArray("points"))
        }

    suspend fun clearLoopPath(): Result<JSONObject> =
        deleteBackendJson("reeman/loop-path")

    suspend fun fetchLoopSavePoints(): Result<List<LoopSavePoint>> =
        getBackendJson("reeman/loop-path/saves").map { json ->
            parseLoopSavePoints(json.optJSONArray("saves"))
        }

    suspend fun saveLoopSavePoint(
        name: String,
        points: List<ReemanSavedPosition>,
        saveId: String? = null
    ): Result<LoopSavePoint> {
        val body = JSONObject()
            .put("name", name.trim())
            .put("points", serializeReemanPoints(points, includeEmptySpeech = false))
        if (!saveId.isNullOrBlank()) {
            body.put("save_id", saveId.trim())
        }
        return postBackendJson("reeman/loop-path/saves", body).mapCatching { json ->
            val saveObj = json.optJSONObject("save")
                ?: throw IOException("Missing 'save' in response: $json")
            parseLoopSavePoints(JSONArray().put(saveObj)).firstOrNull()
                ?: throw IOException("Invalid loop save point in response: $saveObj")
        }
    }

    suspend fun renameLoopSavePoint(saveId: String, newName: String): Result<JSONObject> =
        patchBackendJson(
            "reeman/loop-path/saves/${saveId.trim()}",
            JSONObject().put("name", newName.trim())
        )

    suspend fun deleteLoopSavePoint(saveId: String): Result<JSONObject> =
        deleteBackendJson("reeman/loop-path/saves/${saveId.trim()}")

    suspend fun fetchSpeakingSavePoints(): Result<List<SpeakingTourSavePoint>> =
        getBackendJson("reeman/speaking-tour/saves").map { json ->
            parseSpeakingTourSavePoints(json.optJSONArray("saves"))
        }

    suspend fun saveSpeakingSavePoint(
        name: String,
        pathPoints: List<ReemanSavedPosition>,
        infoPoints: List<SpeakingInfoPoint>,
        saveId: String? = null
    ): Result<SpeakingTourSavePoint> {
        val body = JSONObject()
            .put("name", name.trim())
            .put("path_points", serializeReemanPoints(pathPoints, includeEmptySpeech = false))
            .put("info_points", serializeSpeakingInfoPoints(infoPoints))
        if (!saveId.isNullOrBlank()) {
            body.put("save_id", saveId.trim())
        }
        return postBackendJson("reeman/speaking-tour/saves", body).mapCatching { json ->
            val saveObj = json.optJSONObject("save")
                ?: throw IOException("Missing 'save' in response: $json")
            parseSpeakingTourSavePoints(JSONArray().put(saveObj)).firstOrNull()
                ?: throw IOException("Invalid speaking save point in response: $saveObj")
        }
    }

    suspend fun renameSpeakingSavePoint(saveId: String, newName: String): Result<JSONObject> =
        patchBackendJson(
            "reeman/speaking-tour/saves/${saveId.trim()}",
            JSONObject().put("name", newName.trim())
        )

    suspend fun deleteSpeakingSavePoint(saveId: String): Result<JSONObject> =
        deleteBackendJson("reeman/speaking-tour/saves/${saveId.trim()}")

    suspend fun setReemanMode(mode: Int): Result<JSONObject> {
        if (mode != 1 && mode != 2) {
            return Result.failure(IllegalArgumentException("Reeman SLAM mode must be 1 (Build) or 2 (Navi)"))
        }
        return postDirectOrBackend(
            directPath = "cmd/set_mode",
            backendPath = "mode",
            payload = JSONObject().put("mode", mode),
            httpClient = slowCommandClient,
            recordTimeoutAsUnreachable = false
        )
    }

    suspend fun saveReemanMap(): Result<JSONObject> =
        postDirectOrBackend(
            directPath = "cmd/save_map",
            backendPath = "map/save",
            payload = JSONObject(),
            httpClient = slowCommandClient,
            recordTimeoutAsUnreachable = false
        )

    suspend fun fetchReemanMaps(): Result<List<ReemanSavedMap>> =
        getJsonFromUrl(backendRobotUrl("maps"), slowCommandClient).map { json ->
            ReemanMapProjection.parseSavedMaps(json)
        }

    suspend fun saveNamedReemanMap(alias: String): Result<JSONObject> {
        val cleanAlias = alias.trim()
        if (cleanAlias.isEmpty()) {
            return Result.failure(IllegalArgumentException("Map name must not be empty"))
        }
        return postJsonToUrl(
            backendRobotUrl("maps/save"),
            JSONObject().put("name", cleanAlias),
            slowCommandClient
        )
    }

    suspend fun applyReemanMap(mapId: String): Result<JSONObject> {
        val cleanId = mapId.trim()
        if (cleanId.isEmpty()) {
            return Result.failure(IllegalArgumentException("Map id must not be empty"))
        }
        return postJsonToUrl(
            backendRobotUrl("maps/apply"),
            JSONObject().put("name", cleanId),
            slowCommandClient
        )
    }

    suspend fun renameReemanMap(mapId: String, alias: String): Result<JSONObject> {
        val cleanId = mapId.trim()
        val cleanAlias = alias.trim()
        if (cleanId.isEmpty()) {
            return Result.failure(IllegalArgumentException("Map id must not be empty"))
        }
        if (cleanAlias.isEmpty()) {
            return Result.failure(IllegalArgumentException("Map name must not be empty"))
        }
        return postJsonToUrl(
            backendRobotUrl("maps/rename"),
            JSONObject().put("name", cleanId).put("alias", cleanAlias),
            slowCommandClient
        )
    }

    suspend fun deleteReemanMap(mapId: String, deleteBackup: Boolean = false): Result<JSONObject> {
        val cleanId = mapId.trim()
        if (cleanId.isEmpty()) {
            return Result.failure(IllegalArgumentException("Map id must not be empty"))
        }
        val encoded = URLEncoder.encode(cleanId, "UTF-8")
        return deleteBackendJson("maps/$encoded?delete_backup=$deleteBackup")
    }

    suspend fun saveReemanPosition(
        name: String,
        x: Double,
        y: Double,
        thetaDeg: Double
    ): Result<JSONObject> {
        val cleanName = name.trim()
        if (cleanName.isEmpty()) {
            return Result.failure(IllegalArgumentException("Position name must not be empty"))
        }
        if (!x.isFinite() || !y.isFinite() || !thetaDeg.isFinite()) {
            return Result.failure(IllegalArgumentException("Position coordinates must be finite"))
        }
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl)) {
            val existing = getJsonFromUrl("$baseUrl/reeman/android_target").getOrNull()
            val merged = if (existing != null) JSONObject(existing.toString()) else JSONObject()
            val coords = JSONArray()
                .put(String.format(Locale.US, "%.2f", x))
                .put(String.format(Locale.US, "%.2f", y))
                .put(String.format(Locale.US, "%.2f", thetaDeg))
            merged.put(cleanName, coords)
            val direct = postJsonToUrl("$baseUrl/cmd/android_target", merged)
            if (direct.isSuccess) return direct
        }
        val backendPayload = JSONObject()
            .put("name", cleanName)
            .put("x", x)
            .put("y", y)
            .put("theta_deg", thetaDeg)
        return postJsonToUrl(backendRobotUrl("positions"), backendPayload)
    }

    private suspend fun postDirectOrBackend(
        directPath: String,
        backendPath: String,
        payload: JSONObject,
        httpClient: OkHttpClient = commandClient,
        recordTimeoutAsUnreachable: Boolean = true
    ): Result<JSONObject> {
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl) && !routeCache.preferBackend()) {
            val direct = postJsonToUrl("$baseUrl/$directPath", payload, httpClient)
            val err = direct.exceptionOrNull()
            val isReadTimeout = err is java.net.SocketTimeoutException
            if (direct.isSuccess || recordTimeoutAsUnreachable || !isReadTimeout) {
                routeCache.recordDirectResult(direct.isSuccess)
            }
            if (direct.isSuccess) return direct
        }
        return postJsonToUrl(backendRobotUrl(backendPath), payload, httpClient)
    }

    fun parseCoordinatesList(json: JSONObject): List<Pair<Float, Float>> {
        val arr = json.optJSONArray("coordinates") ?: return emptyList()
        val out = ArrayList<Pair<Float, Float>>(arr.length())
        for (i in 0 until arr.length()) {
            val pair = arr.optJSONArray(i) ?: continue
            if (pair.length() < 2 || pair.isNull(0) || pair.isNull(1)) continue
            val x = pair.optDouble(0, Double.NaN).toFloat()
            val y = pair.optDouble(1, Double.NaN).toFloat()
            if (x.isFinite() && y.isFinite()) {
                out.add(Pair(x, y))
            }
        }
        return out
    }

    fun parseReemanPositions(json: JSONObject): List<ReemanSavedPosition> {
        val out = mutableListOf<ReemanSavedPosition>()
        val keys = json.keys()
        while (keys.hasNext()) {
            val name = keys.next()
            val arr = json.optJSONArray(name) ?: continue
            if (arr.length() < 2) continue
            val x = arr.optString(0).toDoubleOrNull() ?: arr.optDouble(0, Double.NaN)
            val y = arr.optString(1).toDoubleOrNull() ?: arr.optDouble(1, Double.NaN)
            val thetaDeg = if (arr.length() >= 3) {
                arr.optString(2).toDoubleOrNull() ?: arr.optDouble(2, 0.0)
            } else {
                0.0
            }
            if (!x.isNaN() && !y.isNaN()) {
                out.add(ReemanSavedPosition(name = name, x = x, y = y, thetaDeg = thetaDeg))
            }
        }
        return out.sortedWith(
            compareBy<ReemanSavedPosition> { it.name.equals("charging_pile", ignoreCase = true) }
                .thenBy { it.name.lowercase() }
        )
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

    private suspend fun postJsonToUrl(
        url: String,
        jsonBody: JSONObject,
        httpClient: OkHttpClient = commandClient
    ): Result<JSONObject> =
        withContext(Dispatchers.IO) {
            try {
                val request = Request.Builder()
                    .url(url)
                    .addHeader("ngrok-skip-browser-warning", "true")
                    .post(jsonBody.toString().toRequestBody(JSON_MEDIA_TYPE))
                    .build()

                httpClient.newCall(request).execute().use { response ->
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

    private suspend fun getJsonFromUrl(
        url: String,
        httpClient: OkHttpClient = pollingClient
    ): Result<JSONObject> =
        withContext(Dispatchers.IO) {
            try {
                val request = Request.Builder()
                    .url(url)
                    .addHeader("ngrok-skip-browser-warning", "true")
                    .get()
                    .build()

                httpClient.newCall(request).execute().use { response ->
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
        postJsonToUrl(backendRobotUrl(path), jsonBody, commandClient)

    private suspend fun patchBackendJson(path: String, jsonBody: JSONObject): Result<JSONObject> =
        withContext(Dispatchers.IO) {
            try {
                val request = Request.Builder()
                    .url(backendRobotUrl(path))
                    .addHeader("ngrok-skip-browser-warning", "true")
                    .patch(jsonBody.toString().toRequestBody(JSON_MEDIA_TYPE))
                    .build()

                commandClient.newCall(request).execute().use { response ->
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

    private suspend fun getBackendJson(path: String): Result<JSONObject> =
        getJsonFromUrl(backendRobotUrl(path), pollingClient)

    private suspend fun deleteBackendJson(path: String): Result<JSONObject> =
        withContext(Dispatchers.IO) {
            try {
                val request = Request.Builder()
                    .url(backendRobotUrl(path))
                    .addHeader("ngrok-skip-browser-warning", "true")
                    .delete()
                    .build()

                commandClient.newCall(request).execute().use { response ->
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

    suspend fun sendBackendTeleop(
        command: String,
        amount: Int,
        speed: Int = defaultSpeed,
        linearSpeedMps: Float? = null
    ): Result<JSONObject> =
        postBackendJson(
            "teleop",
            JSONObject()
                .put("command", command)
                .put("amount", amount)
                .put("speed", speed).apply {
                    if (linearSpeedMps != null) {
                        put("linear_speed_mps", ReemanSpeedMath.clampSpeedMps(linearSpeedMps).toDouble())
                    }
                }
        )

    suspend fun setReemanPathSpeed(
        speedMps: Float,
        manualSpeedMps: Float? = null
    ): Result<String> = withContext(Dispatchers.IO) {
        val safePath = ReemanSpeedMath.clampSpeedMps(speedMps, ReemanSpeedMath.DEFAULT_PATH_SPEED_MPS)
        val baseUrl = baseUrlProvider().trim().trimEnd('/')
        if (isReemanBridgeUrl(baseUrl) && !routeCache.preferBackend()) {
            val directRes = runCatching {
                val payload = ReemanSpeedMath.buildNavMaxVelPayload(safePath).toString()
                val postReq = Request.Builder()
                    .url("$baseUrl/cmd/nav_max_vel_x_config")
                    .post(payload.toRequestBody(JSON_MEDIA_TYPE))
                    .build()
                commandClient.newCall(postReq).execute().use { resp ->
                    val body = resp.body?.string().orEmpty()
                    if (!resp.isSuccessful) {
                        throw IOException("Reeman HTTP ${resp.code}: $body")
                    }
                    body
                }
            }
            routeCache.recordDirectResult(directRes.isSuccess)
            if (directRes.isSuccess) {
                return@withContext directRes
            }
        }
        val payload = JSONObject().put("path_speed_mps", safePath.toDouble()).apply {
            if (manualSpeedMps != null) {
                put(
                    "manual_speed_mps",
                    ReemanSpeedMath.clampSpeedMps(manualSpeedMps, ReemanSpeedMath.DEFAULT_MANUAL_SPEED_MPS).toDouble()
                )
            }
        }
        postBackendJson("speed", payload).map { it.toString() }
    }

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

    suspend fun stopBackendRobot(): Result<JSONObject> =
        postBackendJson("stop", JSONObject())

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
        dryRun: Boolean = false,
        useLidar: Boolean = true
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
            .put("use_lidar", useLidar)
        val backendRes = postBackendJson("summon", body)
        if (backendRes.isSuccess || !simulationMode) return backendRes
        return postBridgeJson("sim/summon", body)
    }

    suspend fun registerTabletCamera(
        streamUrl: String,
        autoStart: Boolean = true
    ): Result<JSONObject> =
        postBackendJson(
            "camera/register",
            JSONObject()
                .put("stream_url", streamUrl)
                .put("auto_start", autoStart)
        )

    suspend fun fetchCameraWatchStatus(): Result<JSONObject> =
        getBackendJson("camera/status")

    suspend fun acknowledgeCameraSummon(): Result<JSONObject> =
        postBackendJson("camera/ack", JSONObject())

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
        if (simulationMode) {
            return postBridgeJson("sim/return", body)
        }
        if (isReemanBridgeUrl()) {
            val resumeRes = resumeReemanNavigation()
            if (resumeRes.isSuccess) return resumeRes
        }
        return backendRes
    }

    suspend fun pingSimulatorActivity(idleTimeoutSeconds: Double): Result<JSONObject> {
        if (!simulationMode) {
            return Result.success(JSONObject().put("status", "skipped_hardware_mode"))
        }
        return postBridgeJson(
            "sim/ping_activity",
            JSONObject().put("idle_timeout_s", idleTimeoutSeconds)
        )
    }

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
