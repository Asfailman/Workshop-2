package com.example.aiguidance_bot.telemetry

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class ReemanMapProjectionTest {

    private val sampleMeta = ReemanMapMetadata(
        width = 320,
        height = 224,
        resolutionMPerPx = 0.05f,
        originX = -8.0f,
        originY = -5.0f,
        imageBase64 = "AAA"
    )

    @Test
    fun `worldToImagePixel and imagePixelToWorld round-trip accurately`() {
        val (px, py) = ReemanMapProjection.worldToImagePixel(0.0f, 0.0f, sampleMeta)!!
        assertEquals(160f, px, 0.01f)
        assertEquals(124f, py, 0.01f) // height - (0 - (-5)) / 0.05 = 224 - 100

        val (wx, wy) = ReemanMapProjection.imagePixelToWorld(px, py, sampleMeta)!!
        assertEquals(0.0f, wx, 0.01f)
        assertEquals(0.0f, wy, 0.01f)
    }

    @Test
    fun `worldToImagePixel maps origin to bottom-left pixel and round-trips arbitrary points`() {
        val (originPx, originPy) = ReemanMapProjection.worldToImagePixel(-8.0f, -5.0f, sampleMeta)!!
        assertEquals(0.0f, originPx, 0.001f)
        assertEquals(224.0f, originPy, 0.001f)

        val (wx, wy) = ReemanMapProjection.imagePixelToWorld(42.5f, 77.25f, sampleMeta)!!
        val (roundTripPx, roundTripPy) = ReemanMapProjection.worldToImagePixel(wx, wy, sampleMeta)!!
        assertEquals(42.5f, roundTripPx, 0.01f)
        assertEquals(77.25f, roundTripPy, 0.01f)
    }

    @Test
    fun `invalid metadata returns null instead of dividing by zero`() {
        val zeroRes = sampleMeta.copy(resolutionMPerPx = 0.0f)
        val negativeRes = sampleMeta.copy(resolutionMPerPx = -0.05f)
        val nanRes = sampleMeta.copy(resolutionMPerPx = Float.NaN)
        val zeroWidth = sampleMeta.copy(width = 0)
        val negativeHeight = sampleMeta.copy(height = -10)

        for (bad in listOf(zeroRes, negativeRes, nanRes, zeroWidth, negativeHeight)) {
            assertNull(ReemanMapProjection.worldToImagePixel(1f, 1f, bad))
            assertNull(ReemanMapProjection.imagePixelToWorld(10f, 10f, bad))
        }
    }

    @Test
    fun `parseMapJson handles direct reeman map json`() {
        val json = JSONObject(
            """
            {
              "width": 320,
              "height": 224,
              "resolution": 0.05,
              "origin_x": -8.0,
              "origin_y": -5.0,
              "image_url": "data:image/png;base64,iVBORw0KGgo="
            }
            """.trimIndent()
        )

        val meta = ReemanMapProjection.parseMapJson(json)
        assertNotNull(meta)
        meta!!
        assertEquals(320, meta.width)
        assertEquals(224, meta.height)
        assertEquals(0.05f, meta.resolutionMPerPx, 0.0001f)
        assertEquals(-8.0f, meta.originX, 0.0001f)
        assertEquals(-5.0f, meta.originY, 0.0001f)
        assertEquals("iVBORw0KGgo=", meta.imageBase64)
    }

    @Test
    fun `parseMapJson handles backend map wrapper json`() {
        val json = JSONObject(
            """
            {
              "map": {
                "width": 640,
                "height": 480,
                "resolution": 0.025,
                "origin_x": -10.5,
                "origin_y": -6.25,
                "image_url": "data:image/png;base64,XYZ123"
              }
            }
            """.trimIndent()
        )

        val meta = ReemanMapProjection.parseMapJson(json)
        assertNotNull(meta)
        meta!!
        assertEquals(640, meta.width)
        assertEquals(480, meta.height)
        assertEquals(0.025f, meta.resolutionMPerPx, 0.0001f)
        assertEquals(-10.5f, meta.originX, 0.0001f)
        assertEquals(-6.25f, meta.originY, 0.0001f)
        assertEquals("XYZ123", meta.imageBase64)
    }

    @Test
    fun `parseMapJson returns null when required dimensions or resolution are missing or invalid`() {
        val missingResolution = JSONObject("""{"width": 320, "height": 224}""")
        val zeroResolution = JSONObject("""{"width": 320, "height": 224, "resolution": 0.0}""")
        val negativeResolution = JSONObject("""{"width": 320, "height": 224, "resolution": -0.05}""")
        val missingWidth = JSONObject("""{"height": 224, "resolution": 0.05}""")
        val zeroHeight = JSONObject("""{"width": 320, "height": 0, "resolution": 0.05}""")
        val wrappedInvalid = JSONObject("""{"map": {"width": 320, "height": 224}}""")
        val nullMap = JSONObject("""{"map": null}""")

        for (bad in listOf(missingResolution, zeroResolution, negativeResolution, missingWidth, zeroHeight, wrappedInvalid, nullMap)) {
            assertNull(ReemanMapProjection.parseMapJson(bad))
        }
    }

    @Test
    fun `stripDataUriPrefix strips data uri prefix cleanly`() {
        assertEquals(
            "iVBORw0KGgo=",
            ReemanMapProjection.stripDataUriPrefix("data:image/png;base64,iVBORw0KGgo=")
        )
        assertEquals(
            "ABC123==",
            ReemanMapProjection.stripDataUriPrefix("data:image/jpeg;base64,ABC123==")
        )
        assertEquals(
            "XYZ",
            ReemanMapProjection.stripDataUriPrefix("DATA:application/octet-stream;charset=utf-8;base64,XYZ")
        )
        assertEquals(
            "RAWBASE64",
            ReemanMapProjection.stripDataUriPrefix("RAWBASE64")
        )
        assertEquals(
            "",
            ReemanMapProjection.stripDataUriPrefix("")
        )
    }

    @Test
    fun `parseSavedMaps parses active backup and fallback display names`() {
        val json = JSONObject(
            """
            {
              "active_map": "map_001",
              "maps": [
                {
                  "id": "map_001",
                  "name": "map_001",
                  "alias": "AI Lab 4",
                  "is_active": true,
                  "width": 320,
                  "height": 224,
                  "resolution": 0.05,
                  "has_backup": true,
                  "saved_at": "2026-12-23T04:00:00Z",
                  "source": "both"
                },
                {
                  "id": "abcdef1234567890",
                  "name": "abcdef1234567890",
                  "alias": "",
                  "is_active": false,
                  "width": 200,
                  "height": 180,
                  "resolution": 0.05,
                  "has_backup": false,
                  "source": "robot"
                },
                {
                  "alias": "MissingId"
                }
              ]
            }
            """.trimIndent()
        )
        val maps = ReemanMapProjection.parseSavedMaps(json)
        assertEquals(2, maps.size)
        assertEquals("AI Lab 4", maps[0].displayName())
        assertEquals(true, maps[0].isActive)
        assertEquals(true, maps[0].hasBackup)
        assertEquals("both", maps[0].source)
        assertEquals("abcdef1234567890", maps[1].id)
        assertEquals("abcdef1234567890", maps[1].displayName())
        assertEquals("robot", maps[1].source)
    }
}
