package com.dario.hacall.audio

import android.util.Log
import com.dario.hacall.network.CallSocket
import com.dario.hacall.network.ServerMsg
import com.dario.hacall.network.callWsUrl
import com.dario.hacall.network.hangupMsg
import com.dario.hacall.network.muteMsg
import com.dario.hacall.network.parseServerMsg
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import java.util.concurrent.atomic.AtomicReference

/** Microphone PCM16 mono 16 kHz; collection runs until cancelled. */
interface PcmSource {
    fun frames(): Flow<ByteArray>
}

/** Speaker PCM16 mono 24 kHz. [write] may block; [stop] must be safe without [start]. */
interface PcmSink {
    fun start()
    fun write(pcm: ByteArray)
    fun clear()
    fun stop()
}

/** 20 ms of 16 kHz PCM16 mono. */
const val UPLINK_FRAME_BYTES = 640

/**
 * One answered call: mic → WebSocket, WebSocket → speaker. [scope] must not be Main: playback
 * blocks in [PcmSink.write]. Single use: [start] once, then it ends exactly once ([ended]).
 */
class CallAudioEngine(
    private val scope: CoroutineScope,
    private val wsFactory: (String) -> CallSocket,
    private val recorder: PcmSource,
    private val player: PcmSink,
    /** The call this engine serves; lets the UI ignore a stale engine of a previous call. */
    val callId: String? = null,
) {
    private val _events = MutableSharedFlow<ServerMsg>(extraBufferCapacity = 64)
    val events: SharedFlow<ServerMsg> = _events.asSharedFlow()

    private val _ended = MutableStateFlow<String?>(null)
    /** The end reason once audio has stopped: a server hangup reason, "user", "error", "expired" or "dropped". */
    val ended: StateFlow<String?> = _ended.asStateFlow()

    private val _levels = MutableStateFlow(0f)
    /** Loudness 0..1 of the last frame sent or played, for the visualizer. */
    val levels: StateFlow<Float> = _levels.asStateFlow()

    private val ending = AtomicReference<String?>(null)
    private val _ready = MutableStateFlow(false)
    /** True from the server's ready until the call starts ending; a state, so a late collector can't miss it. */
    val ready: StateFlow<Boolean> = _ready.asStateFlow()

    private val _muted = MutableStateFlow(false)
    /** Mic muted; the engine is the single owner, the UI only reads it. */
    val muted: StateFlow<Boolean> = _muted.asStateFlow()
    @Volatile private var socket: CallSocket? = null
    // Each chunk carries the clear() epoch it arrived in; chunks from before a clear are dropped,
    // including one the playback loop already took from the channel.
    private val downlink = Channel<Pair<Int, ByteArray>>(Channel.UNLIMITED)
    @Volatile private var epoch = 0
    private var uplinkJob: Job? = null
    private var playbackJob: Job? = null

    fun start(baseUrl: String, callId: String, token: String) {
        if (ending.get() != null) return
        val s = try {
            wsFactory(callWsUrl(baseUrl, callId, token))
        } catch (e: Exception) {
            Log.w(TAG, "invalid backend url: ${e.javaClass.simpleName}")
            return finish("error")
        }
        socket = s
        // hangup() may have run while the socket was being created: it could not close this one.
        if (ending.get() != null) return s.close()
        val playback = guarded {
            try {
                player.start()
                for ((chunkEpoch, pcm) in downlink) {
                    if (chunkEpoch != epoch) continue
                    player.write(pcm)
                    _levels.value = AudioVisualizerHelper.calculateNormalizedAmplitude(pcm)
                }
            } finally {
                player.stop()
            }
        }
        playbackJob = playback
        playback.invokeOnCompletion { _ended.value = ending.get() ?: "error" }
        uplinkJob = guarded { uplink() }
        // A hangup between the check above and the job assignments could not cancel these jobs.
        if (ending.get() != null) {
            uplinkJob?.cancel()
            playback.cancel()
            return s.close()
        }
        s.open(listener)
    }

    fun setMuted(b: Boolean) {
        if (_muted.value == b) return
        _muted.value = b
        if (ending.get() == null) socket?.send(muteMsg(b))
    }

    /** Tells the server why we hang up, then stops at once. No-op once ending. */
    fun hangup(reason: String) {
        if (ending.get() != null) return
        socket?.send(hangupMsg(reason))
        finish(reason)
    }

    private suspend fun uplink() {
        val frame = ByteArray(UPLINK_FRAME_BYTES)
        var filled = 0
        recorder.frames().collect { chunk ->
            var off = 0
            while (off < chunk.size) {
                val n = minOf(UPLINK_FRAME_BYTES - filled, chunk.size - off)
                chunk.copyInto(frame, filled, off, off + n)
                filled += n
                off += n
                if (filled == UPLINK_FRAME_BYTES) {
                    filled = 0
                    // The backend ignores audio before ready and while muted; don't waste it on the wire.
                    if (_ready.value && !_muted.value && socket?.send(frame.copyOf()) == true) {
                        _levels.value = AudioVisualizerHelper.calculateNormalizedAmplitude(frame)
                    }
                }
            }
        }
    }

    private val listener = object : CallSocket.Listener {
        override fun onText(text: String) {
            val msg = parseServerMsg(text) ?: return
            when (msg) {
                is ServerMsg.Ready -> _ready.value = ending.get() == null
                ServerMsg.Clear -> {
                    epoch++
                    player.clear()
                }
                else -> Unit
            }
            _events.tryEmit(msg)
            // Let the goodbye already queued play out before ending.
            if (msg is ServerMsg.Hangup) finish(msg.reason.ifEmpty { "completed" }, drain = true)
        }

        override fun onBinary(bytes: ByteArray) {
            if (ending.get() == null) downlink.trySend(epoch to bytes)
        }

        override fun onClosed(error: Throwable?, code: Int) {
            if (error != null && ending.get() == null) Log.w(TAG, "call socket failed: ${error.javaClass.simpleName}")
            // 4401 bad/used token, 4409 call no longer ringing: the call expired before we got in
            finish(if (code == 4401 || code == 4409) "expired" else "dropped")
        }
    }

    private fun finish(reason: String, drain: Boolean = false) {
        if (!ending.compareAndSet(null, reason)) return
        _ready.value = false
        uplinkJob?.cancel()
        socket?.close()
        if (drain) {
            downlink.close()
        } else {
            downlink.cancel()
            playbackJob?.cancel()
        }
        if (playbackJob == null) _ended.value = reason
    }

    private fun guarded(block: suspend () -> Unit): Job = scope.launch {
        try {
            block()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.e(TAG, "call audio failed", e)
            hangup("error")
        }
    }

    private companion object {
        const val TAG = "CallAudioEngine"
    }
}
