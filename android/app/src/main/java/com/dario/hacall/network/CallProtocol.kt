package com.dario.hacall.network

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.HttpUrl.Companion.toHttpUrl

/** Server→app JSON messages of the call WebSocket (global-constraints.md). */
sealed interface ServerMsg {
    data class Ready(val inRate: Int, val outRate: Int) : ServerMsg
    data class Transcript(val role: String, val text: String, val final: Boolean) : ServerMsg
    data class Action(val status: String, val service: String, val entityId: String, val message: String) : ServerMsg
    data object Clear : ServerMsg
    data class Hangup(val reason: String) : ServerMsg
}

/** Null for unknown types and malformed or incomplete messages. */
fun parseServerMsg(json: String): ServerMsg? = try {
    val o = Json.parseToJsonElement(json).jsonObject
    fun str(key: String) = o[key]?.jsonPrimitive?.contentOrNull
    fun req(key: String) = requireNotNull(str(key)) { key }
    when (str("type")) {
        "ready" -> ServerMsg.Ready(
            o["in_sample_rate"]?.jsonPrimitive?.intOrNull ?: 16000,
            o["out_sample_rate"]?.jsonPrimitive?.intOrNull ?: 24000
        )
        "transcript" -> ServerMsg.Transcript(
            req("role"), req("text"), o["final"]?.jsonPrimitive?.booleanOrNull ?: false
        )
        "action" -> ServerMsg.Action(req("status"), str("service") ?: "", str("entity_id") ?: "", str("message") ?: "")
        "clear" -> ServerMsg.Clear
        "hangup" -> ServerMsg.Hangup(str("reason") ?: "")
        else -> null
    }
} catch (e: Exception) {
    null
}

fun hangupMsg(reason: String): String = buildJsonObject {
    put("type", "hangup")
    put("reason", reason)
}.toString()

fun muteMsg(muted: Boolean): String = buildJsonObject {
    put("type", "mute")
    put("muted", muted)
}.toString()

/** `wss://<backend>/ws/call/{callId}?token=…` (ws:// only for an http backend). Contains the token: never log it. */
fun callWsUrl(baseUrl: String, callId: String, token: String): String =
    baseUrl.trim().toHttpUrl().newBuilder()
        .addPathSegments("ws/call")
        .addPathSegment(callId)
        .addQueryParameter("token", token)
        .build()
        .toString()
        .replaceFirst("http", "ws")
