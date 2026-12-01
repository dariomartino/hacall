package com.dario.hacall.service

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.telecom.CallAudioState
import android.telecom.Connection
import android.telecom.DisconnectCause
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

const val RINGING_TIMEOUT_MS = 45_000L

enum class CallState {
    IDLE, RINGING, DIALING, ACTIVE, ON_HOLD, DISCONNECTED
}

class HACallConnection(
    private val context: Context? = null,
    val isIncoming: Boolean = true
) : Connection() {

    var callId: String = ""
    var callToken: String = ""
    var title: String = ""
    var personaId: String? = null
    var level: String = ""
    var ts: Long = System.currentTimeMillis()
    var links: List<Link> = emptyList()

    constructor(callId: String, ruleTitle: String, isIncoming: Boolean = true) : this(null, isIncoming) {
        this.callId = callId
        this.title = ruleTitle
    }

    private val _stateFlow = MutableStateFlow(if (isIncoming) CallState.RINGING else CallState.DIALING)
    val stateFlow: StateFlow<CallState> = _stateFlow.asStateFlow()

    private val audioManager = context?.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
    private var audioFocusRequest: AudioFocusRequest? = null

    private var telecomMuted = false

    /** Set while Core-Telecom mirrors this call (Android Auto): speaker on/off goes through it. */
    @Volatile var speakerRequest: ((Boolean) -> Unit)? = null

    private val handler = Handler(Looper.getMainLooper())
    private val noAnswerTimeout = Runnable { onNoAnswer() }

    init {
        audioModeIsVoip = true
    }

    /** Declines with "no_answer" if still ringing after [timeoutMs]. */
    fun startRingingTimeout(timeoutMs: Long = RINGING_TIMEOUT_MS) {
        handler.postDelayed(noAnswerTimeout, timeoutMs)
    }

    private fun onNoAnswer() {
        if (state != STATE_RINGING) return
        setDisconnected(DisconnectCause(DisconnectCause.MISSED, "Nessuna risposta"))
        _stateFlow.value = CallState.DISCONNECTED
        context?.let { ctx ->
            CallNotificationManager.getInstance(ctx).cancelRingingNotification(callId)
            CallNotificationManager.getInstance(ctx).showMissedCallNotification(callId, title, "Nessuna risposta")
        }
        HACallConnectionManager.decline(callId, "no_answer")
        HACallConnectionManager.notifyCallDisconnected(callId)
        destroy()
    }

    override fun onShowIncomingCallUi() {
        context?.let {
            CallNotificationManager.getInstance(it).showIncomingCallNotification(
                IncomingCall(callId, callToken, title, personaId, level, ts, links),
                HACallConnectionManager.callerFor(callId)
            )
        }
    }

    override fun onAnswer(videoState: Int) {
        onAnswer()
    }

    override fun onAnswer() {
        handler.removeCallbacks(noAnswerTimeout)
        setActive()
        _stateFlow.value = CallState.ACTIVE
        acquireAudioFocus()
        val call = AnsweredCall(callId, callToken, personaId, title)
        HACallConnectionManager.markAnswered(call)
        HACallConnectionManager.notifyCallAnswered(callId)
        context?.let { ctx ->
            CallNotificationManager.getInstance(ctx).cancelRingingNotification(callId)
            CallAudioService.start(ctx, call)
        }
    }

    /** An outgoing call the backend accepted: active at once, with the call's audio focus. */
    fun activateOutgoing() {
        setActive()
        _stateFlow.value = CallState.ACTIVE
        acquireAudioFocus()
    }

    override fun onReject() {
        handler.removeCallbacks(noAnswerTimeout)
        setDisconnected(DisconnectCause(DisconnectCause.REJECTED, "Chiamata rifiutata dall'utente"))
        _stateFlow.value = CallState.DISCONNECTED
        releaseAudioFocus()
        context?.let { ctx ->
            CallNotificationManager.getInstance(ctx).cancelRingingNotification(callId)
        }
        HACallConnectionManager.decline(callId, "rejected")
        HACallConnectionManager.notifyCallRejected(callId)
        destroy()
    }

    override fun onDisconnect() {
        handler.removeCallbacks(noAnswerTimeout)
        // Ended by the system while still ringing: tell the backend so it does not wait 60 s.
        if (state == STATE_RINGING) HACallConnectionManager.decline(callId, "rejected")
        context?.let { CallNotificationManager.getInstance(it).cancelRingingNotification(callId) }
        // Only an answered call owns the engine; a second ringing call must not hang it up.
        if (state == STATE_ACTIVE || state == STATE_HOLDING) CallEngineHolder.current.value?.hangup("user")
        endCall(DisconnectCause(DisconnectCause.LOCAL, "Chiamata terminata"))
    }

    /** Disconnects with [cause] and releases everything; used by onDisconnect and when the call audio ends. */
    fun endCall(cause: DisconnectCause) {
        if (state == STATE_DISCONNECTED) return
        handler.removeCallbacks(noAnswerTimeout)
        setDisconnected(cause)
        _stateFlow.value = CallState.DISCONNECTED
        releaseAudioFocus()
        context?.let { ctx ->
            CallNotificationManager.getInstance(ctx).cancelActiveCallForeground()
        }
        HACallConnectionManager.notifyCallDisconnected(callId)
        destroy()
    }

    override fun onSilence() {
        context?.let {
            CallNotificationManager.getInstance(it).silenceRinging()
        }
    }

    override fun onHold() {
        setOnHold()
        _stateFlow.value = CallState.ON_HOLD
        HACallConnectionManager.notifyCallHoldChanged(callId, isHold = true)
    }

    override fun onUnhold() {
        setActive()
        _stateFlow.value = CallState.ACTIVE
        HACallConnectionManager.notifyCallHoldChanged(callId, isHold = false)
    }

    override fun onCallAudioStateChanged(state: CallAudioState?) {
        super.onCallAudioStateChanged(state)
        state?.let {
            // Self-managed calls can't set Telecom's mute flag, so it stays false while the UI mutes
            // the engine: forward only real Telecom transitions, or a route change would unmute the mic.
            if (it.isMuted != telecomMuted) {
                telecomMuted = it.isMuted
                CallEngineHolder.current.value?.setMuted(it.isMuted)
            }
            HACallConnectionManager.notifyAudioStateChanged(
                isMuted = it.isMuted,
                route = it.route
            )
        }
    }

    private fun acquireAudioFocus() {
        val am = audioManager ?: return
        am.mode = AudioManager.MODE_IN_COMMUNICATION
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val playbackAttributes = AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build()
            audioFocusRequest = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_EXCLUSIVE)
                .setAudioAttributes(playbackAttributes)
                .setAcceptsDelayedFocusGain(false)
                .setOnAudioFocusChangeListener { focusChange ->
                    if (focusChange == AudioManager.AUDIOFOCUS_LOSS) {
                        onDisconnect()
                    }
                }
                .build()
            audioFocusRequest?.let { am.requestAudioFocus(it) }
        } else {
            @Suppress("DEPRECATION")
            am.requestAudioFocus(
                null,
                AudioManager.STREAM_VOICE_CALL,
                AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_EXCLUSIVE
            )
        }
    }

    private fun releaseAudioFocus() {
        val am = audioManager ?: return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            audioFocusRequest?.let { am.abandonAudioFocusRequest(it) }
        } else {
            @Suppress("DEPRECATION")
            am.abandonAudioFocus(null)
        }
        am.mode = AudioManager.MODE_NORMAL
    }
}
