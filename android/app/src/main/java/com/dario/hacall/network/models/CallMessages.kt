package com.dario.hacall.network.models

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

@Serializable
sealed interface CallMessage {
    val type: String
}

@Serializable
@SerialName("call_start")
data class CallStartMessage(
    @SerialName("call_id") val callId: String,
    @SerialName("client_version") val clientVersion: String = "1.0.0",
    val timestamp: Long = System.currentTimeMillis(),
    override val type: String = "call_start"
) : CallMessage

@Serializable
@SerialName("call_ready")
data class CallReadyMessage(
    @SerialName("call_id") val callId: String,
    @SerialName("session_id") val sessionId: String,
    @SerialName("ai_provider") val aiProvider: String,
    @SerialName("initial_prompt") val initialPrompt: String,
    override val type: String = "call_ready"
) : CallMessage

@Serializable
@SerialName("audio_config")
data class AudioConfigMessage(
    val encoding: String = "pcm_s16le",
    @SerialName("sample_rate") val sampleRate: Int = 16000,
    val channels: Int = 1,
    @SerialName("chunk_size") val chunkSize: Int = 1024,
    override val type: String = "audio_config"
) : CallMessage

@Serializable
@SerialName("transcription")
data class TranscriptionMessage(
    val sender: String, // "user" | "assistant"
    val text: String,
    @SerialName("is_final") val isFinal: Boolean,
    val timestamp: Long = System.currentTimeMillis(),
    override val type: String = "transcription"
) : CallMessage

@Serializable
@SerialName("action_proposed")
data class ActionProposedMessage(
    val service: String,
    @SerialName("target_entity") val targetEntity: String,
    val description: String,
    @SerialName("requires_confirmation") val requiresConfirmation: Boolean = true,
    override val type: String = "action_proposed"
) : CallMessage

@Serializable
@SerialName("action_executed")
data class ActionExecutedMessage(
    val service: String,
    val status: String, // "success" | "error"
    val result: JsonObject? = null,
    override val type: String = "action_executed"
) : CallMessage

@Serializable
@SerialName("call_end")
data class CallEndMessage(
    val reason: String, // "user_hangup" | "conversation_complete" | "timeout" | "error"
    @SerialName("error_message") val errorMessage: String? = null,
    override val type: String = "call_end"
) : CallMessage
