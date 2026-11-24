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
