package com.dario.hacall.network

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.encodeToString
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

class BackendException(val code: Int, val detail: String) : Exception("HTTP $code: $detail")

@Serializable
data class PersonaDto(
    val id: String,
    val name: String,
    @SerialName("ai_name") val aiName: String,
    val tone: String,
    @SerialName("voice_profile") val voiceProfile: String? = null,
    @SerialName("is_default") val isDefault: Boolean = false
)

@Serializable
data class VoiceProfileDto(
    val name: String,
    val type: String,
    // Backend sends "" (or null from an older one) for profiles with no fixed model/voice.
    val model: String = "",
    val voice: String = "",
    // Defaults keep older backends (without these fields) parsing as available.
    val available: Boolean = true,
    val error: String? = null
)

@Serializable
data class VoiceProfilesDto(val profiles: List<VoiceProfileDto>, val default: String)

@Serializable
data class CallDto(
    @SerialName("call_id") val callId: String,
    val title: String = "",
    val context: String = "",
    @SerialName("persona_id") val personaId: String? = null,
    @SerialName("voice_profile") val voiceProfile: String? = null,
    val status: String,
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("answered_at") val answeredAt: Double? = null,
    @SerialName("ended_at") val endedAt: Double? = null,
    @SerialName("end_reason") val endReason: String? = null
)

@Serializable
data class TranscriptLineDto(val role: String, val text: String, val ts: Double = 0.0)

@Serializable
data class ActionDto(
    val service: String,
    @SerialName("entity_id") val entityId: String? = null,
    val status: String = "",
    val message: String = "",
    val ts: Double = 0.0
)

@Serializable
data class CallDetailDto(
    @SerialName("call_id") val callId: String,
    val title: String = "",
    val context: String = "",
    @SerialName("persona_id") val personaId: String? = null,
    @SerialName("voice_profile") val voiceProfile: String? = null,
    val status: String,
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("answered_at") val answeredAt: Double? = null,
    @SerialName("ended_at") val endedAt: Double? = null,
    @SerialName("end_reason") val endReason: String? = null,
    val transcript: List<TranscriptLineDto> = emptyList(),
    val actions: List<ActionDto> = emptyList()
)

@Serializable private data class HealthResp(@SerialName("ha_connected") val haConnected: Boolean = false)
@Serializable private data class PairReq(val code: String, @SerialName("device_name") val deviceName: String)
@Serializable private data class PairResp(@SerialName("device_key") val deviceKey: String)
@Serializable private data class TokenReq(val token: String)
@Serializable private data class TestCallReq(
    @SerialName("persona_id") val personaId: String?,
    @SerialName("voice_profile") val voiceProfile: String?
)
@Serializable private data class TestCallResp(@SerialName("call_id") val callId: String)
/** What /ws/call needs for an outgoing call, as the incoming-call push carries it. */
@Serializable data class OutgoingCallDto(
    @SerialName("call_id") val callId: String,
    @SerialName("call_token") val callToken: String,
    val title: String = "",
    @SerialName("persona_id") val personaId: String = ""
) {
    override fun toString() = "OutgoingCallDto(callId=$callId, callToken=***, title=$title, personaId=$personaId)"
}
@Serializable private data class DeclineReq(val reason: String)
@Serializable private data class RespondReq(val action: String)

@Serializable
data class RequestDto(
    val id: String,
    val title: String = "",
    val context: String = "",
    val level: String = "",
    val status: String = "",
    val outcome: String? = null,
    @SerialName("created_at") val createdAt: Double = 0.0,
    @SerialName("call_id") val callId: String? = null
)

@Serializable private data class DraftReq(
    val text: String,
    @SerialName("previous_draft_id") val previousDraftId: String? = null
)
@Serializable private data class CreateRuleReq(@SerialName("draft_id") val draftId: String)
@Serializable private data class EnabledReq(val enabled: Boolean)
@Serializable private data class IgnoredReq(val ignored: Boolean)

@Serializable
data class SentinelEntityDto(
    @SerialName("entity_id") val entityId: String,
    val name: String = "",
    val area: String? = null,
    val domain: String = "",
    @SerialName("device_class") val deviceClass: String? = null,
    val ignored: Boolean = false
)

@Serializable
data class RuleDraftDto(
    @SerialName("draft_id") val draftId: String,
    val summary: String = "",
    val alias: String = "",
    val level: String = "",
    val yaml: String = "",
    val actions: List<RuleActionDto> = emptyList()
)

@Serializable
data class RuleActionDto(
    val service: String = "",
    @SerialName("entity_id") val entityId: String = "",
    @SerialName("auto_ok") val autoOk: Boolean = false
)

@Serializable
data class RuleDto(
    val id: String,
    @SerialName("entity_id") val entityId: String? = null,
    val alias: String = "",
    val description: String = "",
    val enabled: Boolean = true,
    @SerialName("last_triggered") val lastTriggered: String? = null,
    val yaml: String? = null
)

class BackendApi(
    baseUrl: String,
    private val deviceKey: String?,
    private val client: OkHttpClient
) {
    private val base = baseUrl.trimEnd('/')
    private val json = Json { ignoreUnknownKeys = true; coerceInputValues = true; encodeDefaults = true }
    private val jsonType = "application/json".toMediaType()
    // Drafting waits on the LLM (90 s per attempt, 1 retry); create polls HA up to 10 s.
    private val slowClient by lazy {
        client.newBuilder().readTimeout(200, TimeUnit.SECONDS).callTimeout(200, TimeUnit.SECONDS).build()
    }

    // Network failures surface as IOException; BackendException is for HTTP errors.
    private suspend fun execute(
        method: String,
        path: String,
        body: String? = null,
        http: OkHttpClient = client
    ): String = withContext(Dispatchers.IO) {
        val builder = Request.Builder().url((base + path).toHttpUrl())
        deviceKey?.let { builder.header("Authorization", "Bearer $it") }
        builder.method(method, body?.toRequestBody(jsonType))
        http.newCall(builder.build()).execute().use { resp ->
            val text = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw BackendException(resp.code, errorDetail(text, resp.message))
            text
        }
    }

    private fun errorDetail(body: String, fallback: String): String =
        runCatching {
            (json.parseToJsonElement(body) as JsonObject)["detail"]?.jsonPrimitive?.contentOrNull
        }.getOrNull() ?: fallback.ifBlank { "error" }

    /** GET /health needs no auth; true when the backend is connected to Home Assistant. */
    suspend fun health(): Boolean = json.decodeFromString<HealthResp>(execute("GET", "/health")).haConnected

    suspend fun pair(code: String, deviceName: String): String =
        json.decodeFromString<PairResp>(
            execute("POST", "/api/pair", json.encodeToString(PairReq(code, deviceName)))
        ).deviceKey

    suspend fun putFcmToken(token: String) {
        execute("PUT", "/api/device/fcm-token", json.encodeToString(TokenReq(token)))
    }

    suspend fun putPersonas(list: List<PersonaDto>) {
        execute("PUT", "/api/personas", json.encodeToString(ListSerializer(PersonaDto.serializer()), list))
    }

    suspend fun voiceProfiles(): VoiceProfilesDto =
        json.decodeFromString(execute("GET", "/api/voice-profiles"))

    suspend fun testCall(personaId: String?, voiceProfile: String?): String =
        json.decodeFromString<TestCallResp>(
            execute("POST", "/api/calls/test", json.encodeToString(TestCallReq(personaId, voiceProfile)))
        ).callId

    /** POST /api/calls/outgoing: Dario calls home, no push; the app connects at once. */
    suspend fun outgoingCall(personaId: String?, voiceProfile: String?): OutgoingCallDto =
        json.decodeFromString(
            execute("POST", "/api/calls/outgoing", json.encodeToString(TestCallReq(personaId, voiceProfile)))
        )

    suspend fun decline(callId: String, reason: String) {
        execute("POST", "/api/calls/$callId/decline", json.encodeToString(DeclineReq(reason)))
    }

    suspend fun calls(limit: Int, offset: Int): List<CallDto> =
        json.decodeFromString(ListSerializer(CallDto.serializer()), execute("GET", "/api/calls?limit=$limit&offset=$offset"))

    /** action: call | ignore | handle | suppress. */
    suspend fun respond(requestId: String, action: String) {
        execute("POST", "/api/requests/$requestId/respond", json.encodeToString(RespondReq(action)))
    }

    suspend fun requests(limit: Int, offset: Int): List<RequestDto> =
        json.decodeFromString(ListSerializer(RequestDto.serializer()), execute("GET", "/api/requests?limit=$limit&offset=$offset"))

    suspend fun call(id: String): CallDetailDto =
        json.decodeFromString(execute("GET", "/api/calls/$id"))

    suspend fun draftRule(text: String, previousDraftId: String?): RuleDraftDto =
        json.decodeFromString(execute("POST", "/api/rules/draft", json.encodeToString(DraftReq(text, previousDraftId)), slowClient))

    suspend fun createRule(draftId: String): RuleDto =
        json.decodeFromString(execute("POST", "/api/rules", json.encodeToString(CreateRuleReq(draftId)), slowClient))

    suspend fun rules(): List<RuleDto> =
        json.decodeFromString(ListSerializer(RuleDto.serializer()), execute("GET", "/api/rules"))

    suspend fun rule(id: String): RuleDto =
        json.decodeFromString(execute("GET", "/api/rules/$id"))

    suspend fun setRuleEnabled(id: String, enabled: Boolean) {
        execute("PUT", "/api/rules/$id/enabled", json.encodeToString(EnabledReq(enabled)))
    }

    suspend fun deleteRule(id: String) {
        execute("DELETE", "/api/rules/$id")
    }

    suspend fun sentinelEntities(): List<SentinelEntityDto> =
        json.decodeFromString(ListSerializer(SentinelEntityDto.serializer()), execute("GET", "/api/sentinel/entities"))

    suspend fun setSentinelIgnored(entityId: String, ignored: Boolean) {
        execute("PUT", "/api/sentinel/entities/$entityId/ignore", json.encodeToString(IgnoredReq(ignored)))
    }
}

/** One client (and connection pool) for the screens' REST calls. */
internal val sharedHttpClient by lazy { OkHttpClient() }

/** Rules endpoints: 422 detail is already Italian and shown as-is. */
fun rulesErrorMessage(e: Throwable): String = when {
    e is BackendException && e.code == 422 -> e.detail
    e is BackendException && e.code == 503 ->
        "Nessun modello AI configurato per creare regole (serve google_api_key o openai_api_key)"
    e is BackendException && e.code == 502 -> "Home Assistant non raggiungibile"
    e is BackendException && e.code == 404 -> "Bozza o regola non trovata, riprova"
    else -> backendErrorMessage(e)
}

fun backendErrorMessage(e: Throwable): String = when {
    e is java.io.IOException -> "Backend non raggiungibile"
    e is BackendException && e.code == 401 -> "Dispositivo non autorizzato, associa di nuovo"
    e is BackendException && e.code == 409 && e.detail == "busy" -> "Una chiamata è già in corso"
    e is BackendException && e.code == 409 && e.detail == "no_device" -> "Nessun dispositivo registrato per le notifiche"
    e is BackendException && e.code == 503 && e.detail == "ai_unavailable" -> "Assistente non disponibile"
    e is BackendException && e.code == 503 -> "Notifiche push non disponibili sul server"
    e is BackendException -> "Errore del backend (${e.code})"
    else -> "Errore imprevisto"
}
