package com.dario.hacall.service

import android.telecom.CallAudioState
import android.telecom.Connection
import android.telecom.DisconnectCause
import com.google.common.truth.Truth.assertThat
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowLooper

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class HACallConnectionTest {

    @Test
    fun testConnectionLifecycleTransitions() {
        val connection = HACallConnection(callId = "call-99", ruleTitle = "Clima Letto")

        // Initial state
        assertThat(connection.callId).isEqualTo("call-99")
        assertThat(connection.title).isEqualTo("Clima Letto")
        assertThat(connection.audioModeIsVoip).isTrue()

        // Set Ringing
        connection.setRinging()
        assertThat(connection.state).isEqualTo(Connection.STATE_RINGING)

        // Answer
        connection.onAnswer()
        assertThat(connection.state).isEqualTo(Connection.STATE_ACTIVE)
        assertThat(connection.stateFlow.value).isEqualTo(CallState.ACTIVE)

        // Hold
        connection.onHold()
        assertThat(connection.state).isEqualTo(Connection.STATE_HOLDING)
        assertThat(connection.stateFlow.value).isEqualTo(CallState.ON_HOLD)

        // Unhold
        connection.onUnhold()
        assertThat(connection.state).isEqualTo(Connection.STATE_ACTIVE)
        assertThat(connection.stateFlow.value).isEqualTo(CallState.ACTIVE)

        // Disconnect
        connection.onDisconnect()
        assertThat(connection.state).isEqualTo(Connection.STATE_DISCONNECTED)
        assertThat(connection.stateFlow.value).isEqualTo(CallState.DISCONNECTED)
        assertThat(connection.disconnectCause.code).isEqualTo(DisconnectCause.LOCAL)
    }

    @Test
    fun testConnectionRejectTransition() {
        val connection = HACallConnection(callId = "call-reject-1", ruleTitle = "Allarme Casa")
        connection.setRinging()

        connection.onReject()
        assertThat(connection.state).isEqualTo(Connection.STATE_DISCONNECTED)
        assertThat(connection.stateFlow.value).isEqualTo(CallState.DISCONNECTED)
        assertThat(connection.disconnectCause.code).isEqualTo(DisconnectCause.REJECTED)
    }

    @Test
    fun ringingTimeoutDisconnectsAsMissed() {
        val connection = HACallConnection(callId = "call-timeout-1", ruleTitle = "Allarme")
        connection.setRinging()
        connection.startRingingTimeout()

        ShadowLooper.idleMainLooper(RINGING_TIMEOUT_MS - 1, java.util.concurrent.TimeUnit.MILLISECONDS)
        assertThat(connection.state).isEqualTo(Connection.STATE_RINGING)

        ShadowLooper.idleMainLooper(1, java.util.concurrent.TimeUnit.MILLISECONDS)
        assertThat(connection.state).isEqualTo(Connection.STATE_DISCONNECTED)
        assertThat(connection.disconnectCause.code).isEqualTo(DisconnectCause.MISSED)
    }

    @Test
    fun answerCancelsTimeoutAndExposesAnsweredCall() {
        val connection = HACallConnection(callId = "call-ans-1", ruleTitle = "Clima").apply {
            callToken = "tok-1"
            personaId = "nonna"
        }
        connection.setRinging()
        connection.startRingingTimeout()
        connection.onAnswer()

        assertThat(HACallConnectionManager.answeredCall.value)
            .isEqualTo(AnsweredCall("call-ans-1", "tok-1", "nonna", "Clima"))
        ShadowLooper.idleMainLooper(RINGING_TIMEOUT_MS, java.util.concurrent.TimeUnit.MILLISECONDS)
        assertThat(connection.state).isEqualTo(Connection.STATE_ACTIVE)

        connection.onDisconnect()
        assertThat(HACallConnectionManager.answeredCall.value).isNull()
    }

    private val ctx: android.content.Context = androidx.test.core.app.ApplicationProvider.getApplicationContext()

    private val declines = mutableListOf<Pair<String, String>>()

    @org.junit.Before
    fun fakeDecline() {
        HACallConnectionManager.declineAction = { id, reason -> declines += id to reason; kotlinx.coroutines.Job() }
        org.robolectric.Shadows.shadowOf(ctx as android.app.Application)
            .grantPermissions(android.Manifest.permission.RECORD_AUDIO)
    }

    @org.junit.After
    fun clearManager() {
        HACallConnectionManager.setActiveConnection(null)
        HACallConnectionManager.declineAction = HACallConnectionManager.restDecline
    }

    @Test
    fun answerRoutesToMatchingConnection() {
        val conn = HACallConnection(callId = "r-1", ruleTitle = "x").apply { setRinging() }
        HACallConnectionManager.setActiveConnection(conn)
        HACallConnectionManager.answer(ctx, AnsweredCall("r-1", "t", null, "x"))
        assertThat(conn.state).isEqualTo(Connection.STATE_ACTIVE)
    }

    @Test
    fun answerWithoutConnectionMarksAnswered() {
        val call = AnsweredCall("r-2", "tok-2", "nonna", "x")
        HACallConnectionManager.answer(ctx, call)
        assertThat(HACallConnectionManager.answeredCall.value).isEqualTo(call)
    }

    @Test
    fun rejectRoutesToMatchingConnection() {
        val conn = HACallConnection(callId = "r-3", ruleTitle = "x").apply { setRinging() }
        HACallConnectionManager.setActiveConnection(conn)
        assertThat(HACallConnectionManager.reject(ctx, "r-3")).isNull()
        assertThat(conn.disconnectCause.code).isEqualTo(DisconnectCause.REJECTED)
    }

    @Test
    fun rejectWithoutMatchingConnectionDeclinesDirectly() {
        val other = HACallConnection(callId = "r-4", ruleTitle = "x").apply { setRinging() }
        HACallConnectionManager.setActiveConnection(other)
        assertThat(HACallConnectionManager.reject(ctx, "r-5")).isNotNull()
        assertThat(other.state).isEqualTo(Connection.STATE_RINGING)
        assertThat(declines).containsExactly("r-5" to "rejected")
    }

    @Test
    fun rejectViaConnectionDeclinesOnce() {
        val conn = HACallConnection(callId = "r-6", ruleTitle = "x").apply { setRinging() }
        HACallConnectionManager.setActiveConnection(conn)
        HACallConnectionManager.reject(ctx, "r-6")
        assertThat(declines).containsExactly("r-6" to "rejected")
    }

    @Test
    fun fallbackAnswerThenEndClearsAnsweredCall() {
        HACallConnectionManager.answer(ctx, AnsweredCall("r-7", "tok-7", null, "x"))
        assertThat(HACallConnectionManager.answeredCall.value?.callId).isEqualTo("r-7")
        HACallConnectionManager.endActiveCall(ctx, "r-7")
        assertThat(HACallConnectionManager.answeredCall.value).isNull()
    }

    @Test
    fun answerStartsCallAudioService() {
        HACallConnectionManager.answer(ctx, AnsweredCall("r-8", "tok-8", null, "x"))
        val started = org.robolectric.Shadows.shadowOf(ctx as android.app.Application).nextStartedService
        assertThat(started?.component?.className).isEqualTo(CallAudioService::class.java.name)
        assertThat(started?.extras).isNull() // the call token stays out of intents
        HACallConnectionManager.endActiveCall(ctx, "r-8")
    }

    @Test
    fun answerWithoutMicPermissionEndsCallWithError() {
        org.robolectric.Shadows.shadowOf(ctx as android.app.Application)
            .denyPermissions(android.Manifest.permission.RECORD_AUDIO)
        val conn = HACallConnection(ctx, isIncoming = true).apply { callId = "r-9"; callToken = "t"; setRinging() }
        HACallConnectionManager.setActiveConnection(conn)
        HACallConnectionManager.answer(ctx, AnsweredCall("r-9", "t", null, "x"))
        assertThat(conn.disconnectCause.code).isEqualTo(DisconnectCause.ERROR)
        assertThat(HACallConnectionManager.answeredCall.value).isNull()
    }

    @OptIn(ExperimentalCoroutinesApi::class)
    @Test
    fun routeChangeDoesNotUnmuteEngine() = runTest {
        val sent = mutableListOf<String>()
        val socket = object : com.dario.hacall.network.CallSocket {
            override fun open(listener: com.dario.hacall.network.CallSocket.Listener) {}
            override fun send(text: String) = true.also { sent += text }
            override fun send(bytes: ByteArray) = true
            override fun close() {}
        }
        val engine = com.dario.hacall.audio.CallAudioEngine(
            backgroundScope, { socket },
            object : com.dario.hacall.audio.PcmSource { override fun frames() = kotlinx.coroutines.flow.emptyFlow<ByteArray>() },
            object : com.dario.hacall.audio.PcmSink {
                override fun start() {}
                override fun write(pcm: ByteArray) {}
                override fun clear() {}
                override fun stop() {}
            }
        )
        engine.start("https://ha.example.com", "m-1", "t")
        CallEngineHolder.set(engine)
        try {
            val conn = HACallConnection(callId = "m-1", ruleTitle = "x")
            engine.setMuted(true) // UI mute
            conn.onCallAudioStateChanged(CallAudioState(false, CallAudioState.ROUTE_SPEAKER, (CallAudioState.ROUTE_SPEAKER or CallAudioState.ROUTE_EARPIECE)))
            assertThat(sent).containsExactly("""{"type":"mute","muted":true}""")

            conn.onCallAudioStateChanged(CallAudioState(true, CallAudioState.ROUTE_SPEAKER, (CallAudioState.ROUTE_SPEAKER or CallAudioState.ROUTE_EARPIECE)))
            conn.onCallAudioStateChanged(CallAudioState(false, CallAudioState.ROUTE_EARPIECE, (CallAudioState.ROUTE_SPEAKER or CallAudioState.ROUTE_EARPIECE)))
            assertThat(sent.last()).isEqualTo("""{"type":"mute","muted":false}""") // a real Telecom unmute still works
        } finally {
            CallEngineHolder.set(null)
        }
    }

    @OptIn(ExperimentalCoroutinesApi::class)
    @Test
    fun testConnectionManagerEvents() = runTest(UnconfinedTestDispatcher()) {
        val events = mutableListOf<CallEvent>()
        val job = launch {
            HACallConnectionManager.callEvents.collect { events.add(it) }
        }

        HACallConnectionManager.notifyCallAnswered("c-1")
        HACallConnectionManager.notifyAudioStateChanged(isMuted = true, route = CallAudioState.ROUTE_SPEAKER)
        HACallConnectionManager.notifyCallHoldChanged("c-1", isHold = true)
        HACallConnectionManager.notifyCallDisconnected("c-1")

        advanceUntilIdle()

        assertThat(events).hasSize(4)
        assertThat(events[0]).isEqualTo(CallEvent.Answered("c-1"))
        assertThat(events[1]).isEqualTo(CallEvent.AudioStateChanged(isMuted = true, route = CallAudioState.ROUTE_SPEAKER))
        assertThat(events[2]).isEqualTo(CallEvent.HoldChanged("c-1", isHold = true))
        assertThat(events[3]).isEqualTo(CallEvent.Disconnected("c-1"))

        job.cancel()
    }
}
