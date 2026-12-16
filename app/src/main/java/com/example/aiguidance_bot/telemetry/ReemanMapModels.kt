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
