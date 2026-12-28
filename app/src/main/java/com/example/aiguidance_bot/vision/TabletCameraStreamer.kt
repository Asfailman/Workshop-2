package com.example.aiguidance_bot.vision

import android.graphics.Bitmap
import java.io.BufferedReader
import java.io.ByteArrayOutputStream
import java.io.InputStreamReader
import java.net.Inet4Address
import java.net.NetworkInterface
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/**
 * Lightweight MJPEG HTTP server running inside the User App on the robot's chest tablet.
 * Reuses CameraX frames from [HandGestureDetector] so the Admin App can view the live
 * tablet camera at `http://<TABLET_IP>:8090/video_feed` without opening a second camera.
 */
object TabletCameraStreamer {

    const val DEFAULT_PORT = 8090
    private const val MIN_FRAME_INTERVAL_MS = 100L
    private const val JPEG_QUALITY = 70
    private const val BOUNDARY = "damanframe"

    private val running = AtomicBoolean(false)
    private val activeClients = AtomicInteger(0)
    private val frameLock = Object()

    @Volatile
    private var serverSocket: ServerSocket? = null

    @Volatile
    private var executor: ExecutorService? = null

    @Volatile
    private var latestJpeg: ByteArray? = null

    @Volatile
    private var frameSequence = 0L

    @Volatile
    private var lastEncodedAtMs = 0L

    private val clientSockets = CopyOnWriteArrayList<Socket>()

    fun start(port: Int = DEFAULT_PORT): Boolean {
        if (running.get()) return true
        return try {
            val socket = ServerSocket(port).apply { reuseAddress = true }
            val pool = Executors.newCachedThreadPool()
            serverSocket = socket
            executor = pool
            running.set(true)

            pool.execute {
                while (running.get()) {
                    try {
                        val client = socket.accept()
                        pool.execute { handleClient(client) }
                    } catch (_: Throwable) {
                        if (!running.get()) break
                    }
                }
            }
            true
        } catch (_: Throwable) {
            running.set(false)
            false
        }
    }

    fun stop() {
        if (!running.getAndSet(false)) return
        try {
            serverSocket?.close()
        } catch (_: Throwable) {
        }
        serverSocket = null

        clientSockets.forEach { sock ->
            try {
                sock.close()
            } catch (_: Throwable) {
            }
        }
        clientSockets.clear()

        synchronized(frameLock) {
            frameLock.notifyAll()
        }
        executor?.shutdownNow()
        executor = null
        latestJpeg = null
    }

    fun isRunning(): Boolean = running.get()

    fun publishBitmap(bitmap: Bitmap) {
        if (!running.get() || activeClients.get() <= 0) return
        val now = System.currentTimeMillis()
        if (now - lastEncodedAtMs < MIN_FRAME_INTERVAL_MS) return
        lastEncodedAtMs = now

        val out = ByteArrayOutputStream()
        if (!bitmap.compress(Bitmap.CompressFormat.JPEG, JPEG_QUALITY, out)) return
        val bytes = out.toByteArray()

        synchronized(frameLock) {
            latestJpeg = bytes
            frameSequence++
            frameLock.notifyAll()
        }
    }

    fun getLocalIpAddress(): String? {
        return try {
            val interfaces = NetworkInterface.getNetworkInterfaces() ?: return null
            for (iface in interfaces) {
                if (!iface.isUp || iface.isLoopback) continue
                for (addr in iface.inetAddresses) {
                    if (!addr.isLoopbackAddress && addr is Inet4Address) {
                        return addr.hostAddress
                    }
                }
            }
            null
        } catch (_: Throwable) {
            null
        }
    }

    private fun handleClient(client: Socket) {
        clientSockets.add(client)
        try {
            client.soTimeout = 5_000
            val reader = BufferedReader(InputStreamReader(client.getInputStream()))
            val requestLine = reader.readLine().orEmpty()
            val path = requestLine.split(" ").getOrNull(1).orEmpty()

            val out = client.getOutputStream()
            if (path.startsWith("/video_feed")) {
                activeClients.incrementAndGet()
                try {
                    val header = (
                        "HTTP/1.1 200 OK\r\n" +
                            "Connection: close\r\n" +
                            "Cache-Control: no-store, no-cache, must-revalidate\r\n" +
                            "Pragma: no-cache\r\n" +
                            "Content-Type: multipart/x-mixed-replace; boundary=$BOUNDARY\r\n\r\n"
                        ).toByteArray(Charsets.US_ASCII)
                    out.write(header)
                    out.flush()

                    var lastSentSeq = -1L
                    while (running.get() && !client.isClosed) {
                        var frameBytes: ByteArray?
                        synchronized(frameLock) {
                            while (running.get() && frameSequence == lastSentSeq) {
                                frameLock.wait(500L)
                            }
                            frameBytes = latestJpeg
                            lastSentSeq = frameSequence
                        }
                        val bytes = frameBytes ?: continue
                        val partHeader = (
                            "--$BOUNDARY\r\n" +
                                "Content-Type: image/jpeg\r\n" +
                                "Content-Length: ${bytes.size}\r\n\r\n"
                            ).toByteArray(Charsets.US_ASCII)
                        out.write(partHeader)
                        out.write(bytes)
                        out.write("\r\n".toByteArray(Charsets.US_ASCII))
                        out.flush()
                    }
                } finally {
                    activeClients.decrementAndGet()
                }
            } else {
                val html = """
                    <!DOCTYPE html>
                    <html>
                    <head>
                      <meta name="viewport" content="width=device-width,initial-scale=1.0">
                      <style>
                        html,body{margin:0;padding:0;width:100%;height:100%;background:#000;overflow:hidden;}
                        img{width:100%;height:100%;object-fit:contain;display:block;}
                      </style>
                    </head>
                    <body><img src="/video_feed" alt="Robot Camera" /></body>
                    </html>
                """.trimIndent().toByteArray(Charsets.UTF_8)
                val responseHeader = (
                    "HTTP/1.1 200 OK\r\n" +
                        "Connection: close\r\n" +
                        "Content-Type: text/html; charset=utf-8\r\n" +
                        "Content-Length: ${html.size}\r\n\r\n"
                    ).toByteArray(Charsets.US_ASCII)
                out.write(responseHeader)
                out.write(html)
                out.flush()
            }
        } catch (_: Throwable) {
            // Client disconnected
        } finally {
            clientSockets.remove(client)
            try {
                client.close()
            } catch (_: Throwable) {
            }
        }
    }
}
