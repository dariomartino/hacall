package com.dario.hacall.ui.car

import com.dario.hacall.service.AnsweredCall
import com.dario.hacall.service.CallState
import com.dario.hacall.ui.call.ActiveCallUiState
import com.google.common.truth.Truth.assertThat
import org.junit.Test

class CarCallViewTest {

    @Test
    fun idleOffersTheCall() {
        assertThat(carCallView(null, null, null).hangup).isFalse()
        assertThat(carCallView(null, null, CAR_NOT_PAIRED)).isEqualTo(CarCallView(CAR_NOT_PAIRED, hangup = false))
    }

    @Test
    fun placedCallShowsItsStateAndHangUp() {
        val dialing = ActiveCallUiState(title = "Chiama casa", dialing = true)
        assertThat(carCallView(dialing, null, null)).isEqualTo(CarCallView("Chiamata in corso…", hangup = true))
        val live = dialing.copy(dialing = false, connected = true, personaName = "Maria")
        assertThat(carCallView(live, null, null)).isEqualTo(CarCallView("In linea con Maria", hangup = true))
    }

    @Test
    fun endedCallShowsTheReasonWithoutHangUp() {
        val ended = ActiveCallUiState(callState = CallState.DISCONNECTED, endMessage = "Assistente non disponibile")
        assertThat(carCallView(ended, null, null)).isEqualTo(CarCallView("Assistente non disponibile", hangup = false))
    }

    @Test
    fun answeredIncomingCallCanBeHungUp() {
        val call = AnsweredCall("c1", "t", null, "Allarme")
        assertThat(carCallView(null, call, null)).isEqualTo(CarCallView("In linea con Allarme", hangup = true))
    }
}
