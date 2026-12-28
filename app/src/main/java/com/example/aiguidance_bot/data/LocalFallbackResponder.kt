package com.example.aiguidance_bot.data

/**
 * Provides immediate local campus guidance using [FtmkLocationDatabase] when the
 * FastAPI/Ollama backend is unreachable or times out.
 */
object LocalFallbackResponder {

    fun buildFallbackResponse(
        query: String,
        errorMessage: String? = null
    ): AssistantQueryResponse {
        val room = FtmkLocationDatabase.findRoomByQuery(query)
        return if (room != null) {
            AssistantQueryResponse(
                reply = "Backend is currently offline, but I found ${room.nameEnglish} (${room.nameMalay}) in ${room.block}, Level ${room.level}. Tap Open 3D Map below to view it.",
                intent = "offline_fallback",
                destination_id = room.id,
                entities = EntitiesDto(destination = room.nameEnglish),
                error = errorMessage
            )
        } else {
            AssistantQueryResponse(
                reply = "Backend is currently offline (${errorMessage ?: "connection unavailable"}). You can still tap Campus Finder or 3D Map to browse rooms while reconnecting.",
                intent = "offline_fallback",
                error = errorMessage
            )
        }
    }
}
