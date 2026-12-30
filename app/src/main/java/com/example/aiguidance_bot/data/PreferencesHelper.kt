package com.example.aiguidance_bot.data

import android.content.Context
import android.content.SharedPreferences

object PreferencesHelper {

    private const val PREF_NAME = "aiguidance_settings_prefs"
    private const val KEY_THEME_MODE = "theme_mode" // "BRIGHT" or "DARK"
    private const val KEY_FONT_SIZE_SP = "font_size_sp" // 14f, 16f, or 20f
    private const val KEY_ROBOT_CAMERA_URL = "robot_camera_url"
    private const val KEY_ROBOT_BRIDGE_URL = "robot_bridge_url"
    private const val KEY_WORKSHOP_BACKEND_URL = "workshop_backend_url"
    private const val KEY_LANGUAGE_MODE = "language_mode"
    private const val KEY_MANUAL_SPEED_MPS = "manual_speed_mps"
    private const val KEY_PATH_SPEED_MPS = "path_speed_mps"

    const val SPEED_MPS_MIN = 0.1f
    const val SPEED_MPS_MAX = 0.8f
    const val DEFAULT_MANUAL_SPEED_MPS = 0.3f
    const val DEFAULT_PATH_SPEED_MPS = 0.4f

    const val THEME_BRIGHT = "BRIGHT"
    const val THEME_DARK = "DARK"

    const val FONT_SIZE_SMALL = 14f
    const val FONT_SIZE_MEDIUM = 16f
    const val FONT_SIZE_LARGE = 20f

    private fun getPrefs(context: Context): SharedPreferences {
        return context.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
    }

    fun getThemeMode(context: Context): String {
        return getPrefs(context).getString(KEY_THEME_MODE, THEME_BRIGHT) ?: THEME_BRIGHT
    }

    fun setThemeMode(context: Context, themeMode: String) {
        getPrefs(context).edit().putString(KEY_THEME_MODE, themeMode).apply()
    }

    fun getFontSizeSp(context: Context): Float {
        return getPrefs(context).getFloat(KEY_FONT_SIZE_SP, FONT_SIZE_MEDIUM)
    }

    fun setFontSizeSp(context: Context, fontSizeSp: Float) {
        getPrefs(context).edit().putFloat(KEY_FONT_SIZE_SP, fontSizeSp).apply()
    }

    fun getRobotCameraUrl(context: Context, fallback: String): String {
        val saved = getPrefs(context).getString(KEY_ROBOT_CAMERA_URL, null)?.trim()
        val chosen = if (!saved.isNullOrEmpty()) saved else fallback.trim()
        return normalizeHttpUrl(chosen)
    }

    fun setRobotCameraUrl(context: Context, url: String) {
        val normalized = normalizeHttpUrl(url)
        getPrefs(context).edit().putString(KEY_ROBOT_CAMERA_URL, normalized).apply()
    }

    fun getRobotBridgeUrl(context: Context, fallback: String): String {
        val saved = getPrefs(context).getString(KEY_ROBOT_BRIDGE_URL, null)?.trim()
        val chosen = if (!saved.isNullOrEmpty()) saved else fallback.trim()
        return normalizeHttpUrl(chosen)
    }

    fun setRobotBridgeUrl(context: Context, url: String) {
        val normalized = normalizeHttpUrl(url)
        getPrefs(context).edit().putString(KEY_ROBOT_BRIDGE_URL, normalized).apply()
    }

    fun getBackendUrl(context: Context, fallback: String): String {
        val saved = getPrefs(context).getString(KEY_WORKSHOP_BACKEND_URL, null)?.trim()
        val chosen = if (!saved.isNullOrEmpty()) saved else fallback.trim()
        return normalizeHttpUrl(chosen)
    }

    fun setBackendUrl(context: Context, url: String) {
        val normalized = normalizeHttpUrl(url)
        getPrefs(context).edit().putString(KEY_WORKSHOP_BACKEND_URL, normalized).apply()
    }

    fun getLanguageMode(context: Context): String {
        return getPrefs(context).getString(KEY_LANGUAGE_MODE, "auto") ?: "auto"
    }

    fun setLanguageMode(context: Context, mode: String) {
        getPrefs(context).edit().putString(KEY_LANGUAGE_MODE, mode).apply()
    }

    private fun clampSpeedMps(value: Float, default: Float): Float {
        return if (value.isNaN() || value.isInfinite()) default else value.coerceIn(SPEED_MPS_MIN, SPEED_MPS_MAX)
    }

    fun getManualSpeedMps(context: Context): Float {
        val raw = getPrefs(context).getFloat(KEY_MANUAL_SPEED_MPS, DEFAULT_MANUAL_SPEED_MPS)
        return clampSpeedMps(raw, DEFAULT_MANUAL_SPEED_MPS)
    }

    fun setManualSpeedMps(context: Context, speedMps: Float) {
        val safe = clampSpeedMps(speedMps, DEFAULT_MANUAL_SPEED_MPS)
        getPrefs(context).edit().putFloat(KEY_MANUAL_SPEED_MPS, safe).apply()
    }

    fun getPathSpeedMps(context: Context): Float {
        val raw = getPrefs(context).getFloat(KEY_PATH_SPEED_MPS, DEFAULT_PATH_SPEED_MPS)
        return clampSpeedMps(raw, DEFAULT_PATH_SPEED_MPS)
    }

    fun setPathSpeedMps(context: Context, speedMps: Float) {
        val safe = clampSpeedMps(speedMps, DEFAULT_PATH_SPEED_MPS)
        getPrefs(context).edit().putFloat(KEY_PATH_SPEED_MPS, safe).apply()
    }

    fun normalizeHttpUrl(raw: String): String {
        val trimmed = raw.trim().trimEnd('/')
        if (trimmed.isEmpty()) return ""
        return if (trimmed.startsWith("http://", ignoreCase = true) ||
            trimmed.startsWith("https://", ignoreCase = true)
        ) {
            trimmed
        } else {
            "http://$trimmed"
        }
    }
    fun resetToDefaults(context: Context) {
        setThemeMode(context, THEME_BRIGHT)
        setFontSizeSp(context, FONT_SIZE_MEDIUM)
    }
}
