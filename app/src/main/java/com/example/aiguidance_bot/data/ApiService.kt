package com.example.aiguidance_bot.data

import com.example.aiguidance_bot.BuildConfig
import com.google.gson.Gson
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

class ApiService {

    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(20, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .callTimeout(70, TimeUnit.SECONDS)
        .build()

    private val previewClient = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .writeTimeout(6, TimeUnit.SECONDS)
        .readTimeout(8, TimeUnit.SECONDS)
        .callTimeout(10, TimeUnit.SECONDS)
        .build()

    private val gson = Gson()

    companion object {
        private const val DEFAULT_BACKEND_URL = "https://dazzling-endurance-huddle.ngrok-free.dev"
    }

    private fun endpoint(path: String): String {
        val baseUrl = BuildConfig.WORKSHOP_BACKEND_URL.trim().trimEnd('/').ifEmpty {
            DEFAULT_BACKEND_URL
        }
        return "$baseUrl/api/v1/assistant/$path"
    }

    suspend fun sendMessage(prompt: String): String = sendMessageDetailed(prompt).reply

    suspend fun sendMessageDetailed(prompt: String): AssistantQueryResponse =
        withContext(Dispatchers.IO) {
            try {
                val requestData = AssistantQueryRequest(
                    session_id = "android_session",
                    message = prompt,
                    current_location_id = "MAIN_ENTRANCE"
                )

                val jsonBody = gson.toJson(requestData)
                val body = jsonBody.toRequestBody(
                    "application/json; charset=utf-8".toMediaType()
                )

                val request = Request.Builder()
                    .url(endpoint("query"))
                    .addHeader("ngrok-skip-browser-warning", "true")
                    .post(body)
                    .build()

                client.newCall(request).execute().use { response ->
                    val responseBody = response.body?.string()
                        ?: throw IOException("Empty response body")

                    if (!response.isSuccessful) {
                        throw IOException(
                            "Backend returned HTTP ${response.code}: $responseBody"
                        )
                    }

                    gson.fromJson(
                        responseBody,
                        AssistantQueryResponse::class.java
                    )
                }
            } catch (e: Exception) {
                AssistantQueryResponse(
                    reply = "Unable to connect to the guidance backend: " +
                            (e.message ?: "Unknown error"),
                    error = e.message
                )
            }
        }

    suspend fun sendVoiceFile(
        audioFile: File,
        transcribeOnly: Boolean = true
    ): AssistantVoiceResponse =
        sendVoiceRequestBody(
            filename = audioFile.name,
            fileBody = audioFile.asRequestBody("audio/wav".toMediaType()),
            transcribeOnly = transcribeOnly,
            isPreview = false
        )

    suspend fun sendVoiceBytes(
        wavBytes: ByteArray,
        transcribeOnly: Boolean = true,
        isPreview: Boolean = true
    ): AssistantVoiceResponse =
        sendVoiceRequestBody(
            filename = if (isPreview) "preview.wav" else "recording.wav",
            fileBody = wavBytes.toRequestBody("audio/wav".toMediaType()),
            transcribeOnly = transcribeOnly,
            isPreview = isPreview
        )

    private suspend fun sendVoiceRequestBody(
        filename: String,
        fileBody: okhttp3.RequestBody,
        transcribeOnly: Boolean,
        isPreview: Boolean
    ): AssistantVoiceResponse =
        withContext(Dispatchers.IO) {
            try {
                val voiceUrl = endpoint("chat/voice")
                val requestBody = MultipartBody.Builder()
                    .setType(MultipartBody.FORM)
                    .addFormDataPart("session_id", "android_session")
                    .addFormDataPart("current_location_id", "MAIN_ENTRANCE")
                    .addFormDataPart("language", "auto")
                    .addFormDataPart("transcribe_only", transcribeOnly.toString())
                    .addFormDataPart("is_preview", isPreview.toString())
                    .addFormDataPart("file", filename, fileBody)
                    .build()

                val request = Request.Builder()
                    .url(voiceUrl)
                    .addHeader("ngrok-skip-browser-warning", "true")
                    .post(requestBody)
                    .build()

                val activeClient = if (isPreview) previewClient else client
                activeClient.newCall(request).execute().use { response ->
                    val responseBody = response.body?.string()
                        ?: throw IOException("Empty response body from voice STT")
                    if (!response.isSuccessful) {
                        throw IOException("Backend voice error ${response.code}: $responseBody")
                    }
                    gson.fromJson(responseBody, AssistantVoiceResponse::class.java)
                }
            } catch (e: Exception) {
                AssistantVoiceResponse(
                    reply = "Voice recognition error: ${e.message}",
                    transcribed_text = ""
                )
            }
        }
}

data class AssistantVoiceResponse(
    val reply: String,
    val transcribed_text: String? = null,
    val raw_transcript: String? = null,
    val destination_id: String? = null,
    val error: String? = null,
    val stt_engine: String? = null,
    val stt_duration_ms: Float? = null
)

data class AssistantQueryRequest(
    val session_id: String,
    val message: String,
    val current_location_id: String
)

data class RouteStepDto(
    val step_number: Int = 1,
    val node_id: String = "",
    val type: String = "WALK",
    val title: String = "",
    val instruction: String = "",
    val building: String = "FTMK",
    val floor: Int = 1,
    val distance_meters: Int = 0,
    val landmark: String = "",
    val image: String = ""
)

data class RouteInfoDto(
    val status: String? = null,
    val start: String? = null,
    val destination: String? = null,
    val total_distance: Int? = null,
    val estimated_minutes: Int? = null,
    val path_ids: List<String>? = null,
    val instructions: List<String>? = null,
    val steps: List<RouteStepDto>? = null
)

data class EntitiesDto(
    val destination: String? = null,
    val category: String? = null,
    val building: String? = null
)

data class AssistantQueryResponse(
    val reply: String,
    val intent: String? = null,
    val destination_id: String? = null,
    val confidence: Double? = null,
    val entities: EntitiesDto? = null,
    val session_id: String? = null,
    val route_info: RouteInfoDto? = null,
    val error: String? = null
)