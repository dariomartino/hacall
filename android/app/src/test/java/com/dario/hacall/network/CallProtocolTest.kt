package com.dario.hacall.network

import com.google.common.truth.Truth.assertThat
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Test

class CallProtocolTest {

    @Test
    fun parsesAllServerMessages() {
        assertThat(parseServerMsg("""{"type":"ready","call_id":"c1","in_sample_rate":16000,"out_sample_rate":24000}"""))
            .isEqualTo(ServerMsg.Ready(16000, 24000))
        assertThat(parseServerMsg("""{"type":"transcript","role":"assistant","text":"Ciao","final":true}"""))
            .isEqualTo(ServerMsg.Transcript("assistant", "Ciao", true))
        assertThat(
            parseServerMsg(
                """{"type":"action","status":"executed","service":"light.turn_on","entity_id":"light.sala","message":"Fatto"}"""
            )
        ).isEqualTo(ServerMsg.Action("executed", "light.turn_on", "light.sala", "Fatto"))
        assertThat(parseServerMsg("""{"type":"clear"}""")).isEqualTo(ServerMsg.Clear)
        assertThat(parseServerMsg("""{"type":"hangup","reason":"completed"}""")).isEqualTo(ServerMsg.Hangup("completed"))
    }

    @Test
    fun unknownTypeIgnored() {
        assertThat(parseServerMsg("""{"type":"something_new","x":1}""")).isNull()
        assertThat(parseServerMsg("""{"text":"no type"}""")).isNull()
        assertThat(parseServerMsg("not json")).isNull()
        assertThat(parseServerMsg("""{"type":"transcript","role":"user"}""")).isNull()
    }

    @Test
    fun clientMessagesMatchWireProtocol() {
        val hangup = Json.parseToJsonElement(hangupMsg("user")).jsonObject
        assertThat(hangup["type"]!!.jsonPrimitive.content).isEqualTo("hangup")
        assertThat(hangup["reason"]!!.jsonPrimitive.content).isEqualTo("user")
        val mute = Json.parseToJsonElement(muteMsg(true)).jsonObject
        assertThat(mute["type"]!!.jsonPrimitive.content).isEqualTo("mute")
        assertThat(mute["muted"]!!.jsonPrimitive.boolean).isTrue()
    }

    @Test
    fun wsUrlFromBackendUrl() {
        assertThat(callWsUrl("https://ha.example.com", "abc", "t_k-1"))
            .isEqualTo("wss://ha.example.com/ws/call/abc?token=t_k-1")
        assertThat(callWsUrl("https://ha.example.com/prefix/", "abc", "t"))
            .isEqualTo("wss://ha.example.com/prefix/ws/call/abc?token=t")
        assertThat(callWsUrl("http://192.168.1.5:8099", "abc", "a+b/c="))
            .isEqualTo("ws://192.168.1.5:8099/ws/call/abc?token=a%2Bb%2Fc%3D")
    }
}
