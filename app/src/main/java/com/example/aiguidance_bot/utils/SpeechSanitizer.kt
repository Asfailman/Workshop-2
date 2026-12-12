package com.example.aiguidance_bot.utils

/**
 * Normalizes text before passing it to Android TextToSpeech so emojis,
 * markdown syntax, and special symbols are never spoken aloud.
 */
object SpeechSanitizer {

    private val MARKDOWN_LINK_REGEX = Regex("""\[([^\]]+)\]\([^)]+\)""")
    private val URL_REGEX = Regex("""https?://\S+""")
    private val ARROW_REGEX = Regex("""<->|->|<-|=>""")
    // Keep only letters, digits, whitespace, and natural sentence punctuation.
    private val NON_SPOKEN_CHAR_REGEX = Regex("""[^\p{L}\p{N}\s.,!?':;-]+""")
    private val MULTI_WHITESPACE_REGEX = Regex("""\s+""")

    fun sanitize(input: String): String {
        if (input.isBlank()) return ""
        return input
            .replace(MARKDOWN_LINK_REGEX, "$1")
            .replace(URL_REGEX, "")
            .replace(ARROW_REGEX, " ")
            .replace(NON_SPOKEN_CHAR_REGEX, " ")
            .replace(MULTI_WHITESPACE_REGEX, " ")
            .trim()
    }
}
