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

    @Test
    fun parseAlertLinks() {
        val json = """[{"title":"Parla","uri":"app://com.oceanwing.battery.cam"},{"title":"Web","uri":"https://x.y"}]"""
        assertThat(parseAlert(base + ("links" to json))!!.links).containsExactly(
            Link("Parla", "app://com.oceanwing.battery.cam"), Link("Web", "https://x.y")
        ).inOrder()
        assertThat(parseAlert(base)!!.links).isEmpty()
    }

    @Test
    fun parseLinksSkipsBadEntriesAndNeverThrows() {
        assertThat(parseLinks(null)).isEmpty()
        assertThat(parseLinks("not json")).isEmpty()
        assertThat(parseLinks("""{"title":"a"}""")).isEmpty()
        assertThat(parseLinks("""[1, {"title":""}, {"title":"a","uri":" "}, {"title":"ok","uri":"x:y"}]"""))
            .containsExactly(Link("ok", "x:y"))
        assertThat(parseLinks("""[{"title":"a","uri":"x:1"},{"title":"b","uri":"x:2"},{"title":"c","uri":"x:3"}]"""))
            .hasSize(2)
    }

    @Test
    fun appPackageOnlyForAppScheme() {
        assertThat(appPackage("app://com.oceanwing.battery.cam")).isEqualTo("com.oceanwing.battery.cam")
        assertThat(appPackage("app://")).isNull()
        assertThat(appPackage("https://x.y")).isNull()
        assertThat(appPackage("intent:#Intent;package=a;end")).isNull()
    }
}
