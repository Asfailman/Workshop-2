package com.example.aiguidance_bot.utils

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Locale

class MapShareQrHelperTest {

    @Test
    fun buildShareUrl_encodesStartDestAnd30MinExpiry() {
        val now = 1_700_000_000_000L
        val url = MapShareQrHelper.buildShareUrl(
            baseUrl = "https://example.github.io/Workshop-2/",
            startName = "Main Entrance",
            destinationName = "B/L2 & AI Lab 1",
            nowMillis = now
        )
        assertTrue(url.startsWith("https://example.github.io/Workshop-2/?"))
        assertTrue(url.contains("start=Main%20Entrance"))
        assertTrue(url.contains("dest=B%2FL2%20%26%20AI%20Lab%201"))
        assertTrue(url.contains("exp=${now + 30L * 60L * 1000L}"))
    }

    @Test
    fun buildShareUrl_omitsBlankOrNullStartAndDest() {
        val now = 1_700_000_000_000L
        val url = MapShareQrHelper.buildShareUrl(
            baseUrl = "https://example.github.io/Workshop-2/",
            startName = "   ",
            destinationName = null,
            nowMillis = now
        )
        assertFalse(url.contains("start="))
        assertFalse(url.contains("dest="))
        assertTrue(url.contains("exp=${now + 1_800_000L}"))
    }

    @Test
    fun buildShareUrl_normalizesBaseUrlTrailingSlashAndWhitespace() {
        val now = 1_700_000_000_000L
        val withSlash = MapShareQrHelper.buildShareUrl(
            baseUrl = "  https://example.github.io/Workshop-2/  ",
            startName = null,
            destinationName = "AI Lab 1",
            nowMillis = now
        )
        val withoutSlash = MapShareQrHelper.buildShareUrl(
            baseUrl = "https://example.github.io/Workshop-2",
            startName = null,
            destinationName = "AI Lab 1",
            nowMillis = now
        )
        assertEquals(
            "https://example.github.io/Workshop-2/?dest=AI%20Lab%201&exp=${now + 1_800_000L}",
            withSlash
        )
        assertEquals(withSlash, withoutSlash)
    }

    @Test
    fun buildShareUrl_appendsWithAmpersandWhenBaseHasQuery() {
        val now = 1_700_000_000_000L
        val url = MapShareQrHelper.buildShareUrl(
            baseUrl = "https://example.github.io/Workshop-2/?v=1",
            startName = null,
            destinationName = "Surau",
            nowMillis = now
        )
        assertEquals(
            "https://example.github.io/Workshop-2/?v=1&dest=Surau&exp=${now + 1_800_000L}",
            url
        )
    }

    @Test(expected = IllegalArgumentException::class)
    fun buildShareUrl_rejectsBlankBaseUrl() {
        MapShareQrHelper.buildShareUrl(
            baseUrl = "   ",
            startName = "Main Entrance",
            destinationName = "AI Lab 1",
            nowMillis = 1_700_000_000_000L
        )
    }

    @Test
    fun formatExpiryTime_returnsNonEmptyReadableTime() {
        val formatted = MapShareQrHelper.formatExpiryTime(1_700_000_000_000L, Locale.US)
        assertTrue(formatted.isNotBlank())
        assertTrue(formatted.contains(":"))
    }
}
