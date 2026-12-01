package com.dario.hacall.network

import com.google.common.truth.Truth.assertThat
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertThrows
import org.junit.Before
import org.junit.Test

class BackendApiTest {
    private val server = MockWebServer()

    @Before fun start() = server.start()
    @After fun stop() = server.shutdown()

    private fun api(key: String? = "k1") =
        BackendApi(server.url("/").toString().trimEnd('/'), key, OkHttpClient())

    @Test
    fun pairSendsCodeAndReturnsKey() = runTest {
        server.enqueue(MockResponse().setBody("""{"device_key":"abc"}"""))
        val key = api(null).pair("123456", "Xiaomi")
        assertThat(key).isEqualTo("abc")
        val req = server.takeRequest()
        assertThat(req.method).isEqualTo("POST")
        assertThat(req.path).isEqualTo("/api/pair")
        assertThat(req.getHeader("Authorization")).isNull()
        assertThat(req.body.readUtf8()).isEqualTo("""{"code":"123456","device_name":"Xiaomi"}""")
    }

    @Test
    fun authHeaderSent() = runTest {
        server.enqueue(MockResponse().setResponseCode(204))
        api().putFcmToken("tok")
        val req = server.takeRequest()
        assertThat(req.method).isEqualTo("PUT")
        assertThat(req.path).isEqualTo("/api/device/fcm-token")
        assertThat(req.getHeader("Authorization")).isEqualTo("Bearer k1")
        assertThat(req.body.readUtf8()).isEqualTo("""{"token":"tok"}""")
    }

    @Test
    fun errorMapsToBackendException() = runTest {
        server.enqueue(MockResponse().setResponseCode(401).setBody("""{"detail":"invalid_code"}"""))
        val e = runCatching { api(null).pair("0", "x") }.exceptionOrNull() as BackendException
        assertThat(e.code).isEqualTo(401)
        assertThat(e.detail).isEqualTo("invalid_code")
    }

    @Test
    fun nonJsonErrorBodyHandled() = runTest {
        server.enqueue(MockResponse().setResponseCode(502).setBody("<html>bad gateway</html>"))
        val e = runCatching { api().voiceProfiles() }.exceptionOrNull() as BackendException
        assertThat(e.code).isEqualTo(502)
        assertThat(e.detail).isNotEmpty()
    }

    @Test
    fun voiceProfilesParsed() = runTest {
        server.enqueue(MockResponse().setBody(
            """{"profiles":[{"name":"a","type":"openai","model":"m","voice":"v"}],"default":"a"}"""))
        val p = api().voiceProfiles()
        assertThat(p.default).isEqualTo("a")
        assertThat(p.profiles.single().voice).isEqualTo("v")
    }

    @Test
    fun nullModelAndVoiceParsedAsEmpty() = runTest {
        server.enqueue(MockResponse().setBody(
            """{"profiles":[{"name":"g","type":"gemini_live","model":null,"voice":null}],"default":"g"}"""))
        val p = api().voiceProfiles().profiles.single()
        assertThat(p.model).isEmpty()
        assertThat(p.voice).isEmpty()
    }

    @Test
    fun missingAvailabilityFieldDefaultsTrue() = runTest {
        server.enqueue(MockResponse().setBody(
            """{"profiles":[{"name":"a","type":"openai","model":"m","voice":"v"},""" +
                """{"name":"b","type":"x","model":"m","voice":"v","available":false,"error":"Chiave mancante"}],"default":"a"}"""))
        val p = api().voiceProfiles().profiles
        assertThat(p[0].available).isTrue()
        assertThat(p[0].error).isNull()
        assertThat(p[1].available).isFalse()
        assertThat(p[1].error).isEqualTo("Chiave mancante")
    }

    @Test
    fun testCallSendsBodyAndReturnsId() = runTest {
        server.enqueue(MockResponse().setBody("""{"call_id":"c1"}"""))
        assertThat(api().testCall(null, "a")).isEqualTo("c1")
        val req = server.takeRequest()
        assertThat(req.path).isEqualTo("/api/calls/test")
        assertThat(req.body.readUtf8()).contains(""""voice_profile":"a"""")
    }

    @Test
    fun outgoingCallReturnsSocketFields() = runTest {
        server.enqueue(MockResponse().setBody(
            """{"call_id":"c1","call_token":"tok","title":"Chiamata di Dario","persona_id":"","level":"normale","ts":"1"}"""))
        val r = api().outgoingCall(null, "a")
        assertThat(listOf(r.callId, r.callToken, r.title, r.personaId)).containsExactly("c1", "tok", "Chiamata di Dario", "").inOrder()
        val req = server.takeRequest()
        assertThat(req.path).isEqualTo("/api/calls/outgoing")
        assertThat(req.body.readUtf8()).contains(""""voice_profile":"a"""")
    }

    @Test
    fun aiUnavailableHasItsOwnMessage() {
        assertThat(backendErrorMessage(BackendException(503, "ai_unavailable"))).isEqualTo("Assistente non disponibile")
    }

    @Test
    fun putPersonasUsesSnakeCase() = runTest {
        server.enqueue(MockResponse().setResponseCode(204))
        api().putPersonas(listOf(PersonaDto("p", "Nome", "Ai", "informale", null, true)))
        val body = server.takeRequest().body.readUtf8()
        assertThat(body).contains(""""ai_name":"Ai"""")
        assertThat(body).contains(""""is_default":true""")
    }

    @Test
    fun callsAndDetailParsed() = runTest {
        val call = """"call_id":"c1","title":"t","context":"x","persona_id":null,"voice_profile":"a","status":"completed","created_at":1.5,"answered_at":2.0,"ended_at":3.0,"end_reason":"user""""
        server.enqueue(MockResponse().setBody("[{$call}]"))
        server.enqueue(MockResponse().setBody(
            """{$call,"transcript":[{"role":"user","text":"hi","ts":2.5}],"actions":[{"service":"light.turn_on","entity_id":"light.a","status":"ok","message":"","ts":2.6}]}"""))
        val a = api()
        assertThat(a.calls(10, 5).single().callId).isEqualTo("c1")
        assertThat(server.takeRequest().path).isEqualTo("/api/calls?limit=10&offset=5")
        val d = a.call("c1")
        assertThat(d.transcript.single().text).isEqualTo("hi")
        assertThat(d.actions.single().entityId).isEqualTo("light.a")
    }

    @Test
    fun declineSendsReason() = runTest {
        server.enqueue(MockResponse().setResponseCode(204))
        api().decline("c1", "rejected")
        val req = server.takeRequest()
        assertThat(req.path).isEqualTo("/api/calls/c1/decline")
        assertThat(req.body.readUtf8()).isEqualTo("""{"reason":"rejected"}""")
    }

    @Test
    fun healthReadsHaConnectedWithoutAuth() = runTest {
        server.enqueue(MockResponse().setBody("""{"ok":true,"ha_connected":true}"""))
        assertThat(api(null).health()).isTrue()
        val req = server.takeRequest()
        assertThat(req.path).isEqualTo("/health")
        assertThat(req.getHeader("Authorization")).isNull()
    }

    @Test
    fun sentinelEntitiesParsedAndIgnoreSendsBody() = runTest {
        server.enqueue(MockResponse().setBody(
            """[{"entity_id":"binary_sensor.a","name":"A","area":null,"domain":"binary_sensor","device_class":null,"ignored":true}]"""))
        server.enqueue(MockResponse().setResponseCode(204))
        val list = api().sentinelEntities()
        assertThat(list).containsExactly(SentinelEntityDto("binary_sensor.a", "A", null, "binary_sensor", null, true))
        api().setSentinelIgnored("binary_sensor.a", false)
        assertThat(server.takeRequest().path).isEqualTo("/api/sentinel/entities")
        val put = server.takeRequest()
        assertThat(put.method).isEqualTo("PUT")
        assertThat(put.path).isEqualTo("/api/sentinel/entities/binary_sensor.a/ignore")
        assertThat(put.body.readUtf8()).isEqualTo("""{"ignored":false}""")
    }

    @Test
    fun draftRuleOutlivesShortDefaultReadTimeoutAndParsesActions() = runTest {
        server.enqueue(MockResponse().setBodyDelay(1500, java.util.concurrent.TimeUnit.MILLISECONDS).setBody(
            """{"draft_id":"d1","summary":"s","alias":"a","level":"urgente","yaml":"y",
               "actions":[{"service":"light.turn_on","entity_id":"light.x","auto_ok":true}]}"""))
        val short = OkHttpClient.Builder().readTimeout(500, java.util.concurrent.TimeUnit.MILLISECONDS).build()
        val d = BackendApi(server.url("/").toString().trimEnd('/'), "k", short).draftRule("t", null)
        assertThat(d.actions).containsExactly(RuleActionDto("light.turn_on", "light.x", true))
    }
}
