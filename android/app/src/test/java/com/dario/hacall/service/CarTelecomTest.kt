package com.dario.hacall.service

import android.os.ParcelUuid
import android.telecom.CallAudioState
import android.telecom.DisconnectCause
import androidx.core.telecom.CallEndpointCompat
import com.google.common.truth.Truth.assertThat
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class CarTelecomTest {

    private fun endpoint(type: Int) = CallEndpointCompat("e$type", type, ParcelUuid(UUID.randomUUID()))

    @Test
    fun endpointTypesMapToTelecomRoutes() {
        assertThat(routeOf(CallEndpointCompat.TYPE_BLUETOOTH)).isEqualTo(CallAudioState.ROUTE_BLUETOOTH)
        assertThat(routeOf(CallEndpointCompat.TYPE_SPEAKER)).isEqualTo(CallAudioState.ROUTE_SPEAKER)
        assertThat(routeOf(CallEndpointCompat.TYPE_EARPIECE)).isEqualTo(CallAudioState.ROUTE_EARPIECE)
        assertThat(routeOf(CallEndpointCompat.TYPE_WIRED_HEADSET)).isEqualTo(CallAudioState.ROUTE_WIRED_HEADSET)
        assertThat(routeOf(CallEndpointCompat.TYPE_UNKNOWN)).isEqualTo(0)
    }

    @Test
    fun speakerOffPrefersTheCar() {
        val all = listOf(endpoint(CallEndpointCompat.TYPE_EARPIECE), endpoint(CallEndpointCompat.TYPE_SPEAKER), endpoint(CallEndpointCompat.TYPE_BLUETOOTH))
        assertThat(speakerEndpoint(false, all)?.type).isEqualTo(CallEndpointCompat.TYPE_BLUETOOTH)
        assertThat(speakerEndpoint(true, all)?.type).isEqualTo(CallEndpointCompat.TYPE_SPEAKER)
        assertThat(speakerEndpoint(false, all.take(2))?.type).isEqualTo(CallEndpointCompat.TYPE_EARPIECE)
        assertThat(speakerEndpoint(true, emptyList())).isNull()
    }

    @Test
    fun onlyCausesCoreTelecomAcceptsPassThrough() {
        assertThat(telecomCause(DisconnectCause(DisconnectCause.REJECTED)).code).isEqualTo(DisconnectCause.REJECTED)
        assertThat(telecomCause(DisconnectCause(DisconnectCause.REMOTE)).code).isEqualTo(DisconnectCause.REMOTE)
        assertThat(telecomCause(DisconnectCause(DisconnectCause.ERROR)).code).isEqualTo(DisconnectCause.LOCAL)
        assertThat(telecomCause(null).code).isEqualTo(DisconnectCause.LOCAL)
    }

    @Test
    fun outgoingCallIsActiveAtOnce() {
        val conn = HACallConnection(callId = "out-1", ruleTitle = "Casa", isIncoming = false)
        assertThat(conn.stateFlow.value).isEqualTo(CallState.DIALING)
        conn.activateOutgoing()
        assertThat(conn.stateFlow.value).isEqualTo(CallState.ACTIVE)
        conn.onDisconnect()
        assertThat(conn.stateFlow.value).isEqualTo(CallState.DISCONNECTED)
        assertThat(telecomCause(conn.disconnectCause).code).isEqualTo(DisconnectCause.LOCAL)
    }

    @Test
    fun speakerGoesThroughCoreTelecomWhileMirrored() {
        val conn = HACallConnection(callId = "out-2", ruleTitle = "Casa", isIncoming = false)
        val asked = mutableListOf<Boolean>()
        conn.speakerRequest = { asked += it }
        CallEngineHolder.set(null, conn)
        CallEngineHolder.setSpeaker(true)
        CallEngineHolder.setSpeaker(false)
        CallEngineHolder.set(null)
        assertThat(asked).containsExactly(true, false).inOrder()
    }
}
