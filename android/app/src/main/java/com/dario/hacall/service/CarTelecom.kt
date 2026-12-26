package com.dario.hacall.service

import android.content.Context
import android.net.Uri
import android.telecom.CallAudioState
import android.telecom.Connection
import android.telecom.DisconnectCause
import android.telecom.PhoneAccount
import android.util.Log
import androidx.car.app.connection.CarConnection
import androidx.core.telecom.CallAttributesCompat
import androidx.core.telecom.CallControlScope
import androidx.core.telecom.CallEndpointCompat
import androidx.core.telecom.CallsManager
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Telecom route for a Core-Telecom endpoint type, as [HACallConnection.onCallAudioStateChanged] expects. */
fun routeOf(endpointType: Int): Int = when (endpointType) {
    CallEndpointCompat.TYPE_EARPIECE -> CallAudioState.ROUTE_EARPIECE
    CallEndpointCompat.TYPE_BLUETOOTH -> CallAudioState.ROUTE_BLUETOOTH
    CallEndpointCompat.TYPE_WIRED_HEADSET -> CallAudioState.ROUTE_WIRED_HEADSET
    CallEndpointCompat.TYPE_SPEAKER -> CallAudioState.ROUTE_SPEAKER
    else -> 0
}

/** Speaker on: the speaker. Off: the car or headset (Bluetooth), then a wired headset, then the earpiece. */
fun speakerEndpoint(on: Boolean, available: List<CallEndpointCompat>): CallEndpointCompat? {
    fun of(type: Int) = available.firstOrNull { it.type == type }
    return if (on) of(CallEndpointCompat.TYPE_SPEAKER)
    else of(CallEndpointCompat.TYPE_BLUETOOTH) ?: of(CallEndpointCompat.TYPE_WIRED_HEADSET) ?: of(CallEndpointCompat.TYPE_EARPIECE)
}

/** Core-Telecom accepts only LOCAL, REMOTE, REJECTED and MISSED; anything else ends as LOCAL. */
fun telecomCause(cause: DisconnectCause?): DisconnectCause = when (cause?.code) {
    DisconnectCause.LOCAL, DisconnectCause.REMOTE, DisconnectCause.REJECTED, DisconnectCause.MISSED -> cause
    else -> DisconnectCause(DisconnectCause.LOCAL)
}

/**
 * While the phone projects to Android Auto, calls also go through Core-Telecom so the car shows them,
 * answers and hangs up, and routes the audio. The [HACallConnection] stays the call's state machine
 * (not attached to a ConnectionService); this object mirrors it to Telecom and back.
 * Outside the car nothing changes: incoming calls use [HACallConnectionService], outgoing calls the fallback path.
 */
object CarTelecom {
    private const val TAG = "CarTelecom"
    private val ADDRESS = Uri.fromParts(PhoneAccount.SCHEME_SIP, "assistant@homeassistant.local", null)

    @Volatile private var carType = CarConnection.CONNECTION_TYPE_NOT_CONNECTED
    private val typeKnown = CountDownLatch(1)
    @Volatile private var calls: CallsManager? = null

    /** At app start, on the main thread (CarConnection is a LiveData). */
    fun init(context: Context) {
        try {
            calls = CallsManager(context).apply { registerAppWithTelecom(CallsManager.CAPABILITY_BASELINE) }
            CarConnection(context).type.observeForever { carType = it; typeKnown.countDown() }
        } catch (e: Exception) {
            calls = null
            Log.w(TAG, "Core-Telecom unavailable: calls never go through the car", e)
        }
    }

    /** True while the phone projects to Android Auto; [waitMs] covers a cold start still waiting for the first answer. */
    fun inCar(waitMs: Long = 0): Boolean {
        if (calls == null) return false
        if (waitMs > 0) typeKnown.await(waitMs, TimeUnit.MILLISECONDS)
        return carType == CarConnection.CONNECTION_TYPE_PROJECTION
    }

    /** Rings [call] in the car; the caller still posts the ringing notification (Core-Telecom wants one within 5 s). */
    fun ringIncoming(context: Context, call: IncomingCall, callerName: String) {
        val conn = HACallConnectionService.incomingConnection(context, call, callerName)
        HACallConnectionManager.setActiveConnection(conn)
        add(conn, callerName)
    }

    /**
     * The backend accepted Dario's call: it is active at once (there is no remote ringing).
     * [onAdded] runs on the main thread, after this returns: true once Telecom has the call, false if it refused it.
     */
    fun startOutgoing(context: Context, call: AnsweredCall, onAdded: (Boolean) -> Unit) {
        val conn = HACallConnection(context, isIncoming = false).apply {
            callId = call.callId
            callToken = call.callToken
            title = call.title
            personaId = call.personaId
        }
        HACallConnectionManager.setActiveConnection(conn)
        conn.activateOutgoing()
        add(conn, call.title, onAdded)
    }

    private fun add(conn: HACallConnection, name: String, onAdded: (Boolean) -> Unit = {}) {
        val cm = calls ?: return
        HACallConnectionManager.scope.launch {
            var added = false
            try {
                cm.addCall(
                    CallAttributesCompat(
                        displayName = name.ifBlank { "Home Assistant" },
                        address = ADDRESS,
                        direction = if (conn.isIncoming) CallAttributesCompat.DIRECTION_INCOMING
                        else CallAttributesCompat.DIRECTION_OUTGOING,
                        callType = CallAttributesCompat.CALL_TYPE_AUDIO_CALL,
                        callCapabilities = 0 // no hold: another call answered ends ours, as the AI cannot wait
                    ),
                    onAnswer = { onMain { if (conn.state == Connection.STATE_RINGING) conn.onAnswer() } },
                    onDisconnect = {
                        onMain {
                            when (conn.state) {
                                Connection.STATE_DISCONNECTED -> Unit
                                Connection.STATE_RINGING -> conn.onReject()
                                else -> conn.onDisconnect()
                            }
                        }
                    },
                    onSetActive = {},
                    onSetInactive = {}
                ) {
                    added = true
                    launch { onMain { onAdded(true) } }
                    mirror(conn)
                }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                // The connection works without Telecom: the call goes on, only not in the car.
                Log.w(TAG, "addCall failed for ${conn.callId}", e)
                if (!added) onMain { onAdded(false) }
            }
        }
    }

    private suspend fun onMain(block: () -> Unit) = withContext(Dispatchers.Main) { block() }

    private fun CallControlScope.mirror(conn: HACallConnection) {
        var endpoints = emptyList<CallEndpointCompat>()
        val audio = launch(Dispatchers.Main) {
            combine(currentCallEndpoint, availableEndpoints, isMuted) { current, available, muted ->
                endpoints = available
                CallAudioState(muted, routeOf(current.type), available.fold(0) { mask, e -> mask or routeOf(e.type) })
            }.collect { conn.onCallAudioStateChanged(it) }
        }
        conn.speakerRequest = { on -> launch { speakerEndpoint(on, endpoints)?.let { requestEndpointChange(it) } } }
        launch {
            val first = conn.stateFlow.first { it == CallState.ACTIVE || it == CallState.DISCONNECTED }
            if (first == CallState.ACTIVE) {
                if (conn.isIncoming) answer(CallAttributesCompat.CALL_TYPE_AUDIO_CALL) else setActive()
            }
            conn.stateFlow.first { it == CallState.DISCONNECTED }
            conn.speakerRequest = null
            audio.cancel()
            disconnect(telecomCause(conn.disconnectCause))
        }
    }
}
