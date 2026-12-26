package com.dario.hacall.service

import android.Manifest
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.os.IBinder
import android.telecom.CallAudioState
import android.telecom.Connection
import android.telecom.DisconnectCause
import android.util.Log
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.dario.hacall.HACallApp
import com.dario.hacall.audio.AudioRecorder
import com.dario.hacall.audio.AudioTrackPlayer
import com.dario.hacall.audio.CallAudioEngine
import com.dario.hacall.network.WebSocketCallClient
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/** The engine of the call in progress, for the in-call UI (A4). */
object CallEngineHolder {
    private val _current = MutableStateFlow<CallAudioEngine?>(null)
    val current: StateFlow<CallAudioEngine?> = _current.asStateFlow()

    // The Telecom connection of the current call (null on the fallback path), captured at answer time.
    @Volatile private var connection: HACallConnection? = null

    internal fun set(engine: CallAudioEngine?, conn: HACallConnection? = null) {
        connection = conn
        _current.value = engine
    }

    /** Speaker on/off: through Telecom on the Telecom path, AudioManager on the fallback path. */
    fun setSpeaker(on: Boolean) {
        val conn = connection
        conn?.speakerRequest?.let { it(on); return }
        if (conn != null && conn.state == Connection.STATE_ACTIVE) {
            @Suppress("DEPRECATION") // getCallAudioState: the replacement needs API 34
            val bluetooth = (conn.callAudioState?.supportedRouteMask ?: 0) and CallAudioState.ROUTE_BLUETOOTH != 0
            conn.setAudioRoute(
                when {
                    on -> CallAudioState.ROUTE_SPEAKER
                    bluetooth -> CallAudioState.ROUTE_BLUETOOTH
                    else -> CallAudioState.ROUTE_WIRED_OR_EARPIECE
                }
            )
            return
        }
        val am = HACallApp.instance.getSystemService(AudioManager::class.java) ?: return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            if (on) {
                am.availableCommunicationDevices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
                    ?.let { am.setCommunicationDevice(it) }
            } else {
                am.clearCommunicationDevice()
            }
        } else {
            @Suppress("DEPRECATION")
            am.isSpeakerphoneOn = on
        }
    }
}

/** Fallback path: another app taking focus (a GSM or VoIP call) must end ours, or the mic keeps streaming. */
fun focusLossEndsCall(focusChange: Int): Boolean =
    focusChange == AudioManager.AUDIOFOCUS_LOSS || focusChange == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT

/** Fallback path: without focus another call owns the audio, so we must not start. */
fun focusGrantAllowsCall(requestResult: Int): Boolean = requestResult == AudioManager.AUDIOFOCUS_REQUEST_GRANTED

/** Telecom disconnect code for an engine end reason. */
fun disconnectCodeFor(reason: String): Int = when (reason) {
    "completed", "timeout" -> DisconnectCause.REMOTE
    "user" -> DisconnectCause.LOCAL
    else -> DisconnectCause.ERROR
}

/**
 * Foreground service (phoneCall|microphone) that owns the [CallAudioEngine] of the answered call.
 * Reads the call from [HACallConnectionManager.answeredCall]; the token never travels in the intent.
 */
class CallAudioService : Service() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var engine: CallAudioEngine? = null
    private var dialJob: Job? = null
    private var callId: String? = null
    private var savedAudioMode: Int? = null
    private var focusRequest: AudioFocusRequest? = null
    // Captured at start: a later push may replace activeConnection before this call ends.
    private var connection: HACallConnection? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (engine != null || dialJob != null) return START_NOT_STICKY
        val dial = if (intent?.action == ACTION_DIAL) pendingDial else null
        val call = if (intent?.action == ACTION_DIAL) null else HACallConnectionManager.answeredCall.value
        try {
            ServiceCompat.startForeground(
                this,
                CallNotificationManager.NOTIFICATION_ID_ACTIVE,
                CallNotificationManager.getInstance(this)
                    .buildActiveCallNotification(call?.callId ?: "", call?.title ?: ""),
                ServiceInfo.FOREGROUND_SERVICE_TYPE_PHONE_CALL or ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
            )
        } catch (e: Exception) {
            Log.e(TAG, "startForeground failed", e)
            call?.let {
                endCall(this, it.callId, "error")
                HACallConnectionManager.decline(it.callId, "rejected") // no audio will ever start: free the backend slot
            }
            if (dial != null && pendingDial === dial) pendingDial = null // dialed() reports the failure
            stopSelf()
            return START_NOT_STICKY
        }
        if (dial != null) {
            dialJob = scope.launch {
                val placed = withTimeoutOrNull(DIAL_TIMEOUT_MS) { dial.await() }
                withContext(Dispatchers.Main) {
                    if (placed != null) {
                        // The dialing notification had no call: its hang-up action must name this one.
                        getSystemService(NotificationManager::class.java)?.notify(
                            CallNotificationManager.NOTIFICATION_ID_ACTIVE,
                            CallNotificationManager.getInstance(this@CallAudioService)
                                .buildActiveCallNotification(placed.callId, placed.title)
                        )
                        begin(placed)
                        // Audio never started (focus refused): free the backend slot now, not after its timeout.
                        if (engine == null) HACallConnectionManager.decline(placed.callId, "rejected")
                    } else {
                        if (pendingDial === dial) pendingDial = null
                        stopSelf()
                    }
                }
            }
            return START_NOT_STICKY
        }
        if (call == null) {
            stopSelf()
            return START_NOT_STICKY
        }
        begin(call)
        return START_NOT_STICKY
    }

    private fun begin(call: AnsweredCall) {
        callId = call.callId

        connection = HACallConnectionManager.activeConnection.value?.takeIf { it.callId == call.callId }
        // Telecom sets the mode and focus for its own calls; the fallback path does it here.
        if (connection == null) {
            val am = getSystemService(AudioManager::class.java)
            am?.let {
                savedAudioMode = it.mode
                it.mode = AudioManager.MODE_IN_COMMUNICATION
                focusRequest = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                    .setAudioAttributes(
                        AudioAttributes.Builder()
                            .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                            .build()
                    )
                    .setOnAudioFocusChangeListener { change ->
                        if (focusLossEndsCall(change)) {
                            Log.w(TAG, "audio focus lost ($change): ending call ${call.callId}")
                            engine?.hangup("error")
                        }
                    }
                    .build()
            }
            val result = focusRequest?.let { am?.requestAudioFocus(it) }
            if (result != null && !focusGrantAllowsCall(result)) {
                Log.w(TAG, "audio focus refused ($result): ending call ${call.callId}")
                endCall(this, call.callId, "error", null)
                stopSelf()
                return
            }
        }

        val e = CallAudioEngine(scope, { url -> WebSocketCallClient(url) }, AudioRecorder(), AudioTrackPlayer(), call.callId)
        engine = e
        CallEngineHolder.set(e, connection)
        scope.launch {
            try {
                e.start(HACallApp.userPreferences.userSettingsFlow.first().backendUrl, call.callId, call.callToken)
            } catch (ex: Exception) {
                Log.e(TAG, "call engine start failed", ex)
                e.hangup("error")
            }
        }
        // Hung up from Telecom, the notification or the UI: answeredCall moves off this call.
        scope.launch {
            HACallConnectionManager.answeredCall.first { it?.callId != call.callId }
            e.hangup("user")
        }
        scope.launch {
            val reason = e.ended.filterNotNull().first()
            Log.i(TAG, "call ${call.callId} ended: $reason")
            withContext(Dispatchers.Main) {
                endCall(this@CallAudioService, call.callId, reason, connection)
                stopSelf()
            }
        }
    }

    override fun onDestroy() {
        engine?.let { e ->
            if (e.ended.value == null) {
                e.hangup("error")
                callId?.let { endCall(this, it, "error", connection) }
            }
            if (CallEngineHolder.current.value === e) CallEngineHolder.set(null)
        }
        savedAudioMode?.let { mode ->
            getSystemService(AudioManager::class.java)?.let {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) it.clearCommunicationDevice()
                focusRequest?.let { req -> it.abandonAudioFocusRequest(req) }
                it.mode = mode
            }
        }
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "CallAudioService"
        private const val ACTION_DIAL = "com.dario.hacall.ACTION_DIAL"
        private const val DIAL_TIMEOUT_MS = 60_000L

        // The outgoing call the dialing service waits for; null when no dialing service is running.
        @Volatile private var pendingDial: CompletableDeferred<AnsweredCall?>? = null

        /**
         * Starts the service for an outgoing call while its screen is visible: a microphone
         * foreground service cannot start from the background, and the ringback may outlast the screen.
         */
        fun startDialing(context: Context) {
            if (!micGranted(context)) return // dialed() then fails and the outgoing call ends with an error
            val d = CompletableDeferred<AnsweredCall?>()
            pendingDial = d
            try {
                ContextCompat.startForegroundService(context, Intent(context, CallAudioService::class.java).setAction(ACTION_DIAL))
            } catch (e: Exception) {
                Log.e(TAG, "cannot start call audio service for dialing", e)
                if (pendingDial === d) pendingDial = null
            }
        }

        /** Hands the placed call (null: abandoned) to the dialing service; false if none is running. */
        fun dialed(call: AnsweredCall?): Boolean {
            val d = pendingDial ?: return false
            pendingDial = null
            return d.complete(call)
        }

        private fun micGranted(context: Context): Boolean {
            if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO)
                == PackageManager.PERMISSION_GRANTED
            ) return true
            // Asking for it at app start is Settings/Home's job (A6); here we can only tell the user.
            CallNotificationManager.getInstance(context).showMicPermissionNotification()
            return false
        }

        /** Starts the call audio for an answered call, or ends the call if the microphone is not allowed. */
        fun start(context: Context, call: AnsweredCall) {
            if (!micGranted(context)) {
                Log.w(TAG, "RECORD_AUDIO not granted: ending call ${call.callId}")
                endCall(context, call.callId, "error")
                return
            }
            try {
                ContextCompat.startForegroundService(context, Intent(context, CallAudioService::class.java))
            } catch (e: Exception) {
                Log.e(TAG, "cannot start call audio service", e)
                endCall(context, call.callId, "error")
            }
        }

        /** Ends [callId] locally: Telecom connection with the mapped cause, or the fallback call. Idempotent. */
        fun endCall(
            context: Context,
            callId: String,
            reason: String,
            conn: HACallConnection? = HACallConnectionManager.activeConnection.value?.takeIf { it.callId == callId }
        ) {
            if (conn != null) {
                conn.endCall(DisconnectCause(disconnectCodeFor(reason)))
            } else if (HACallConnectionManager.answeredCall.value?.callId == callId) {
                CallNotificationManager.getInstance(context).cancelActiveCallForeground()
                HACallConnectionManager.notifyCallDisconnected(callId)
            }
        }
    }
}
