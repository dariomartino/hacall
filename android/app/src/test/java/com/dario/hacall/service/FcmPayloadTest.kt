package com.dario.hacall.service

import com.dario.hacall.data.persona.PersonaEntity
import com.google.common.truth.Truth.assertThat
import org.junit.Test
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class FcmPayloadTest {

    private val now = 1_700_000_000_000L

    private fun payload(vararg overrides: Pair<String, String?>): Map<String, String> {
        val base = mutableMapOf<String, String?>(
            "type" to "incoming_call",
            "call_id" to "c-1",
            "call_token" to "tok-abc",
            "title" to "Allagamento balcone",
            "persona_id" to "nonna",
            "level" to "urgente",
            "ts" to now.toString()
        )
        overrides.forEach { (k, v) -> base[k] = v }
        @Suppress("UNCHECKED_CAST")
        return base.filterValues { it != null } as Map<String, String>
    }

    @Test
    fun validPayloadParsed() {
        val call = parseIncomingCall(payload(), now + 5_000, RecentCallIds())
        assertThat(call).isEqualTo(
            IncomingCall("c-1", "tok-abc", "Allagamento balcone", "nonna", "urgente", now)
        )
    }

    @Test
    fun linksParsed() {
        val call = parseIncomingCall(payload("links" to """[{"title":"Parla","uri":"app://p"}]"""), now, RecentCallIds())
        assertThat(call?.links).containsExactly(Link("Parla", "app://p"))
    }

    @Test
    fun blankPersonaIdIsNull() {
        val call = parseIncomingCall(payload("persona_id" to ""), now, RecentCallIds())
        assertThat(call?.personaId).isNull()
    }

    @Test
    fun staleCallIgnored() {
        assertThat(parseIncomingCall(payload(), now + 45_001, RecentCallIds())).isNull()
        assertThat(parseIncomingCall(payload(), now + 45_000, RecentCallIds())).isNotNull()
    }

    @Test
    fun futureCallIgnored() {
        assertThat(parseIncomingCall(payload(), now - 60_001, RecentCallIds())).isNull()
        assertThat(parseIncomingCall(payload(), now - 60_000, RecentCallIds())).isNotNull()
    }

    @Test
    fun duplicateCallIdIgnored() {
        val seen = RecentCallIds()
        assertThat(parseIncomingCall(payload(), now, seen)).isNotNull()
        assertThat(parseIncomingCall(payload(), now, seen)).isNull()
    }

    @Test
    fun missingTokenIgnored() {
        assertThat(parseIncomingCall(payload("call_token" to null), now, RecentCallIds())).isNull()
        assertThat(parseIncomingCall(payload("call_token" to ""), now, RecentCallIds())).isNull()
    }

    @Test
    fun missingOrBadFieldsIgnored() {
        assertThat(parseIncomingCall(payload("call_id" to null), now, RecentCallIds())).isNull()
        assertThat(parseIncomingCall(payload("ts" to null), now, RecentCallIds())).isNull()
        assertThat(parseIncomingCall(payload("ts" to "ieri"), now, RecentCallIds())).isNull()
        assertThat(parseIncomingCall(payload("type" to "other"), now, RecentCallIds())).isNull()
        assertThat(parseIncomingCall(emptyMap(), now, RecentCallIds())).isNull()
    }

    @Test
    fun rejectedPayloadDoesNotMarkIdSeen() {
        val seen = RecentCallIds()
        assertThat(parseIncomingCall(payload(), now + 50_000, seen)).isNull()
        assertThat(parseIncomingCall(payload(), now, seen)).isNotNull()
    }

    @Test
    fun recentCallIdsEvictsLeastRecentBeyond50() {
        val seen = RecentCallIds()
        (0 until 50).forEach { assertThat(seen.add("id-$it")).isTrue() }
        assertThat(seen.add("id-0")).isFalse() // refreshes id-0, id-1 is now eldest
        assertThat(seen.add("id-50")).isTrue() // evicts id-1
        assertThat(seen.add("id-0")).isFalse()
        assertThat(seen.add("id-1")).isTrue()
    }

    @Test
    fun recentCallIdsThreadSafe() {
        val seen = RecentCallIds()
        val wins = AtomicInteger()
        val pool = Executors.newFixedThreadPool(8)
        repeat(1_000) { pool.execute { if (seen.add("same")) wins.incrementAndGet() } }
        pool.shutdown()
        assertThat(pool.awaitTermination(10, TimeUnit.SECONDS)).isTrue()
        assertThat(wins.get()).isEqualTo(1)
    }

    private val persona = PersonaEntity(
        id = "nonna", name = "Nonna", aiName = "Nonna",
        ringtoneUri = "content://ring/normal", urgentRingtoneUri = "content://ring/urgent"
    )

    @Test
    fun ringtoneUrgentUsesUrgentWhenSet() {
        assertThat(chooseRingtone(persona, "urgente")).isEqualTo("content://ring/urgent")
    }

    @Test
    fun ringtoneUrgentFallsBackToNormal() {
        assertThat(chooseRingtone(persona.copy(urgentRingtoneUri = null), "urgente"))
            .isEqualTo("content://ring/normal")
    }

    @Test
    fun ringtoneNormalLevelIgnoresUrgent() {
        assertThat(chooseRingtone(persona, "normale")).isEqualTo("content://ring/normal")
    }

    @Test
    fun ringtoneNullMeansSystemDefault() {
        assertThat(chooseRingtone(persona.copy(ringtoneUri = null), "normale")).isNull()
        assertThat(chooseRingtone(null, "urgente")).isNull()
    }

    @Test
    fun ringTimeoutCappedToBackendWindow() {
        assertThat(ringTimeoutMs(now = now, ts = now)).isEqualTo(45_000L)
        assertThat(ringTimeoutMs(now = now + 10_000, ts = now)).isEqualTo(35_000L)
        assertThat(ringTimeoutMs(now = now + 40_000, ts = now)).isEqualTo(15_000L)
        assertThat(ringTimeoutMs(now = now - 30_000, ts = now)).isEqualTo(45_000L)
    }

    @Test
    fun toStringRedactsCallToken() {
        val call = IncomingCall("c-1", "tok-secret", "t", null, "", now)
        assertThat(call.toString()).doesNotContain("tok-secret")
        assertThat(AnsweredCall("c-1", "tok-secret", null, "t").toString()).doesNotContain("tok-secret")
    }
}
