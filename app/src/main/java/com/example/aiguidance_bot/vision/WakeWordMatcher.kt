package com.example.aiguidance_bot.vision

import java.util.Locale

/**
 * Matches spoken transcripts against supported wake phrases for hands-free robot summoning
 * while ignoring casual conversation.
 */
object WakeWordMatcher {

    private val WAKE_PHRASES = listOf(
        "hey robot",
        "hi robot",
        "hello robot",
        "hello bot",
        "hey bot",
        "come here",
        "help me",
        "excuse me",
        "tolong",
        "sini"
    )

    fun isWakePhrase(transcript: String): Boolean {
        val normalized = transcript.trim()
            .lowercase(Locale.ROOT)
            .replace(Regex("\\s+"), " ")
        if (normalized.isBlank()) return false
        return WAKE_PHRASES.any { normalized.contains(it) }
    }
}
