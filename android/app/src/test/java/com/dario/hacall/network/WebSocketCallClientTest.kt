package com.dario.hacall.network

import com.dario.hacall.network.models.CallReadyMessage
import com.dario.hacall.network.models.TranscriptionMessage
import com.google.common.truth.Truth.assertThat
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.junit.After
import org.junit.Before
import org.junit.Test
import java.util.concurrent.CopyOnWriteArrayList

@OptIn(ExperimentalCoroutinesApi::class)
class WebSocketCallClientTest {

    private lateinit var server: MockWebServer
    private lateinit var client: WebSocketCallClient
    private lateinit var okHttpClient: OkHttpClient

    @Before
    fun setup() {
        server = MockWebServer()
        server.start()
        okHttpClient = OkHttpClient.Builder().build()
        client = WebSocketCallClient(okHttpClient)
    }

    @After
    fun tearDown() {
        try {
            client.disconnect()
        } catch (_: Exception) {}
        try {
            okHttpClient.dispatcher.executorService.shutdownNow()
            okHttpClient.connectionPool.evictAll()
        } catch (_: Exception) {}
        try {
            server.shutdown()
        } catch (_: Exception) {}
    }

    @Test
    fun testBidirectionalCallFlowAndAudioStreaming() = runBlocking(Dispatchers.Default) {
        val receivedTextFrames = CopyOnWriteArrayList<String>()
        val receivedBinaryChunks = CopyOnWriteArrayList<ByteString>()

        server.enqueue(MockResponse().withWebSocketUpgrade(object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                receivedTextFrames.add(text)
                if (text.contains("call_start")) {
                    webSocket.send("""{"type":"call_ready","call_id":"test-call-123","session_id":"sess-1","ai_provider":"gemini","initial_prompt":"Ciao Dario, come posso aiutarti?"}""")
                }
            }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                receivedBinaryChunks.add(bytes)
                // Echo back audio chunk
                webSocket.send(bytes)
            }
        }))

        val wsUrl = server.url("/api/call/ws/test-call-123").toString()

        val incomingMessages = mutableListOf<com.dario.hacall.network.models.CallMessage>()
        val incomingAudio = mutableListOf<ByteArray>()

        val msgJob = launch {
            client.incomingMessages.collect { incomingMessages.add(it) }
        }
        val audioJob = launch {
            client.incomingAudio.collect { incomingAudio.add(it) }
        }

        client.connect(wsUrl, "test-call-123", "dummy-bearer-token")

        // Wait for connection
        val connectedState = withTimeoutOrNull(5000L) {
            client.connectionState.first { it == WebSocketCallClient.WebSocketState.CONNECTED }
        }
        assertThat(connectedState).isEqualTo(WebSocketCallClient.WebSocketState.CONNECTED)
        assertThat(client.isConnected()).isTrue()

        // Send call_start
        val sentStart = client.sendCallStart("test-call-123", "1.0.0")
        assertThat(sentStart).isTrue()

        // Send audio_config
        val sentConfig = client.sendAudioConfig(sampleRate = 16000, chunkSize = 1024)
        assertThat(sentConfig).isTrue()

        // Send 1024-byte PCM audio chunk
        val sampleChunk = ByteArray(1024) { (it % 128).toByte() }
        val sentChunk = client.sendAudioChunk(sampleChunk)
        assertThat(sentChunk).isTrue()

        // Send transcription
        val sentTranscript = client.sendTranscription("Accendi il clima", isFinal = true)
        assertThat(sentTranscript).isTrue()

        // Allow coroutine and socket processing
        delay(300)

        // Verify sent frames on server side
        assertThat(receivedTextFrames.any { it.contains("call_start") }).isTrue()
        assertThat(receivedTextFrames.any { it.contains("audio_config") }).isTrue()
        assertThat(receivedTextFrames.any { it.contains("Accendi il clima") }).isTrue()
        assertThat(receivedBinaryChunks).isNotEmpty()
        assertThat(receivedBinaryChunks[0].size).isEqualTo(1024)

        // Terminate call
        client.sendCallEnd("user_hangup")
        delay(200)

        msgJob.cancel()
        audioJob.cancel()
        client.disconnect()
        assertThat(client.isConnected()).isFalse()
    }

    @Test
    fun testJsonFrameParsing() = runBlocking(Dispatchers.Default) {
        server.enqueue(MockResponse().withWebSocketUpgrade(object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                webSocket.send("""{"type":"transcription","sender":"assistant","text":"Termosifone acceso","is_final":true,"timestamp":1700000000}""")
                webSocket.send("""{"type":"action_proposed","service":"climate.turn_on","target_entity":"climate.sala","description":"Accensione clima sala","requires_confirmation":true}""")
                webSocket.send("""{"type":"call_end","reason":"conversation_complete"}""")
            }
        }))

        val wsUrl = server.url("/api/call/ws/parse-test").toString()

        val incomingMessages = mutableListOf<com.dario.hacall.network.models.CallMessage>()
        val job = launch {
            client.incomingMessages.collect { incomingMessages.add(it) }
        }

        client.connect(wsUrl, "parse-test")

        val completedState = withTimeoutOrNull(5000L) {
            client.incomingMessages.first { it is com.dario.hacall.network.models.CallEndMessage }
        }
        assertThat(completedState).isNotNull()

        val transcript = incomingMessages.filterIsInstance<TranscriptionMessage>().firstOrNull()
        assertThat(transcript).isNotNull()
        assertThat(transcript?.sender).isEqualTo("assistant")
        assertThat(transcript?.text).isEqualTo("Termosifone acceso")

        job.cancel()
        client.disconnect()
    }
}
