package com.example.aiguidance_bot.telemetry

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SpeakingEventTest {
    @Test
    fun parseSpeakingEvent_returnsNullWhenMissingOrBlank() {
        assertNull(ReemanMapProjection.parseSpeakingEvent(JSONObject()))
        val blank = JSONObject().put(
            "speaking_event",
            JSONObject().put("event_id", "1-0-1").put("label", "T").put("speech_text", "   ")
        )
        assertNull(ReemanMapProjection.parseSpeakingEvent(blank))
        val blankEventId = JSONObject().put(
            "speaking_event",
            JSONObject().put("event_id", "   ").put("label", "T").put("speech_text", "Hello")
        )
        assertNull(ReemanMapProjection.parseSpeakingEvent(blankEventId))
    }

    @Test
    fun parseSpeakingEvent_parsesValidPayload() {
        val json = JSONObject().put(
            "speaking_event",
            JSONObject()
                .put("event_id", "1-0-1")
                .put("label", "3D Printer")
                .put("speech_text", "This is the 3D printer.")
                .put("waypoint_index", 0)
                .put("lap", 1)
        )
        val ev = ReemanMapProjection.parseSpeakingEvent(json)!!
        assertEquals("1-0-1", ev.eventId)
        assertEquals("3D Printer", ev.label)
        assertEquals("This is the 3D printer.", ev.speechText)
        assertEquals(0, ev.waypointIndex)
        assertEquals(1, ev.lap)
    }

    @Test
    fun parseSpeakingEvent_parsesInfoIndexWhenPresent() {
        val json = JSONObject().put(
            "speaking_event",
            JSONObject()
                .put("event_id", "2-1-4")
                .put("label", "CNC")
                .put("speech_text", "This is the CNC machine.")
                .put("info_index", 1)
                .put("lap", 2)
        )
        val ev = ReemanMapProjection.parseSpeakingEvent(json)!!
        assertEquals("2-1-4", ev.eventId)
        assertEquals("CNC", ev.label)
        assertEquals("This is the CNC machine.", ev.speechText)
        assertEquals(1, ev.waypointIndex)
        assertEquals(2, ev.lap)
    }

    @Test
    fun shouldSpeakEvent_deduplicatesAndRespectsActiveChat() {
        val ev = SpeakingEvent("1-0-1", "Table", "This is the table.", 0, 1)
        assertTrue(ReemanMapProjection.shouldSpeakEvent(ev, null, isUserChatActive = false))
        assertFalse(ReemanMapProjection.shouldSpeakEvent(ev, "1-0-1", isUserChatActive = false))
        assertFalse(ReemanMapProjection.shouldSpeakEvent(ev, null, isUserChatActive = true))
        assertFalse(ReemanMapProjection.shouldSpeakEvent(null, null, isUserChatActive = false))
    }
}
