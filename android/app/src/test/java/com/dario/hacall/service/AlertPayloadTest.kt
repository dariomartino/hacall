package com.dario.hacall.service

import com.google.common.truth.Truth.assertThat
import org.junit.Test

class AlertPayloadTest {

    private val base = mapOf(
        "type" to "alert", "request_id" to "r-1", "title" to "Porta aperta",
        "context" to "Da 10 minuti", "level" to "urgente", "can_handle" to "1"
    )

    @Test
    fun parseAlertValid() {
        val a = parseAlert(base)!!
        assertThat(a.requestId).isEqualTo("r-1")
        assertThat(a.title).isEqualTo("Porta aperta")
        assertThat(a.context).isEqualTo("Da 10 minuti")
        assertThat(a.level).isEqualTo("urgente")
        assertThat(a.canHandle).isTrue()
    }

    @Test
    fun parseAlertMissingRequestIdIsNull() {
        assertThat(parseAlert(base - "request_id")).isNull()
        assertThat(parseAlert(base + ("request_id" to " "))).isNull()
        assertThat(parseAlert(base - "title")).isNull()
        assertThat(parseAlert(base + ("level" to "boh"))).isNull()
    }

    @Test
    fun parseAlertCanHandleFlag() {
        assertThat(parseAlert(base + ("can_handle" to "0"))!!.canHandle).isFalse()
        assertThat(parseAlert(base - "can_handle")!!.canHandle).isFalse()
    }
}
