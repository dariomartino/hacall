package com.dario.hacall.service

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.telecom.CallAudioState
import android.telecom.Connection
import android.telecom.DisconnectCause
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

enum class CallState {
    IDLE, RINGING, DIALING, ACTIVE, ON_HOLD, DISCONNECTED
}

class HACallConnection(
    private val context: Context? = null,
    val isIncoming: Boolean = true
) : Connection() {

    var callId: String = ""
    var ruleId: String? = null
    var title: String = ""
    var prompt: String = ""
    var priority: String = "medium"

    constructor(callId: String, ruleTitle: String, isIncoming: Boolean = true) : this(null, isIncoming) {
        this.callId = callId
        this.title = ruleTitle
    }

    private val _stateFlow = MutableStateFlow(if (isIncoming) CallState.RINGING else CallState.DIALING)
    val stateFlow: StateFlow<CallState> = _stateFlow.asStateFlow()

    private val audioManager = context?.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
    private var audioFocusRequest: AudioFocusRequest? = null

    init {
        audioModeIsVoip = true
    }

    override fun onShowIncomingCallUi() {
        context?.let {
            CallNotificationManager.getInstance(it).showIncomingCallNotification(
                callId = callId,
                title = title,
                prompt = prompt,
                priority = priority
            )
        }
    }

    override fun onAnswer(videoState: Int) {
        onAnswer()
    }

    override fun onAnswer() {
        setActive()
        _stateFlow.value = CallState.ACTIVE
        acquireAudioFocus()
        context?.let { ctx ->
            CallNotificationManager.getInstance(ctx).cancelRingingNotification(callId)
            CallNotificationManager.getInstance(ctx).startActiveCallForeground(callId, title)
        }
        HACallConnectionManager.notifyCallAnswered(callId)
    }

    override fun onReject() {
        setDisconnected(DisconnectCause(DisconnectCause.REJECTED, "Chiamata rifiutata dall'utente"))
        _stateFlow.value = CallState.DISCONNECTED
        releaseAudioFocus()
        context?.let { ctx ->
            CallNotificationManager.getInstance(ctx).cancelRingingNotification(callId)
        }
        HACallConnectionManager.notifyCallRejected(callId)
        destroy()
    }

    override fun onDisconnect() {
        setDisconnected(DisconnectCause(DisconnectCause.LOCAL, "Chiamata terminata"))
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
