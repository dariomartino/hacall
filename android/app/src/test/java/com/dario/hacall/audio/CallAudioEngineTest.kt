package com.dario.hacall.audio

import android.telecom.DisconnectCause
import com.dario.hacall.network.CallSocket
import com.dario.hacall.network.ServerMsg
import android.media.AudioManager
import com.dario.hacall.service.disconnectCodeFor
import com.dario.hacall.service.focusGrantAllowsCall
import com.dario.hacall.service.focusLossEndsCall
import com.google.common.truth.Truth.assertThat
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Test
import java.io.IOException

class CallAudioEngineTest {

    private class FakeSource : PcmSource {
        val chunks = Channel<ByteArray>(Channel.UNLIMITED)
        override fun frames(): Flow<ByteArray> = chunks.receiveAsFlow()
    }

    private class FakeSink : PcmSink {
        val written = mutableListOf<ByteArray>()
        var started = false
        var clears = 0
        var stopped = false
        override fun start() { started = true }
        override fun write(pcm: ByteArray) { written += pcm }
        override fun clear() { clears++ }
        override fun stop() { stopped = true }
    }

    private class FakeSocket(val url: String) : CallSocket {
        lateinit var listener: CallSocket.Listener
        val texts = mutableListOf<String>()
        val binaries = mutableListOf<ByteArray>()
        var closed = false
        var opened = false
        override fun open(listener: CallSocket.Listener) { this.listener = listener; opened = true }
        override fun send(text: String) = true.also { texts += text }
        override fun send(bytes: ByteArray) = true.also { binaries += bytes }
        override fun close() { closed = true }
    }

    private val source = FakeSource()
    private val sink = FakeSink()
    private lateinit var socket: FakeSocket

    private fun TestScope.startedEngine(): CallAudioEngine {
        val engine = CallAudioEngine(backgroundScope, { url -> FakeSocket(url).also { socket = it } }, source, sink)
        engine.start("https://ha.example.com", "c1", "tok")
        runCurrent()
        return engine
    }

    private fun ready() =
        socket.listener.onText("""{"type":"ready","call_id":"c1","in_sample_rate":16000,"out_sample_rate":24000}""")

    @Test
    fun audioFramesSentAs640Bytes() = runTest {
        startedEngine()
        assertThat(socket.url).isEqualTo("wss://ha.example.com/ws/call/c1?token=tok")
        source.chunks.send(ByteArray(640))
        runCurrent()
        assertThat(socket.binaries).isEmpty() // dropped before ready

        ready()
        source.chunks.send(ByteArray(1000) { 1 })
        source.chunks.send(ByteArray(600) { 2 })
        runCurrent()
        assertThat(socket.binaries.map { it.size }).containsExactly(640, 640)
        assertThat(socket.binaries[1].take(360).all { it == 1.toByte() }).isTrue()
        assertThat(socket.binaries[1].drop(360).all { it == 2.toByte() }).isTrue()
    }

    @Test
    fun clearFlushesPlayer() = runTest {
        startedEngine()
        ready()
        socket.listener.onBinary(ByteArray(480) { 7 })
        runCurrent()
        assertThat(sink.started).isTrue()
        assertThat(sink.written).hasSize(1)

        socket.listener.onBinary(ByteArray(480)) // queued, must never play
        socket.listener.onText("""{"type":"clear"}""")
        runCurrent()
        assertThat(sink.clears).isEqualTo(1)
        assertThat(sink.written).hasSize(1)
    }

    @Test
    fun mutedStopsUplink() = runTest {
        val engine = startedEngine()
        ready()
        engine.setMuted(true)
        source.chunks.send(ByteArray(640))
        runCurrent()
        assertThat(socket.binaries).isEmpty()
        assertThat(socket.texts).containsExactly("""{"type":"mute","muted":true}""")

        engine.setMuted(false)
        source.chunks.send(ByteArray(640))
        runCurrent()
        assertThat(socket.binaries).hasSize(1)
        assertThat(socket.texts.last()).isEqualTo("""{"type":"mute","muted":false}""")
    }

    @Test
    fun socketFailureEndsCall() = runTest {
        val engine = startedEngine()
        ready()
        socket.listener.onClosed(IOException("reset"))
        runCurrent()
        assertThat(engine.ended.value).isEqualTo("dropped")
        assertThat(sink.stopped).isTrue()
        source.chunks.send(ByteArray(640))
        runCurrent()
        assertThat(socket.binaries).isEmpty()
    }

    @Test
    fun tokenRejectedCloseCodesEndAsExpired() = runTest {
        for (code in listOf(4401, 4409)) {
            val engine = startedEngine()
            socket.listener.onClosed(null, code)
            runCurrent()
            assertThat(engine.ended.value).isEqualTo("expired")
        }
    }

    @Test
    fun normalCloseWithoutHangupIsDropped() = runTest {
        val engine = startedEngine()
        ready()
        socket.listener.onClosed(null, 1000)
        runCurrent()
        assertThat(engine.ended.value).isEqualTo("dropped")
    }

    @Test
    fun hangupFromServerEndsCall() = runTest {
        val engine = startedEngine()
        val events = mutableListOf<ServerMsg>()
        backgroundScope.launch { engine.events.collect { events += it } }
        runCurrent()
        ready()
        socket.listener.onBinary(ByteArray(480)) // goodbye audio still plays out
        socket.listener.onText("""{"type":"hangup","reason":"completed"}""")
        socket.listener.onClosed(null) // server closes right after: must not override the reason
        runCurrent()
        assertThat(engine.ended.value).isEqualTo("completed")
        assertThat(sink.written).hasSize(1)
        assertThat(sink.stopped).isTrue()
        assertThat(socket.closed).isTrue()
        assertThat(events.last()).isEqualTo(ServerMsg.Hangup("completed"))
    }

    @Test
    fun userHangupSendsHangupAndCloses() = runTest {
        val engine = startedEngine()
        ready()
        engine.hangup("user")
        runCurrent()
        assertThat(socket.texts).containsExactly("""{"type":"hangup","reason":"user"}""")
        assertThat(socket.closed).isTrue()
        assertThat(engine.ended.value).isEqualTo("user")
        assertThat(sink.stopped).isTrue()
        engine.hangup("error")
        assertThat(engine.ended.value).isEqualTo("user")
    }

    @Test
    fun hangupDuringStartClosesSocketAndStartsNoAudio() = runTest {
        lateinit var engine: CallAudioEngine
        engine = CallAudioEngine(backgroundScope, { url ->
            engine.hangup("user") // lands while start() is creating the socket
            FakeSocket(url).also { socket = it }
        }, source, sink)
        engine.start("https://ha.example.com", "c1", "tok")
        runCurrent()
        assertThat(socket.closed).isTrue()
        assertThat(socket.opened).isFalse()
        assertThat(sink.started).isFalse()
        assertThat(engine.ended.value).isEqualTo("user")

        engine.start("https://ha.example.com", "c1", "tok") // after the end: nothing happens
        runCurrent()
        assertThat(sink.started).isFalse()
    }

    @Test
    fun readyIsAState() = runTest {
        val engine = startedEngine()
        assertThat(engine.ready.value).isFalse()
        ready()
        assertThat(engine.ready.value).isTrue()
        engine.hangup("user")
        assertThat(engine.ready.value).isFalse()
    }

    @Test
    fun fallbackFocusLossEndsCall() {
        assertThat(focusLossEndsCall(AudioManager.AUDIOFOCUS_LOSS)).isTrue()
        assertThat(focusLossEndsCall(AudioManager.AUDIOFOCUS_LOSS_TRANSIENT)).isTrue()
        assertThat(focusLossEndsCall(AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK)).isFalse()
        assertThat(focusLossEndsCall(AudioManager.AUDIOFOCUS_GAIN)).isFalse()
    }

    @Test
    fun fallbackFocusRefusedEndsCall() {
        assertThat(focusGrantAllowsCall(AudioManager.AUDIOFOCUS_REQUEST_GRANTED)).isTrue()
        assertThat(focusGrantAllowsCall(AudioManager.AUDIOFOCUS_REQUEST_FAILED)).isFalse()
    }

    @Test
    fun endReasonMapsToDisconnectCause() {
        assertThat(disconnectCodeFor("completed")).isEqualTo(DisconnectCause.REMOTE)
        assertThat(disconnectCodeFor("timeout")).isEqualTo(DisconnectCause.REMOTE)
        assertThat(disconnectCodeFor("user")).isEqualTo(DisconnectCause.LOCAL)
        assertThat(disconnectCodeFor("error")).isEqualTo(DisconnectCause.ERROR)
        assertThat(disconnectCodeFor("ai_unavailable")).isEqualTo(DisconnectCause.ERROR)
        assertThat(disconnectCodeFor("dropped")).isEqualTo(DisconnectCause.ERROR)
    }
}
