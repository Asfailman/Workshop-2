package com.example.aiguidance_bot.utils

import org.junit.Assert.assertEquals
import org.junit.Test

class LanguageHelperTest {

    @Test
    fun nextMode_cyclesAutoEnMs() {
        assertEquals(LanguageHelper.MODE_EN, LanguageHelper.nextMode(LanguageHelper.MODE_AUTO))
        assertEquals(LanguageHelper.MODE_MS, LanguageHelper.nextMode(LanguageHelper.MODE_EN))
        assertEquals(LanguageHelper.MODE_AUTO, LanguageHelper.nextMode(LanguageHelper.MODE_MS))
    }

    @Test
    fun resolveTtsLocale_respectsExplicitMode() {
        assertEquals("ms", LanguageHelper.resolveTtsLocale(LanguageHelper.MODE_MS, "Hello").language)
        assertEquals("en", LanguageHelper.resolveTtsLocale(LanguageHelper.MODE_EN, "Selamat pagi").language)
    }

    @Test
    fun resolveTtsLocale_autoDetectsMalayAndEnglish() {
        assertEquals(
            "ms",
            LanguageHelper.resolveTtsLocale(LanguageHelper.MODE_AUTO, "Sila pergi ke Makmal AI di Tingkat 2").language
        )
        assertEquals(
            "en",
            LanguageHelper.resolveTtsLocale(LanguageHelper.MODE_AUTO, "Please proceed to AI Lab 1 on Level 2").language
        )
    }
}
