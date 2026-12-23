package com.example.aiguidance_bot.telemetry

import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

class DamanRobotControllerMapTest {

    private val controller = DamanRobotController(
        baseUrl = "http://192.168.0.238",
        backendBaseUrl = "http://127.0.0.1:8000"
    )

    @Test
    fun `parseCoordinatesList parses valid coordinate pairs`() {
        val json = JSONObject("""{"coordinates": [[1.2, 3.4], [5.6, 7.8]]}""")

        val result = controller.parseCoordinatesList(json)

        assertEquals(2, result.size)
        assertEquals(1.2f, result[0].first, 0.0001f)
        assertEquals(3.4f, result[0].second, 0.0001f)
        assertEquals(5.6f, result[1].first, 0.0001f)
        assertEquals(7.8f, result[1].second, 0.0001f)
    }

    @Test
    fun `parseCoordinatesList returns empty list when coordinates is missing, null, or not an array`() {
        assertEquals(emptyList<Pair<Float, Float>>(), controller.parseCoordinatesList(JSONObject("{}")))
        assertEquals(emptyList<Pair<Float, Float>>(), controller.parseCoordinatesList(JSONObject("""{"coordinates": null}""")))
        assertEquals(emptyList<Pair<Float, Float>>(), controller.parseCoordinatesList(JSONObject("""{"coordinates": "bad"}""")))
        assertEquals(emptyList<Pair<Float, Float>>(), controller.parseCoordinatesList(JSONObject("""{"coordinates": {}}""")))
    }

    @Test
    fun `parseCoordinatesList skips malformed and non-finite entries`() {
        val coords = JSONArray()
            .put(JSONArray().put(1.25).put(2.5))
            .put(JSONArray().put(9.9)) // too short
            .put(JSONArray()) // empty
            .put("not_an_array")
            .put(123)
            .put(JSONObject.NULL)
            .put(JSONArray().put("abc").put(2.0)) // non-numeric string
            .put(JSONArray().put(JSONObject.NULL).put(4.0)) // null component
            .put(JSONArray().put("NaN").put(1.0)) // NaN string
            .put(JSONArray().put(1.0).put("Infinity")) // Infinity string
            .put(JSONArray().put(1e40).put(1.0)) // overflows Float to +Infinity
            .put(JSONArray().put(1.0).put(-1e40)) // overflows Float to -Infinity
            .put(JSONArray().put(-3.5).put(4.75))

        val json = JSONObject().put("coordinates", coords)
        val result = controller.parseCoordinatesList(json)

        assertEquals(2, result.size)
        assertEquals(1.25f, result[0].first, 0.0001f)
        assertEquals(2.5f, result[0].second, 0.0001f)
        assertEquals(-3.5f, result[1].first, 0.0001f)
        assertEquals(4.75f, result[1].second, 0.0001f)
    }

    @Test
    fun `map laser walls mode and save endpoints hit direct Reeman URL when direct bridge configured`() = runBlocking {
        val requests = mutableListOf<Triple<String, String, String>>()
        val server = startMockServer(requests) { method, path, _ ->
            when {
                method == "GET" && path == "/reeman/map" ->
                    """{"width":100,"height":80,"resolution":0.05,"origin_x":-2.5,"origin_y":-2.0,"image_url":"data:image/png;base64,QUJD"}"""
                method == "GET" && path == "/reeman/laser" ->
                    """{"coordinates":[[0.5,1.0],[1.5,-0.5]]}"""
                method == "GET" && path == "/reeman/restrict_layer" ->
                    """{"coordinates":[[2.0,2.0],[2.0,4.0]]}"""
                method == "GET" && path == "/reeman/android_target" ->
                    """{"charging_pile":["-1.04","5.57","-81.58"]}"""
                else -> """{"status":"ok"}"""
            }
        }

        try {
            val directController = DamanRobotController(
                baseUrl = "http://127.0.0.1:${server.localPort}",
                backendBaseUrl = "http://127.0.0.1:1"
            )

            val mapRes = directController.fetchReemanMap()
            assertTrue("fetchReemanMap failed: ${mapRes.exceptionOrNull()}", mapRes.isSuccess)
            assertEquals(100, mapRes.getOrThrow().width)
            assertEquals("QUJD", mapRes.getOrThrow().imageBase64)

            val laserRes = directController.fetchReemanLaser()
            assertTrue(laserRes.isSuccess)
            assertEquals(listOf(0.5f to 1.0f, 1.5f to -0.5f), laserRes.getOrThrow())

            val wallsRes = directController.fetchReemanWalls()
            assertTrue(wallsRes.isSuccess)
            assertEquals(listOf(2.0f to 2.0f, 2.0f to 4.0f), wallsRes.getOrThrow())

            assertTrue(directController.setReemanMode(1).isSuccess)
            assertTrue(directController.saveReemanMap().isSuccess)
            assertTrue(directController.saveReemanPosition("Point_A", 1.25, -0.5, 90.0).isSuccess)

            assertEquals(
                listOf(
                    "GET /reeman/map",
                    "GET /reeman/laser",
                    "GET /reeman/restrict_layer",
                    "POST /cmd/set_mode",
                    "POST /cmd/save_map",
                    "GET /reeman/android_target",
                    "POST /cmd/android_target"
                ),
                requests.map { "${it.first} ${it.second}" }
            )
            val modePayload = JSONObject(requests[3].third)
            assertEquals(1, modePayload.getInt("mode"))

            val posPayload = JSONObject(requests[6].third)
            assertTrue(posPayload.has("charging_pile"))
            val arr = posPayload.getJSONArray("Point_A")
            assertEquals("1.25", arr.getString(0))
            assertEquals("-0.50", arr.getString(1))
            assertEquals("90.00", arr.getString(2))
        } finally {
            server.close()
        }
    }

    @Test
    fun `map laser walls mode and save endpoints fall back to backend when direct unreachable`() = runBlocking {
        val requests = mutableListOf<Triple<String, String, String>>()
        val backendServer = startMockServer(requests) { method, path, _ ->
            when {
                method == "GET" && path == "/api/v1/robot/map" ->
                    """{"map":{"width":200,"height":150,"resolution":0.05,"origin_x":-5.0,"origin_y":-3.0,"image_url":"XYZ"}}"""
                method == "GET" && path == "/api/v1/robot/laser" ->
                    """{"coordinates":[[3.0,4.0]]}"""
                method == "GET" && path == "/api/v1/robot/walls" ->
                    """{"coordinates":[[1.0,1.0],[1.0,2.0]]}"""
                else -> """{"status":"ok"}"""
            }
        }

        try {
            val fallbackController = DamanRobotController(
                baseUrl = "https://example.ngrok-free.dev",
                backendBaseUrl = "http://127.0.0.1:${backendServer.localPort}"
            )

            val mapRes = fallbackController.fetchReemanMap()
            assertTrue("fetchReemanMap backend failed: ${mapRes.exceptionOrNull()}", mapRes.isSuccess)
            assertEquals(200, mapRes.getOrThrow().width)
            assertEquals("XYZ", mapRes.getOrThrow().imageBase64)

            assertEquals(listOf(3.0f to 4.0f), fallbackController.fetchReemanLaser().getOrThrow())
            assertEquals(listOf(1.0f to 1.0f, 1.0f to 2.0f), fallbackController.fetchReemanWalls().getOrThrow())
            assertTrue(fallbackController.setReemanMode(2).isSuccess)
            assertTrue(fallbackController.saveReemanMap().isSuccess)
            assertTrue(fallbackController.saveReemanPosition("Lobby", 2.0, 3.5, 45.0).isSuccess)

            assertEquals(
                listOf(
                    "GET /api/v1/robot/map",
                    "GET /api/v1/robot/laser",
                    "GET /api/v1/robot/walls",
                    "POST /api/v1/robot/mode",
                    "POST /api/v1/robot/map/save",
                    "POST /api/v1/robot/positions"
                ),
                requests.map { "${it.first} ${it.second}" }
            )
            val posBody = JSONObject(requests[5].third)
            assertEquals("Lobby", posBody.getString("name"))
            assertEquals(2.0, posBody.getDouble("x"), 0.0001)
            assertEquals(3.5, posBody.getDouble("y"), 0.0001)
            assertEquals(45.0, posBody.getDouble("theta_deg"), 0.0001)
        } finally {
            backendServer.close()
        }
    }

    @Test
    fun `setReemanMode and saveReemanPosition validate inputs locally`() = runBlocking {
        assertTrue(controller.setReemanMode(0).isFailure)
        assertTrue(controller.setReemanMode(3).isFailure)
        assertTrue(controller.saveReemanPosition("   ", 1.0, 2.0, 0.0).isFailure)
        assertTrue(controller.saveReemanPosition("Dock", Double.NaN, 2.0, 0.0).isFailure)
    }

    @Test
    fun `parseSpeakingInfoPoints parses valid entries and skips malformed`() {
        val arr = JSONArray()
            .put(
                JSONObject()
                    .put("name", "Table 1")
                    .put("x", 1.5)
                    .put("y", -2.25)
                    .put("speech_text", "This is the reception table.")
                    .put("trigger_radius_m", 1.8)
            )
            .put(
                JSONObject()
                    .put("x", 3.0)
                    .put("y", 4.0)
                    .put("speech_text", "Default name and radius.")
            )
            .put(
                JSONObject()
                    .put("name", "BadCoords")
                    .put("x", "NaN")
                    .put("y", 1.0)
                    .put("speech_text", "Invalid.")
            )
            .put(
                JSONObject()
                    .put("name", "EmptySpeech")
                    .put("x", 0.5)
                    .put("y", 0.5)
                    .put("speech_text", "   ")
            )

        val parsed = DamanRobotController.parseSpeakingInfoPoints(arr)

        assertEquals(2, parsed.size)
        assertEquals("Table 1", parsed[0].name)
        assertEquals(1.5, parsed[0].x, 0.0001)
        assertEquals(-2.25, parsed[0].y, 0.0001)
        assertEquals("This is the reception table.", parsed[0].speechText)
        assertEquals(1.8, parsed[0].triggerRadiusM, 0.0001)

        assertEquals("Info 2", parsed[1].name)
        assertEquals(1.2, parsed[1].triggerRadiusM, 0.0001)
        assertEquals(emptyList<SpeakingInfoPoint>(), DamanRobotController.parseSpeakingInfoPoints(null))
    }

    @Test
    fun `speaking tour v2 save fetch clear and startSpeakingTour serialize path_points and info_points`() = runBlocking {
        val requests = mutableListOf<Triple<String, String, String>>()
        val server = startMockServer(requests) { method, path, _ ->
            when {
                method == "GET" && path == "/api/v1/robot/reeman/speaking-tour" ->
                    """{"path_points":[{"name":"P1","x":1.0,"y":2.0,"theta_deg":0.0},{"name":"P2","x":3.0,"y":2.0,"theta_deg":90.0}],"info_points":[{"name":"Table","x":1.5,"y":2.2,"speech_text":"This is the table.","trigger_radius_m":1.4}]}"""
                else -> """{"status":"ok"}"""
            }
        }
        try {
            val tourController = DamanRobotController(
                baseUrl = "http://127.0.0.1:1",
                backendBaseUrl = "http://127.0.0.1:${server.localPort}"
            )
            val pathPoints = listOf(
                ReemanSavedPosition("P1", 1.0, 2.0, 0.0),
                ReemanSavedPosition("P2", 3.0, 2.0, 90.0)
            )
            val infoPoints = listOf(
                SpeakingInfoPoint("Table", 1.5, 2.2, "This is the table.", triggerRadiusM = 1.4)
            )

            assertTrue(tourController.saveSpeakingTour(pathPoints, infoPoints).isSuccess)
            val fetched = tourController.fetchSpeakingTour()
            assertTrue(fetched.isSuccess)
            val tourData: SpeakingTourData = fetched.getOrThrow()
            assertEquals(2, tourData.pathPoints.size)
            assertEquals("P1", tourData.pathPoints[0].name)
            assertEquals(1, tourData.infoPoints.size)
            assertEquals("Table", tourData.infoPoints[0].name)
            assertEquals("This is the table.", tourData.infoPoints[0].speechText)
            assertEquals(1.4, tourData.infoPoints[0].triggerRadiusM, 0.0001)

            assertTrue(tourController.startSpeakingTour(pathPoints, infoPoints).isSuccess)
            assertTrue(tourController.startReemanLoop(pathPoints).isSuccess)
            assertTrue(tourController.clearSpeakingTour().isSuccess)

            assertEquals(
                listOf(
                    "POST /api/v1/robot/reeman/speaking-tour",
                    "GET /api/v1/robot/reeman/speaking-tour",
                    "POST /api/v1/robot/reeman/loop/start",
                    "POST /api/v1/robot/reeman/loop/start",
                    "DELETE /api/v1/robot/reeman/speaking-tour"
                ),
                requests.map { "${it.first} ${it.second}" }
            )

            val saveBody = JSONObject(requests[0].third)
            assertEquals(2, saveBody.getJSONArray("path_points").length())
            assertEquals(1, saveBody.getJSONArray("info_points").length())
            assertEquals("This is the table.", saveBody.getJSONArray("info_points").getJSONObject(0).getString("speech_text"))
            assertEquals(1.4, saveBody.getJSONArray("info_points").getJSONObject(0).getDouble("trigger_radius_m"), 0.0001)

            val startSpeakBody = JSONObject(requests[2].third)
            assertEquals("speaking", startSpeakBody.getString("mode"))
            assertEquals(2, startSpeakBody.getJSONArray("points").length())
            assertEquals(1, startSpeakBody.getJSONArray("info_points").length())

            val startLoopBody = JSONObject(requests[3].third)
            assertEquals("loop", startLoopBody.optString("mode", "loop"))
            assertEquals(2, startLoopBody.getJSONArray("points").length())
            assertEquals(false, startLoopBody.has("info_points"))
        } finally {
            server.close()
        }
    }

    @Test
    fun `routePreferenceCache skips direct after failure and recovers after cooldown`() {
        var nowMs = 1_000L
        val cache = RoutePreferenceCache(cooldownMs = 15_000L, clockMs = { nowMs })
        assertEquals(false, cache.preferBackend())
        assertEquals("Direct", cache.currentLabel())

        cache.recordDirectResult(success = false)
        assertEquals(true, cache.preferBackend())
        assertEquals("Backend", cache.currentLabel())

        nowMs += 14_999L
        assertEquals(true, cache.preferBackend())

        nowMs += 1L
        assertEquals(false, cache.preferBackend())
        assertEquals("Direct", cache.currentLabel())

        cache.recordDirectResult(success = false)
        assertEquals(true, cache.preferBackend())
        cache.recordDirectResult(success = true)
        assertEquals(false, cache.preferBackend())
    }

    @Test
    fun `saveNamedReemanMap and renameReemanMap reject blank input`() = runBlocking {
        val controller = DamanRobotController(
            baseUrl = "http://127.0.0.1:1",
            backendBaseUrl = "http://127.0.0.1:1"
        )
        assertTrue(controller.saveNamedReemanMap("   ").exceptionOrNull() is IllegalArgumentException)
        assertTrue(controller.renameReemanMap(" ", "AI Lab 2").exceptionOrNull() is IllegalArgumentException)
        assertTrue(controller.renameReemanMap("map_1", "  ").exceptionOrNull() is IllegalArgumentException)
        assertTrue(controller.applyReemanMap("  ").exceptionOrNull() is IllegalArgumentException)
        assertTrue(controller.deleteReemanMap("  ").exceptionOrNull() is IllegalArgumentException)
    }

    private fun startMockServer(
        requests: MutableList<Triple<String, String, String>>,
        responder: (method: String, path: String, body: String) -> String
    ): ServerSocket {
        val server = ServerSocket(0, 10, InetAddress.getByName("127.0.0.1"))
        val running = AtomicBoolean(true)
        thread(isDaemon = true) {
            while (running.get() && !server.isClosed) {
                try {
                    val socket = server.accept()
                    socket.use { s ->
                        val reader = BufferedReader(InputStreamReader(s.getInputStream()))
                        val requestLine = reader.readLine().orEmpty()
                        val parts = requestLine.split(" ")
                        val method = parts.getOrNull(0).orEmpty()
                        val path = parts.getOrNull(1).orEmpty()
                        var contentLength = 0
                        while (true) {
                            val line = reader.readLine() ?: break
                            if (line.isEmpty()) break
                            if (line.startsWith("Content-Length:", ignoreCase = true)) {
                                contentLength = line.substringAfter(":").trim().toIntOrNull() ?: 0
                            }
                        }
                        val bodyChars = CharArray(contentLength)
                        var readTotal = 0
                        while (readTotal < contentLength) {
                            val r = reader.read(bodyChars, readTotal, contentLength - readTotal)
                            if (r <= 0) break
                            readTotal += r
                        }
                        val reqBody = String(bodyChars, 0, readTotal)
                        synchronized(requests) { requests.add(Triple(method, path, reqBody)) }

                        val respBody = responder(method, path, reqBody)
                        val response = "HTTP/1.1 200 OK\r\n" +
                            "Content-Type: application/json\r\n" +
                            "Content-Length: ${respBody.toByteArray().size}\r\n" +
                            "Connection: close\r\n\r\n" +
                            respBody
                        s.getOutputStream().write(response.toByteArray())
                        s.getOutputStream().flush()
                    }
                } catch (_: Exception) {
                    running.set(false)
                }
            }
        }
        return server
    }
}
