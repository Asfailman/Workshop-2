package com.example.aiguidance_bot.telemetry

import org.json.JSONObject

/**
 * Occupancy-grid metadata and base64-encoded map image returned by Reeman `/reeman/map`
 * or the backend `/api/v1/robot/map` proxy.
 */
data class ReemanMapMetadata(
    val width: Int,
    val height: Int,
    val resolutionMPerPx: Float,
    val originX: Float,
    val originY: Float,
    val imageBase64: String
)

/**
 * Saved SLAM map entry returned by backend `/api/v1/robot/maps` (merged from Reeman robot
 * history and local PC backups).
 */
data class ReemanSavedMap(
    val id: String,
    val name: String,
    val alias: String,
    val isActive: Boolean,
    val width: Int,
    val height: Int,
    val resolutionMPerPx: Float,
    val hasBackup: Boolean,
    val savedAt: String,
    val source: String
) {
    fun displayName(): String = alias.trim().ifEmpty { id }
}

/**
 * Arrival speaking event emitted by `/api/v1/robot/reeman/loop/status` when the robot
 * reaches a tour waypoint that has configured speech text.
 */
data class SpeakingEvent(
    val eventId: String,
    val label: String,
    val speechText: String,
    val waypointIndex: Int,
    val lap: Int,
    val side: String = "right"
)

/**
 * Pure Kotlin ROS occupancy-grid coordinate projection and JSON parsing utilities.
 */
object ReemanMapProjection {

    private val DATA_URI_BASE64_PREFIX_REGEX = Regex("^data:[^,]*;base64,", RegexOption.IGNORE_CASE)

    /**
     * Converts ROS world coordinates `(worldX, worldY)` in meters to PNG image pixel
     * coordinates `(px, py)` with top-left origin, applying the ROS occupancy-grid Y-flip.
     * Returns `null` when map dimensions, resolution, or coordinates are invalid.
     */
    fun worldToImagePixel(
        worldX: Float,
        worldY: Float,
        meta: ReemanMapMetadata
    ): Pair<Float, Float>? {
        if (!hasValidGeometry(meta) || !worldX.isFinite() || !worldY.isFinite()) return null
        val px = (worldX - meta.originX) / meta.resolutionMPerPx
        val py = meta.height.toFloat() - (worldY - meta.originY) / meta.resolutionMPerPx
        return Pair(px, py)
    }

    /**
     * Converts PNG image pixel coordinates `(px, py)` (top-left origin) back to ROS world
     * coordinates `(worldX, worldY)` in meters.
     * Returns `null` when map dimensions, resolution, or pixel coordinates are invalid.
     */
    fun imagePixelToWorld(
        px: Float,
        py: Float,
        meta: ReemanMapMetadata
    ): Pair<Float, Float>? {
        if (!hasValidGeometry(meta) || !px.isFinite() || !py.isFinite()) return null
        val worldX = meta.originX + px * meta.resolutionMPerPx
        val worldY = meta.originY + (meta.height.toFloat() - py) * meta.resolutionMPerPx
        return Pair(worldX, worldY)
    }

    /**
     * Parses either a direct `/reeman/map` JSON payload or a `{"map": {...}}` wrapper
     * from `/api/v1/robot/map`. Returns `null` if required dimensions or resolution are
     * missing or invalid.
     */
    fun parseMapJson(json: JSONObject): ReemanMapMetadata? {
        val mapObj = if (json.has("map")) {
            json.optJSONObject("map") ?: return null
        } else {
            json
        }

        val width = mapObj.optInt("width", -1)
        val height = mapObj.optInt("height", -1)
        val resolution = mapObj.optDouble("resolution", Double.NaN).toFloat()
        if (width <= 0 || height <= 0 || !resolution.isFinite() || resolution <= 0f) {
            return null
        }

        val originX = mapObj.optFiniteFloat("origin_x", "originX")
        val originY = mapObj.optFiniteFloat("origin_y", "originY")
        val rawImage = mapObj.optNonNullString("image_url", "image", "imageBase64", "image_base64")

        return ReemanMapMetadata(
            width = width,
            height = height,
            resolutionMPerPx = resolution,
            originX = originX,
            originY = originY,
            imageBase64 = stripDataUriPrefix(rawImage)
        )
    }

    /**
     * Removes any `data:...;base64,` URI prefix so the remaining string can be base64-decoded.
     */
    fun stripDataUriPrefix(dataUri: String): String =
        dataUri.trim().replaceFirst(DATA_URI_BASE64_PREFIX_REGEX, "")

    /**
     * Parses `speaking_event` from `/api/v1/robot/reeman/loop/status`.
     * Returns `null` when missing, null, or when `event_id` / `speech_text` is blank.
     */
    fun parseSpeakingEvent(loopStatusJson: JSONObject): SpeakingEvent? {
        val obj = loopStatusJson.optJSONObject("speaking_event") ?: return null
        val eventId = obj.optString("event_id", "").trim()
        val speechText = obj.optString("speech_text", "").trim()
        if (eventId.isEmpty() || speechText.isEmpty()) return null
        val label = obj.optString("label", "").trim()
        val waypointIndex = if (obj.has("info_index")) obj.optInt("info_index", 0) else obj.optInt("waypoint_index", 0)
        val lap = obj.optInt("lap", 0)
        val side = obj.optString("side", "right").trim().ifEmpty { "right" }
        return SpeakingEvent(
            eventId = eventId,
            label = label,
            speechText = speechText,
            waypointIndex = waypointIndex,
            lap = lap,
            side = side
        )
    }

    /**
     * Returns `true` when [event] is non-null, has non-blank speech text, has not already
     * been spoken ([lastSpokenEventId]), and the user is not actively in a chat session.
     */
    fun shouldSpeakEvent(
        event: SpeakingEvent?,
        lastSpokenEventId: String?,
        isUserChatActive: Boolean
    ): Boolean {
        if (event == null || isUserChatActive) return false
        if (event.speechText.isBlank()) return false
        return event.eventId != lastSpokenEventId
    }

    /**
     * Parses saved SLAM maps list from `/api/v1/robot/maps`. Skips entries missing both `id` and `name`.
     */
    fun parseSavedMaps(json: JSONObject): List<ReemanSavedMap> {
        val arr = json.optJSONArray("maps") ?: return emptyList()
        val out = ArrayList<ReemanSavedMap>(arr.length())
        for (i in 0 until arr.length()) {
            val obj = arr.optJSONObject(i) ?: continue
            val id = obj.optString("id", "").trim().ifEmpty { obj.optString("name", "").trim() }
            if (id.isEmpty()) continue
            val name = obj.optString("name", id).trim().ifEmpty { id }
            val alias = obj.optString("alias", "").trim()
            val isActive = obj.optBoolean("is_active", false)
            val width = obj.optInt("width", 0).coerceAtLeast(0)
            val height = obj.optInt("height", 0).coerceAtLeast(0)
            val rawRes = obj.optDouble("resolution", 0.05).toFloat()
            val resolution = if (rawRes.isFinite() && rawRes > 0f) rawRes else 0.05f
            val hasBackup = obj.optBoolean("has_backup", false)
            val savedAt = obj.optString("saved_at", "").trim()
            val source = obj.optString("source", "robot").trim().ifEmpty { "robot" }
            out.add(
                ReemanSavedMap(
                    id = id,
                    name = name,
                    alias = alias,
                    isActive = isActive,
                    width = width,
                    height = height,
                    resolutionMPerPx = resolution,
                    hasBackup = hasBackup,
                    savedAt = savedAt,
                    source = source
                )
            )
        }
        return out
    }

    private fun hasValidGeometry(meta: ReemanMapMetadata): Boolean =
        meta.width > 0 &&
            meta.height > 0 &&
            meta.resolutionMPerPx.isFinite() &&
            meta.resolutionMPerPx > 0f &&
            meta.originX.isFinite() &&
            meta.originY.isFinite()

    private fun JSONObject.optFiniteFloat(vararg keys: String, default: Float = 0f): Float {
        for (key in keys) {
            if (has(key) && !isNull(key)) {
                val value = optDouble(key, Double.NaN).toFloat()
                if (value.isFinite()) return value
            }
        }
        return default
    }

    private fun JSONObject.optNonNullString(vararg keys: String): String {
        for (key in keys) {
            if (has(key) && !isNull(key)) {
                val value = optString(key, "")
                if (value.isNotEmpty()) return value
            }
        }
        return ""
    }
}
