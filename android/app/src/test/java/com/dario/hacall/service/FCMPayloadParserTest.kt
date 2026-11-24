package com.dario.hacall.service

import com.google.common.truth.Truth.assertThat
import org.junit.Test

class FCMPayloadParserTest {

    @Test
    fun testValidIncomingCallPayloadParsedCorrectly() {
        val now = 1700000000000L
        val data = mapOf(
            "type" to "incoming_call",
            "call_id" to "fcm-uuid-999",
            "rule_id" to "rule_kumquat_flood",
            "title" to "Allagamento Kumquat",
            "prompt" to "Rilevato allagamento sul balcone kumquat. Chiudo elettrovalvola?",
            "priority" to "critical",
            "timestamp" to now.toString()
        )

        val payload = HAFirebaseMessagingService.parseIncomingCallData(data, currentTime = now + 5000L)

        assertThat(payload).isNotNull()
        assertThat(payload?.callId).isEqualTo("fcm-uuid-999")
        assertThat(payload?.ruleId).isEqualTo("rule_kumquat_flood")
        assertThat(payload?.title).isEqualTo("Allagamento Kumquat")
        assertThat(payload?.prompt).contains("Chiudo elettrovalvola?")
        assertThat(payload?.priority).isEqualTo("critical")
        assertThat(payload?.timestamp).isEqualTo(now)
    }

    @Test
    fun testDefaultsForOptionalFields() {
        val now = System.currentTimeMillis()
        val data = mapOf(
            "type" to "incoming_call",
            "call_id" to "fcm-min-1"
        )

        val payload = HAFirebaseMessagingService.parseIncomingCallData(data, currentTime = now)

        assertThat(payload).isNotNull()
        assertThat(payload?.callId).isEqualTo("fcm-min-1")
        assertThat(payload?.title).isEqualTo("Home Assistant")
        assertThat(payload?.priority).isEqualTo("high")
        assertThat(payload?.prompt).isEmpty()
        assertThat(payload?.ruleId).isNull()
    }

    @Test
    fun testStaleCallOlderThan45SecondsDiscarded() {
        val now = 1700000050000L
        val callTime = now - 50_000L // 50 seconds ago (> 45s threshold)

        val data = mapOf(
            "type" to "incoming_call",
            "call_id" to "stale-call-1",
            "timestamp" to callTime.toString()
        )

        val payload = HAFirebaseMessagingService.parseIncomingCallData(data, currentTime = now)
        assertThat(payload).isNull()
    }

    @Test
    fun testFreshCallWithinThresholdAccepted() {
        val now = 1700000050000L
        val callTime = now - 30_000L // 30 seconds ago (< 45s threshold)

        val data = mapOf(
            "type" to "incoming_call",
            "call_id" to "fresh-call-1",
            "timestamp" to callTime.toString()
        )

        val payload = HAFirebaseMessagingService.parseIncomingCallData(data, currentTime = now)
        assertThat(payload).isNotNull()
        assertThat(payload?.callId).isEqualTo("fresh-call-1")
    }

    @Test
    fun testNonIncomingCallTypeReturnsNull() {
        val data = mapOf(
            "type" to "ha_entity_state_change",
            "call_id" to "some-id"
        )
        assertThat(HAFirebaseMessagingService.parseIncomingCallData(data)).isNull()
    }

    @Test
    fun testEmptyDataReturnsNull() {
        assertThat(HAFirebaseMessagingService.parseIncomingCallData(emptyMap())).isNull()
    }

    @Test
    fun testMissingCallIdReturnsNull() {
        val data = mapOf(
            "type" to "incoming_call",
            "title" to "Chiamata senza ID"
        )
        assertThat(HAFirebaseMessagingService.parseIncomingCallData(data)).isNull()
    }
}
