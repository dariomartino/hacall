package com.dario.hacall.service

import android.content.Context
import android.graphics.Bitmap
import android.util.Log
import com.dario.hacall.HACallApp
import com.dario.hacall.network.BackendApi
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient

sealed interface CallEvent {
    data class Answered(val callId: String) : CallEvent
    data class Rejected(val callId: String) : CallEvent
    data class Disconnected(val callId: String) : CallEvent
    data class HoldChanged(val callId: String, val isHold: Boolean) : CallEvent
    data class AudioStateChanged(val isMuted: Boolean, val route: Int) : CallEvent
}

/** A call the user answered: Task A3 opens the WebSocket with these. */
data class AnsweredCall(
    val callId: String,
    val callToken: String,
    val personaId: String?,
    val title: String
) {
    override fun toString() = "AnsweredCall(callId=$callId, callToken=***, personaId=$personaId, title=$title)"
}

/** Resolved persona presentation for a ringing call, built in-process by the FCM service. */
class CallerInfo(
    val callId: String,
    val name: String,
    val avatar: Bitmap?,
    /** Null = system default ringtone. */
    val ringtoneUri: String?,
    val vibrate: Boolean
)

object HACallConnectionManager {
    private const val TAG = "HACallManager"

    private val _activeConnection = MutableStateFlow<HACallConnection?>(null)
    val activeConnection: StateFlow<HACallConnection?> = _activeConnection.asStateFlow()

    private val _callEvents = MutableSharedFlow<CallEvent>(extraBufferCapacity = 64)
    val callEvents: SharedFlow<CallEvent> = _callEvents.asSharedFlow()

    private val _answeredCall = MutableStateFlow<AnsweredCall?>(null)
    /** Set when the user answers; cleared when that call disconnects. */
    val answeredCall: StateFlow<AnsweredCall?> = _answeredCall.asStateFlow()

    // shortcut: one ringing call at a time, the next push overwrites it.
    @Volatile var pendingCaller: CallerInfo? = null

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val httpClient by lazy { OkHttpClient() }

    fun setActiveConnection(connection: HACallConnection?) {
        _activeConnection.value = connection
    }

    fun getActiveConnection(): HACallConnection? = _activeConnection.value

    fun callerFor(callId: String): CallerInfo? = pendingCaller?.takeIf { it.callId == callId }

    fun clearPendingCaller(callId: String) {
        if (pendingCaller?.callId == callId) pendingCaller = null
    }

    fun markAnswered(call: AnsweredCall) {
        _answeredCall.value = call
    }

    /** Answers via the Telecom connection, or directly when ringing came from the fallback notification. */
    fun answer(context: Context, call: AnsweredCall) {
        val conn = getActiveConnection()
        if (conn != null && conn.callId == call.callId) {
            conn.onAnswer()
        } else {
            markAnswered(call)
            val notifications = CallNotificationManager.getInstance(context)
            notifications.cancelRingingNotification(call.callId)
            // Same as HACallConnection.onAnswer: an ongoing call notification for the in-call phase.
            notifications.startActiveCallForeground(call.callId, call.title)
            notifyCallAnswered(call.callId)
        }
    }

    /**
     * Rejects via the Telecom connection, or directly (fallback notification): cancel ringing and decline.
     * Returns the decline job on the direct path, null when the connection handled it.
     */
    fun reject(context: Context, callId: String): Job? {
        val conn = getActiveConnection()
        if (conn != null && conn.callId == callId) {
            conn.onReject()
            return null
        }
        CallNotificationManager.getInstance(context).cancelRingingNotification(callId)
        notifyCallRejected(callId)
        return decline(callId, "rejected")
    }

    /** Requests a decline; replaceable so tests can record declines instead of hitting the network. */
    fun decline(callId: String, reason: String): Job = declineAction(callId, reason)

    /** POST /api/calls/{id}/decline off the caller's thread; failures are only logged (backend times out at 60 s). */
    val restDecline: (String, String) -> Job = { callId, reason -> restDeclineJob(callId, reason) }

    @Volatile var declineAction: (String, String) -> Job = restDecline

    private fun restDeclineJob(callId: String, reason: String): Job = scope.launch {
        try {
            val prefs = HACallApp.userPreferences
            val key = prefs.deviceKey ?: return@launch
            val url = prefs.userSettingsFlow.first().backendUrl
            BackendApi(url, key, httpClient).decline(callId, reason)
        } catch (e: Exception) {
            Log.w(TAG, "decline($callId, $reason) failed", e)
        }
    }

    fun notifyCallAnswered(callId: String) {
        _callEvents.tryEmit(CallEvent.Answered(callId))
    }

    fun notifyCallRejected(callId: String) {
        _callEvents.tryEmit(CallEvent.Rejected(callId))
        if (_activeConnection.value?.callId == callId) {
            _activeConnection.value = null
        }
    }

    fun notifyCallDisconnected(callId: String) {
        _callEvents.tryEmit(CallEvent.Disconnected(callId))
        if (_activeConnection.value?.callId == callId) {
            _activeConnection.value = null
        }
        if (_answeredCall.value?.callId == callId) {
            _answeredCall.value = null
        }
    }

    fun notifyCallHoldChanged(callId: String, isHold: Boolean) {
        _callEvents.tryEmit(CallEvent.HoldChanged(callId, isHold))
    }

    fun notifyAudioStateChanged(isMuted: Boolean, route: Int) {
        _callEvents.tryEmit(CallEvent.AudioStateChanged(isMuted, route))
    }

    /** Hangs up via the Telecom connection, or ends a fallback call (no connection) directly. */
    fun endActiveCall(context: Context, callId: String) {
        val conn = getActiveConnection()
        if (conn != null && conn.callId == callId) {
            conn.onDisconnect()
            return
        }
        CallNotificationManager.getInstance(context).cancelActiveCallForeground()
        notifyCallDisconnected(callId)
    }

    fun answerActiveCall() {
        _activeConnection.value?.onAnswer()
    }

    fun rejectActiveCall() {
        _activeConnection.value?.onReject()
    }
}
