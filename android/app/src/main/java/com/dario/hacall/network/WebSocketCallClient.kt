package com.dario.hacall.network

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.util.concurrent.TimeUnit

/** The call WebSocket as the engine sees it; faked in tests. */
interface CallSocket {
    fun open(listener: Listener)
    fun send(text: String): Boolean
    fun send(bytes: ByteArray): Boolean
    fun close()

    interface Listener {
        fun onText(text: String)
        fun onBinary(bytes: ByteArray)
        /** Called once when the socket is gone; [error] is null for a close handshake with [code]. */
        fun onClosed(error: Throwable?, code: Int = 1000)
    }
}

/** OkHttp-backed [CallSocket]. [url] carries the call token: never log it. */
class WebSocketCallClient(
    private val url: String,
    private val client: OkHttpClient = sharedClient
) : CallSocket {

    @Volatile private var ws: WebSocket? = null

    override fun open(listener: CallSocket.Listener) {
        ws = client.newWebSocket(Request.Builder().url(url).build(), object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) = listener.onText(text)
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) = listener.onBinary(bytes.toByteArray())
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = listener.onClosed(null, code)
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = listener.onClosed(t)
        })
    }

    override fun send(text: String) = ws?.send(text) ?: false

    override fun send(bytes: ByteArray) = ws?.send(bytes.toByteString()) ?: false

    override fun close() {
        ws?.close(1000, null)
    }

    companion object {
        private val sharedClient by lazy {
            OkHttpClient.Builder()
                .pingInterval(10, TimeUnit.SECONDS) // detects a dead network within ~10 s
                .readTimeout(0, TimeUnit.MILLISECONDS)
                .build()
        }
    }
}
