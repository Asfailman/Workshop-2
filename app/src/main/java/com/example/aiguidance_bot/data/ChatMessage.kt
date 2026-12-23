
package com.example.aiguidance_bot.data

import java.util.UUID

enum class Sender {
    USER, AI
}

data class DirectionStep(
    val stepNumber: Int,
    val nodeId: String,
    val type: String, // START, WALK, STAIRS, BRIDGE, ARRIVE
    val title: String,
    val instruction: String,
    val building: String,
    val floor: Int,
    val distanceMeters: Int,
    val landmark: String,
    val image: String
)

data class ChatMessage(
    val id: String = UUID.randomUUID().toString(),
    val text: String,
    val sender: Sender,
    val timestamp: Long = System.currentTimeMillis(),
    val roomId: String? = null,
    val startRoomName: String? = null,
    val roomName: String? = null,
    val roomLevel: Int? = null,
    val roomBlock: String? = null,
    val routeTitle: String? = null,
    val totalDistanceMeters: Int? = null,
    val estimatedMinutes: Int? = null,
    val routeSteps: List<DirectionStep>? = null
)
