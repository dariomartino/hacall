package com.dario.hacall.network.models

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

// UI and call-history models only; the call WebSocket protocol lives in network/CallProtocol.kt.

@Serializable
data class TranscriptionMessage(
    val sender: String, // "user" | "assistant"
    val text: String,
    @SerialName("is_final") val isFinal: Boolean,
    val timestamp: Long = System.currentTimeMillis(),
    val type: String = "transcription"
)
