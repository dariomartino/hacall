package com.dario.hacall.network

import com.dario.hacall.network.models.*
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.*
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

class WebSocketCallClient(
    private val okHttpClient: OkHttpClient = OkHttpClient.Builder()
        .pingInterval(10, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()
) {
    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }
    private var webSocket: WebSocket? = null
    private val _isConnected = AtomicBoolean(false)

    private val _incomingMessages = MutableSharedFlow<CallMessage>(extraBufferCapacity = 64)
    val incomingMessages: SharedFlow<CallMessage> = _incomingMessages.asSharedFlow()

    private val _incomingAudio = MutableSharedFlow<ByteArray>(extraBufferCapacity = 128)
    val incomingAudio: SharedFlow<ByteArray> = _incomingAudio.asSharedFlow()

    private val _connectionState = MutableSharedFlow<WebSocketState>(replay = 1, extraBufferCapacity = 16)
    val connectionState: SharedFlow<WebSocketState> = _connectionState.asSharedFlow()

    enum class WebSocketState {
        DISCONNECTED, CONNECTING, CONNECTED, FAILED, CLOSED
    }

    fun isConnected(): Boolean = _isConnected.get()

    fun connect(baseUrl: String, callId: String, token: String = "") {
        val wsUrl = when {
            baseUrl.startsWith("ws://") || baseUrl.startsWith("wss://") -> {
                if (baseUrl.contains("/api/call/ws/")) baseUrl else baseUrl.trimEnd('/') + "/api/call/ws/$callId"
            }
            baseUrl.startsWith("https://") -> {
                val converted = baseUrl.replace("https://", "wss://")
                if (converted.contains("/api/call/ws/")) converted else converted.trimEnd('/') + "/api/call/ws/$callId"
            }
            else -> {
                val converted = baseUrl.replace("http://", "ws://")
                if (converted.contains("/api/call/ws/")) converted else converted.trimEnd('/') + "/api/call/ws/$callId"
            }
        }

        val requestBuilder = Request.Builder().url(wsUrl)
        if (token.isNotBlank()) {
            requestBuilder.addHeader("Authorization", "Bearer $token")
        }
        val request = requestBuilder.build()

        _connectionState.tryEmit(WebSocketState.CONNECTING)

        webSocket = okHttpClient.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                _isConnected.set(true)
                _connectionState.tryEmit(WebSocketState.CONNECTED)
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                try {
                    val element = json.parseToJsonElement(text).jsonObject
                    val type = element["type"]?.jsonPrimitive?.content
                    val message: CallMessage? = when (type) {
                        "call_start" -> json.decodeFromString<CallStartMessage>(text)
                        "call_ready" -> json.decodeFromString<CallReadyMessage>(text)
                        "audio_config" -> json.decodeFromString<AudioConfigMessage>(text)
                        "transcription" -> json.decodeFromString<TranscriptionMessage>(text)
                        "action_proposed" -> json.decodeFromString<ActionProposedMessage>(text)
                        "action_executed" -> json.decodeFromString<ActionExecutedMessage>(text)
                        "call_end" -> json.decodeFromString<CallEndMessage>(text)
                        else -> null
                    }
                    message?.let { _incomingMessages.tryEmit(it) }
                } catch (e: Exception) {
                    e.printStackTrace()
                }
            }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                _incomingAudio.tryEmit(bytes.toByteArray())
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(code, reason)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                _isConnected.set(false)
                _connectionState.tryEmit(WebSocketState.CLOSED)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                _isConnected.set(false)
                _connectionState.tryEmit(WebSocketState.FAILED)
            }
        })
    }

    fun sendAudioChunk(chunk: ByteArray): Boolean {
        if (!_isConnected.get()) return false
        val byteString = chunk.toByteString(0, chunk.size)
        return webSocket?.send(byteString) ?: false
    }

    fun sendCallStart(callId: String, clientVersion: String = "1.0.0"): Boolean {
        val msg = CallStartMessage(callId = callId, clientVersion = clientVersion)
        return sendTextMessage(json.encodeToString(msg))
    }

    fun sendAudioConfig(sampleRate: Int = 16000, chunkSize: Int = 1024): Boolean {
        val msg = AudioConfigMessage(sampleRate = sampleRate, chunkSize = chunkSize)
        return sendTextMessage(json.encodeToString(msg))
    }

    fun sendTranscription(text: String, isFinal: Boolean): Boolean {
        val msg = TranscriptionMessage(sender = "user", text = text, isFinal = isFinal)
        return sendTextMessage(json.encodeToString(msg))
    }

    fun sendCallEnd(reason: String, errorMessage: String? = null): Boolean {
        val msg = CallEndMessage(reason = reason, errorMessage = errorMessage)
        val sent = sendTextMessage(json.encodeToString(msg))
        disconnect()
        return sent
    }

    private fun sendTextMessage(text: String): Boolean {
        if (!_isConnected.get()) return false
        return webSocket?.send(text) ?: false
    }

    fun disconnect() {
        _isConnected.set(false)
        try {
            webSocket?.close(1000, "Normal termination")
        } catch (e: Exception) {
            e.printStackTrace()
        } finally {
            webSocket = null
            _connectionState.tryEmit(WebSocketState.DISCONNECTED)
        }
    }
}
