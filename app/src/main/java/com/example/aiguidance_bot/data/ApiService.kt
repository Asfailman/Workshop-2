package com.example.aiguidance_bot.data

import com.example.aiguidance_bot.BuildConfig
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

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

    private val healthClient = OkHttpClient.Builder()
        .connectTimeout(3, TimeUnit.SECONDS)
        .readTimeout(3, TimeUnit.SECONDS)
        .callTimeout(4, TimeUnit.SECONDS)
        .build()

    private val gson = Gson()

    companion object {
        private const val DEFAULT_BACKEND_URL = "https://dazzling-endurance-huddle.ngrok-free.dev"
    }

    private fun baseBackendUrl(): String {
        return BuildConfig.WORKSHOP_BACKEND_URL.trim().trimEnd('/').ifEmpty {
            DEFAULT_BACKEND_URL
        }
    }

    private fun endpoint(path: String): String {
        return "${baseBackendUrl()}/api/v1/assistant/$path"
    }

    suspend fun checkHealth(): Boolean = withContext(Dispatchers.IO) {
        runCatching {
            val request = Request.Builder()
                .url("${baseBackendUrl()}/api/v1/health")
                .addHeader("ngrok-skip-browser-warning", "true")
                .get()
                .build()
            healthClient.newCall(request).execute().use { response ->
                response.isSuccessful
            }
        }.getOrDefault(false)
    }

    suspend fun fetchDestinations(query: String = ""): List<BackendDestinationDto> =
        withContext(Dispatchers.IO) {
            runCatching {
                val urlBuilder = "${baseBackendUrl()}/api/v1/destinations/"
                    .toHttpUrlOrNull()
                    ?.newBuilder()
                    ?: return@withContext emptyList()
                if (query.isNotBlank()) {
                    urlBuilder.addQueryParameter("query", query.trim())
                }
                val request = Request.Builder()
                    .url(urlBuilder.build())
                    .addHeader("ngrok-skip-browser-warning", "true")
                    .get()
                    .build()
                healthClient.newCall(request).execute().use { response ->
                    if (!response.isSuccessful) return@withContext emptyList()
                    val body = response.body?.string().orEmpty()
                    if (body.isBlank()) return@withContext emptyList()
                    val listType = object : TypeToken<List<BackendDestinationDto>>() {}.type
                    gson.fromJson<List<BackendDestinationDto>>(body, listType) ?: emptyList()
                }
            }.getOrDefault(emptyList())
        }

    suspend fun sendMessage(prompt: String): String = sendMessageDetailed(prompt).reply

    private suspend fun OkHttpClient.executeCancellable(request: Request): Response =
        suspendCancellableCoroutine { cont ->
            val call = newCall(request)
            cont.invokeOnCancellation {
                try {
                    call.cancel()
                } catch (_: Exception) {}
            }
            call.enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    if (cont.isActive) {
                        cont.resumeWithException(e)
                    }
                }

                override fun onResponse(call: Call, response: Response) {
                    if (cont.isActive) {
                        cont.resume(response)
                    } else {
                        response.close()
                    }
                }
            })
        }

    suspend fun sendMessageDetailed(
        prompt: String,
        language: String = "auto"
    ): AssistantQueryResponse =
        withContext(Dispatchers.IO) {
            try {
                val requestData = AssistantQueryRequest(
                    session_id = "android_session",
                    message = prompt,
                    current_location_id = "MAIN_ENTRANCE",
                    language = language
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

                client.executeCancellable(request).use { response ->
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
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                LocalFallbackResponder.buildFallbackResponse(prompt, e.message)
            }
        }

    suspend fun sendVoiceFile(
        audioFile: File,
        transcribeOnly: Boolean = true,
        language: String = "auto"
    ): AssistantVoiceResponse =
        sendVoiceRequestBody(
            filename = audioFile.name,
            fileBody = audioFile.asRequestBody("audio/wav".toMediaType()),
            transcribeOnly = transcribeOnly,
            isPreview = false,
            language = language
        )

    suspend fun sendVoiceBytes(
        wavBytes: ByteArray,
        transcribeOnly: Boolean = true,
        isPreview: Boolean = true,
        language: String = "auto"
    ): AssistantVoiceResponse =
        sendVoiceRequestBody(
            filename = if (isPreview) "preview.wav" else "recording.wav",
            fileBody = wavBytes.toRequestBody("audio/wav".toMediaType()),
            transcribeOnly = transcribeOnly,
            isPreview = isPreview,
            language = language
        )

    private suspend fun sendVoiceRequestBody(
        filename: String,
        fileBody: okhttp3.RequestBody,
        transcribeOnly: Boolean,
        isPreview: Boolean,
        language: String = "auto"
    ): AssistantVoiceResponse =
        withContext(Dispatchers.IO) {
            try {
                val voiceUrl = endpoint("chat/voice")
                val requestBody = MultipartBody.Builder()
                    .setType(MultipartBody.FORM)
                    .addFormDataPart("session_id", "android_session")
                    .addFormDataPart("current_location_id", "MAIN_ENTRANCE")
                    .addFormDataPart("language", language)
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
                activeClient.executeCancellable(request).use { response ->
                    val responseBody = response.body?.string()
                        ?: throw IOException("Empty response body from voice STT")
                    if (!response.isSuccessful) {
                        throw IOException("Backend voice error ${response.code}: $responseBody")
                    }
                    gson.fromJson(responseBody, AssistantVoiceResponse::class.java)
                }
            } catch (e: CancellationException) {
                throw e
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

data class BackendDestinationDto(
    val id: String = "",
    val name: String = "",
    val building: String = "",
    val floor: Int? = null,
    val level: Int? = null,
    val category: String = "",
    val description: String? = null
)

data class AssistantQueryRequest(
    val session_id: String,
    val message: String,
    val current_location_id: String,
    val language: String = "auto"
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