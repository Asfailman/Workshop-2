package com.example.aiguidance_bot.data

import org.junit.Assert.assertEquals
import org.junit.Test

class PreferencesHelperTest {

    @Test
    fun normalizeHttpUrlAddsSchemeAndTrimsTrailingSlash() {
        assertEquals(
            "http://192.168.1.50:8090/video_feed",
            PreferencesHelper.normalizeHttpUrl(" 192.168.1.50:8090/video_feed/ ")
        )
        assertEquals(
            "https://example.ngrok-free.dev",
            PreferencesHelper.normalizeHttpUrl("https://example.ngrok-free.dev/")
        )
        assertEquals("", PreferencesHelper.normalizeHttpUrl("   "))
    }
}
