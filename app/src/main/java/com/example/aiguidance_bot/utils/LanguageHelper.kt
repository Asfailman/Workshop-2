package com.example.aiguidance_bot.utils

import java.util.Locale

object LanguageHelper {
    const val MODE_AUTO = "auto"
    const val MODE_EN = "en"
    const val MODE_MS = "ms"

    private val malayMarkers = Regex(
        "\\b(makmal|bilik|tingkat|blok|tandas|sila|terima kasih|selamat|di mana|laluan|pergi|aras|dewan|pejabat|kafe|perpustakaan|jalan|belok)\\b",
        RegexOption.IGNORE_CASE
    )

    fun nextMode(current: String): String = when (current.lowercase()) {
        MODE_AUTO -> MODE_EN
        MODE_EN -> MODE_MS
        else -> MODE_AUTO
    }

    fun badgeLabel(mode: String): String = when (mode.lowercase()) {
        MODE_EN -> "EN"
        MODE_MS -> "BM"
        else -> "AUTO"
    }

    fun resolveTtsLocale(mode: String, text: String): Locale = when (mode.lowercase()) {
        MODE_MS -> Locale.forLanguageTag("ms-MY")
        MODE_EN -> Locale.US
        else -> if (malayMarkers.containsMatchIn(text)) {
            Locale.forLanguageTag("ms-MY")
        } else {
            Locale.US
        }
    }
}
