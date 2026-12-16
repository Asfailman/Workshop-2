package com.example.aiguidance_bot.vision

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WakeWordMatcherTest {

    @Test
    fun `matches all supported wake phrases case-insensitively`() {
        val wakeInputs = listOf(
            "hey robot",
            "HEY ROBOT",
            "Hi Robot, can you help?",
            "Hello Robot",
            "hello bot",
            "Hey Bot!",
            "come here please",
            "Help me find the lab",
            "Excuse me",
            "tolong saya",
            "SINI!"
        )
        for (input in wakeInputs) {
            assertTrue("Expected wake phrase match for: '$input'", WakeWordMatcher.isWakePhrase(input))
        }
    }

    @Test
    fun `rejects blank and casual conversation phrases`() {
        val casualInputs = listOf(
            "",
            "   ",
            "let's go to class",
            "where is the toilet",
            "nice weather",
            "good morning everyone",
            "see you after lecture"
        )
        for (input in casualInputs) {
            assertFalse("Expected non-wake rejection for: '$input'", WakeWordMatcher.isWakePhrase(input))
        }
    }
}
