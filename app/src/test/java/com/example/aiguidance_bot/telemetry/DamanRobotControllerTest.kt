package com.example.aiguidance_bot.telemetry

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

class DamanRobotControllerTest {

    @Test
    fun summonAndReturn_fallBackToSimulatorBridge_whenBackendUnreachable() = runBlocking {
        val hitPaths = mutableListOf<String>()
        val server = ServerSocket(0, 10, InetAddress.getByName("127.0.0.1"))
        val running = AtomicBoolean(true)

        val serverThread = thread(isDaemon = true) {
            while (running.get()) {
                try {
                    val socket = server.accept()
                    socket.use { s ->
                        val reader = BufferedReader(InputStreamReader(s.getInputStream()))
                        val requestLine = reader.readLine().orEmpty()
                        val path = requestLine.split(" ").getOrNull(1).orEmpty()
                        while (true) {
                            val line = reader.readLine() ?: break
                            if (line.isEmpty()) break
                        }
                        synchronized(hitPaths) { hitPaths.add(path) }
                        val body = """{"status":"ok","path":"$path"}"""
                        val response = "HTTP/1.1 200 OK\r\n" +
                            "Content-Type: application/json\r\n" +
                            "Content-Length: ${body.toByteArray().size}\r\n" +
                            "Connection: close\r\n\r\n" +
                            body
                        s.getOutputStream().write(response.toByteArray())
                        s.getOutputStream().flush()
                    }
                } catch (_: Exception) {
                }
            }
        }

        try {
            val controller = DamanRobotController(
                baseUrl = "http://127.0.0.1:${server.localPort}",
                backendBaseUrl = "http://127.0.0.1:1",
                simulationMode = true
            )

            val summonRes = controller.summonRobotToUser(
                bearingDeg = 15.0,
                estimatedDistanceCm = 95.0,
                stopDistanceCm = 15.0
            )
            assertTrue("Expected summon fallback to succeed: ${summonRes.exceptionOrNull()}", summonRes.isSuccess)

            val returnRes = controller.returnToPatrolPath(resumePatrol = true)
            assertTrue("Expected return fallback to succeed: ${returnRes.exceptionOrNull()}", returnRes.isSuccess)

            assertEquals(listOf("/sim/summon", "/sim/return"), hitPaths)
        } finally {
            running.set(false)
            server.close()
            serverThread.join(500)
        }
    }

    @Test
    fun stopBackendRobot_postsToBackendStopEndpoint() = runBlocking {
        val hitPaths = mutableListOf<String>()
        val server = ServerSocket(0, 10, InetAddress.getByName("127.0.0.1"))
        val running = AtomicBoolean(true)

        val serverThread = thread(isDaemon = true) {
            while (running.get()) {
                try {
                    val socket = server.accept()
                    socket.use { s ->
                        val reader = BufferedReader(InputStreamReader(s.getInputStream()))
                        val requestLine = reader.readLine().orEmpty()
                        val path = requestLine.split(" ").getOrNull(1).orEmpty()
                        while (true) {
                            val line = reader.readLine() ?: break
                            if (line.isEmpty()) break
                        }
                        synchronized(hitPaths) { hitPaths.add(path) }
                        val body = """{"status":"ok","path":"$path"}"""
                        val response = "HTTP/1.1 200 OK\r\n" +
                            "Content-Type: application/json\r\n" +
                            "Content-Length: ${body.toByteArray().size}\r\n" +
                            "Connection: close\r\n\r\n" +
                            body
                        s.getOutputStream().write(response.toByteArray())
                        s.getOutputStream().flush()
                    }
                } catch (_: Exception) {
                }
            }
        }

        try {
            val controller = DamanRobotController(
                baseUrl = "http://127.0.0.1:1",
                backendBaseUrl = "http://127.0.0.1:${server.localPort}",
                simulationMode = false
            )

            val res = controller.stopBackendRobot()
            assertTrue("Expected stopBackendRobot to succeed: ${res.exceptionOrNull()}", res.isSuccess)
            assertEquals(listOf("/api/v1/robot/stop"), hitPaths)
        } finally {
            running.set(false)
            server.close()
            serverThread.join(500)
        }
    }
}
