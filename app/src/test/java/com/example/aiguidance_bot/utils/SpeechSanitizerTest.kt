package com.example.aiguidance_bot.utils

import org.junit.Assert.assertEquals
import org.junit.Test

class SpeechSanitizerTest {

    @Test
    fun stripsAllEmojisAndVariationSelectors() {
        val raw = "👋 Hello! 🤖 Raise your hand 🖐️ to call me ✨ 📍 Level 2 ⚠️"
        assertEquals("Hello! Raise your hand to call me Level 2", SpeechSanitizer.sanitize(raw))
    }

    @Test
    fun stripsMarkdownAndSpecialCharactersWhileKeepingNaturalPunctuation() {
        val raw = "**Welcome to FAIX!** • Check [the map](https://example.com/map) -> Room B-12; don't worry?"
        assertEquals(
            "Welcome to FAIX! Check the map Room B-12; don't worry?",
            SpeechSanitizer.sanitize(raw)
        )
    }

    @Test
    fun stripsUrlsAndCollapsesWhitespace() {
        val raw = "### Directions\n\n* Go straight\n* Turn left at https://ftmk.utem.edu.my/map  "
        assertEquals("Directions Go straight Turn left at", SpeechSanitizer.sanitize(raw))
    }

    @Test
    fun returnsEmptyForOnlyEmojisOrSymbols() {
        assertEquals("", SpeechSanitizer.sanitize("🤖✨🖐️ *** ###"))
    }
}
