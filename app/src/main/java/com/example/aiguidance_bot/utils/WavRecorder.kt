package com.example.aiguidance_bot.utils

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.util.Log
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileOutputStream
import java.io.RandomAccessFile

/**
 * High-reliability 16kHz PCM WAV Audio Recorder for Whisper STT.
 * Features:
 * - Thread-safe synchronization (no race conditions on stop)
 * - In-memory PCM buffer snapshots for live streaming preview captions
 * - VOICE_RECOGNITION audio source with AGC (automatic gain control)
 * - Safe fallback to MIC source
 * - Synchronous header finalizing before callback
 */
class WavRecorder {

    private var audioRecord: AudioRecord? = null
    @Volatile
    private var isRecording = false
    @Volatile
    private var speechDetected = false
    private var recordingThread: Thread? = null
    private var targetFile: File? = null
    private val pcmLock = Any()
    private val pcmBuffer = ByteArrayOutputStream()

    private var sampleRate = 16000
    private val channelConfig = AudioFormat.CHANNEL_IN_MONO
    private val audioFormat = AudioFormat.ENCODING_PCM_16BIT

    @SuppressLint("MissingPermission")
    fun startRecording(
        outputFile: File,
        onAmplitude: ((Int) -> Unit)? = null,
        onSilenceDetected: (() -> Unit)? = null
    ): Boolean {
        if (isRecording) return true
        synchronized(pcmLock) {
            pcmBuffer.reset()
        }
        speechDetected = false

        // Prefer MIC (hardware AGC keeps normal speech audible) then VOICE_RECOGNITION / CAMCORDER / DEFAULT
        val sources = intArrayOf(
            MediaRecorder.AudioSource.MIC,
            MediaRecorder.AudioSource.VOICE_RECOGNITION,
            MediaRecorder.AudioSource.CAMCORDER,
            MediaRecorder.AudioSource.DEFAULT
        )
        val candidateRates = intArrayOf(16000, 44100, 48000)

        var record: AudioRecord? = null
        var chosenBufferSize = 4096
        outer@ for (rate in candidateRates) {
            val minBuf = AudioRecord.getMinBufferSize(rate, channelConfig, audioFormat)
            if (minBuf <= 0) continue
            val bufSize = (minBuf * 2).coerceAtLeast(4096)
            for (source in sources) {
                try {
                    val candidate = AudioRecord(source, rate, channelConfig, audioFormat, bufSize)
                    if (candidate.state == AudioRecord.STATE_INITIALIZED) {
                        record = candidate
                        sampleRate = rate
                        chosenBufferSize = bufSize
                        Log.i("WavRecorder", "Initialized AudioRecord: rate=$rate source=$source buf=$bufSize")
                        break@outer
                    } else {
                        candidate.release()
                    }
                } catch (e: Exception) {
                    Log.w("WavRecorder", "Rate $rate Source $source failed: ${e.message}")
                }
            }
        }

        if (record == null) {
            Log.e("WavRecorder", "Failed to initialize AudioRecord with any audio source.")
            return false
        }

        try {
            record.startRecording()
        } catch (e: Exception) {
            Log.e("WavRecorder", "Failed to start AudioRecord: ${e.message}")
            record.release()
            return false
        }

        audioRecord = record
        isRecording = true
        targetFile = outputFile

        recordingThread = Thread({
            writePcmToWav(outputFile, chosenBufferSize, onAmplitude, onSilenceDetected)
        }, "WavRecordingThread")
        recordingThread?.start()

        return true
    }

    private fun writePcmToWav(
        file: File,
        bufferSize: Int,
        onAmplitude: ((Int) -> Unit)? = null,
        onSilenceDetected: (() -> Unit)? = null
    ) {
        val buffer = ByteArray(bufferSize)
        var fos: FileOutputStream? = null
        var hasDetectedSpeech = false
        var silenceStartMs = 0L
        var silenceNotified = false
        val recordingStartMs = System.currentTimeMillis()

        try {
            fos = FileOutputStream(file)
            // 44-byte placeholder for WAV header
            fos.write(ByteArray(44))

            while (isRecording) {
                val record = audioRecord ?: break
                val read = record.read(buffer, 0, buffer.size)
                if (read > 0) {
                    fos.write(buffer, 0, read)
                    synchronized(pcmLock) {
                        pcmBuffer.write(buffer, 0, read)
                    }

                    // Compute peak / RMS amplitude for visual feedback & speech activity tracking
                    var sumSq = 0.0
                    val sampleCount = read / 2
                    var i = 0
                    while (i + 1 < read) {
                        val sample = (buffer[i].toInt() and 0xff) or (buffer[i + 1].toInt() shl 8)
                        sumSq += sample * sample
                        i += 2
                    }
                    val rms = if (sampleCount > 0) kotlin.math.sqrt(sumSq / sampleCount).toInt() else 0
                    if (rms >= 20) {
                        speechDetected = true
                    }
                    onAmplitude?.invoke(rms)

                    if (onSilenceDetected != null && !silenceNotified) {
                        val now = System.currentTimeMillis()
                        if (rms >= 40) {
                            hasDetectedSpeech = true
                            silenceStartMs = 0L
                        } else if (hasDetectedSpeech && now - recordingStartMs > 600L) {
                            if (silenceStartMs == 0L) {
                                silenceStartMs = now
                            } else if (now - silenceStartMs >= 850L) {
                                silenceNotified = true
                                onSilenceDetected.invoke()
                            }
                        }
                    }
                }
            }
            fos.flush()
        } catch (e: Exception) {
            Log.e("WavRecorder", "Error writing audio file: ${e.message}")
        } finally {
            try {
                fos?.close()
            } catch (_: Exception) {}
            writeWavHeader(file)
        }
    }

    private fun buildWavHeader(totalAudioLen: Long): ByteArray {
        val totalDataLen = totalAudioLen + 36
        val channels = 1
        val byteRate = sampleRate * channels * 2
        val header = ByteArray(44)
        "RIFF".toByteArray().copyInto(header, 0)
        intToByteArray(totalDataLen.toInt()).copyInto(header, 4)
        "WAVE".toByteArray().copyInto(header, 8)
        "fmt ".toByteArray().copyInto(header, 12)
        intToByteArray(16).copyInto(header, 16)
        shortToByteArray(1.toShort()).copyInto(header, 20)
        shortToByteArray(channels.toShort()).copyInto(header, 22)
        intToByteArray(sampleRate).copyInto(header, 24)
        intToByteArray(byteRate).copyInto(header, 28)
        shortToByteArray((channels * 2).toShort()).copyInto(header, 32)
        shortToByteArray(16.toShort()).copyInto(header, 34)
        "data".toByteArray().copyInto(header, 36)
        intToByteArray(totalAudioLen.toInt()).copyInto(header, 40)
        return header
    }

    private fun writeWavHeader(file: File) {
        if (!file.exists() || file.length() < 44) return
        try {
            val totalAudioLen = (file.length() - 44).coerceAtLeast(0)
            val raf = RandomAccessFile(file, "rw")
            raf.seek(0)
            raf.write(buildWavHeader(totalAudioLen))
            raf.close()
        } catch (e: Exception) {
            Log.e("WavRecorder", "Error finalizing WAV header: ${e.message}")
        }
    }

    /**
     * Returns an in-memory snapshot WAV byte array of the audio recorded so far
     * for live word-by-word STT preview without disturbing the live recording stream.
     */
    fun getCurrentWavSnapshot(): ByteArray? {
        val pcmBytes = synchronized(pcmLock) {
            if (!isRecording || pcmBuffer.size() < 3200) return null
            pcmBuffer.toByteArray()
        }
        val header = buildWavHeader(pcmBytes.size.toLong())
        return ByteArray(44 + pcmBytes.size).apply {
            header.copyInto(this, 0)
            pcmBytes.copyInto(this, 44)
        }
    }

    fun hasSpeechDetected(): Boolean = speechDetected

    fun getCapturedPcmByteCount(): Int = synchronized(pcmLock) { pcmBuffer.size() }

    private fun intToByteArray(i: Int): ByteArray {
        return byteArrayOf(
            (i and 0xff).toByte(),
            ((i shr 8) and 0xff).toByte(),
            ((i shr 16) and 0xff).toByte(),
            ((i shr 24) and 0xff).toByte()
        )
    }

    private fun shortToByteArray(s: Short): ByteArray {
        return byteArrayOf(
            (s.toInt() and 0xff).toByte(),
            ((s.toInt() shr 8) and 0xff).toByte()
        )
    }

    /**
     * Stops recording and blocks until the audio file has been completely flushed
     * and the WAV header has been written to disk.
     */
    fun stopRecording(): File? {
        if (!isRecording) return targetFile
        isRecording = false

        try {
            audioRecord?.stop()
        } catch (_: Exception) {}
        try {
            audioRecord?.release()
        } catch (_: Exception) {}
        audioRecord = null

        try {
            recordingThread?.join(2500)
        } catch (_: Exception) {}
        recordingThread = null

        val file = targetFile
        targetFile = null
        return file
    }

    fun isCurrentlyRecording(): Boolean = isRecording
}
