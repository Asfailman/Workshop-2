package com.example.aiguidance_bot.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LocalFallbackResponderTest {

    @Test
    fun buildFallbackResponse_resolvesKnownRoomWhenBackendOffline() {
        val res = LocalFallbackResponder.buildFallbackResponse(
            query = "Bring me to AI Lab 1",
            errorMessage = "timeout"
        )

        assertEquals("offline_fallback", res.intent)
        assertEquals("ai_lab_1", res.destination_id)
        assertTrue(res.reply.contains("Artificial Intelligence Lab 1", ignoreCase = true))
        assertEquals("timeout", res.error)
    }

    @Test
    fun buildFallbackResponse_returnsHelpfulGuidanceForUnknownQuery() {
        val res = LocalFallbackResponder.buildFallbackResponse(
            query = "What is the weather today",
            errorMessage = "Connection refused"
        )

        assertEquals("offline_fallback", res.intent)
        assertNull(res.destination_id)
        assertTrue(res.reply.contains("offline", ignoreCase = true))
        assertTrue(res.reply.contains("3D Map", ignoreCase = true))
    }
}
