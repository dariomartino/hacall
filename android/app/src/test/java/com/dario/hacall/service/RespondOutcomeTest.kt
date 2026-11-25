package com.dario.hacall.service

import com.google.common.truth.Truth.assertThat
import org.junit.Test

class RespondOutcomeTest {

    @Test
    fun successCancelsExceptHandle() {
        for (a in listOf("call", "ignore", "suppress")) assertThat(respondOutcome(a, null)).isEqualTo(RespondOutcome.CANCEL)
        assertThat(respondOutcome("handle", null)).isEqualTo(RespondOutcome.KEEP)
    }

    @Test
    fun conflictShowsAlreadyClosedForCallAndHandle() {
        assertThat(respondOutcome("call", 409)).isEqualTo(RespondOutcome.ALREADY_CLOSED)
        assertThat(respondOutcome("handle", 409)).isEqualTo(RespondOutcome.ALREADY_CLOSED)
        assertThat(respondOutcome("ignore", 409)).isEqualTo(RespondOutcome.CANCEL)
        assertThat(respondOutcome("suppress", 409)).isEqualTo(RespondOutcome.CANCEL)
        assertThat(respondOutcome("call", 404)).isEqualTo(RespondOutcome.CANCEL)
        assertThat(respondOutcome("call", 500)).isEqualTo(RespondOutcome.RETRY)
    }
}
