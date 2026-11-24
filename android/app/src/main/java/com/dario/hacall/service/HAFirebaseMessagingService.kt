package com.dario.hacall.service

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.PowerManager
import android.telecom.TelecomManager
import androidx.core.app.ActivityCompat
import com.dario.hacall.HACallApp
import com.dario.hacall.network.BackendApi
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient

data class IncomingCallPayload(
    val callId: String,
    val ruleId: String?,
    val title: String,
    val prompt: String,
    val priority: String,
    val timestamp: Long
)

class HAFirebaseMessagingService : FirebaseMessagingService() {

    companion object {
        const val MAX_STALE_CALL_AGE_MS = 45_000L

        fun parseIncomingCallData(
            data: Map<String, String>,
            currentTime: Long = System.currentTimeMillis()
        ): IncomingCallPayload? {
            if (data.isEmpty() || data["type"] != "incoming_call") {
                return null
            }
            val callId = data["call_id"] ?: return null
            val ruleId = data["rule_id"]
            val title = data["title"] ?: "Home Assistant"
            val prompt = data["prompt"] ?: ""
            val priority = data["priority"] ?: "high"
            val timestampStr = data["timestamp"] ?: currentTime.toString()
            val timestamp = timestampStr.toLongOrNull() ?: currentTime

            // Discard stale incoming calls older than 45 seconds
            if (currentTime - timestamp > MAX_STALE_CALL_AGE_MS) {
                return null
            }

            return IncomingCallPayload(
                callId = callId,
                ruleId = ruleId,
                title = title,
                prompt = prompt,
                priority = priority,
                timestamp = timestamp
            )
        }
    }

    override fun onNewToken(token: String) {
        super.onNewToken(token)
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val prefs = HACallApp.userPreferences
                prefs.updateFcmToken(token)
                val key = prefs.deviceKey ?: return@launch // not paired yet: pairing sends the token
                val url = prefs.userSettingsFlow.first().backendUrl
                BackendApi(url, key, OkHttpClient()).putFcmToken(token)
            } catch (e: Exception) {
                e.printStackTrace()
            }
        }
    }

    override fun onMessageReceived(remoteMessage: RemoteMessage) {
        super.onMessageReceived(remoteMessage)

        val payload = parseIncomingCallData(remoteMessage.data) ?: return

        val powerManager = getSystemService(Context.POWER_SERVICE) as? PowerManager
        val wakeLock = powerManager?.newWakeLock(
            PowerManager.PARTIAL_WAKE_LOCK,
            "hacall:fcm_wake_lock"
        )
        wakeLock?.acquire(10_000L) // 10 seconds timeout

        try {
            val telecomManager = getSystemService(Context.TELECOM_SERVICE) as? TelecomManager
            val handle = HACallConnectionService.getPhoneAccountHandle(applicationContext)

            val extras = Bundle().apply {
                putString(HACallConnectionService.EXTRA_CALL_ID, payload.callId)
                putString(HACallConnectionService.EXTRA_RULE_ID, payload.ruleId)
                putString(HACallConnectionService.EXTRA_TITLE, payload.title)
                putString(HACallConnectionService.EXTRA_PROMPT, payload.prompt)
                putString(HACallConnectionService.EXTRA_PRIORITY, payload.priority)
                putLong(HACallConnectionService.EXTRA_TIMESTAMP, payload.timestamp)
                putParcelable(TelecomManager.EXTRA_PHONE_ACCOUNT_HANDLE, handle)
            }

            if (ActivityCompat.checkSelfPermission(this, Manifest.permission.MANAGE_OWN_CALLS) == PackageManager.PERMISSION_GRANTED) {
                telecomManager?.addNewIncomingCall(handle, extras)
            } else {
                // Fallback directly to full screen notification
                CallNotificationManager.getInstance(applicationContext).showIncomingCallNotification(
                    payload.callId, payload.title, payload.prompt, payload.priority
                )
            }
        } finally {
            if (wakeLock?.isHeld == true) {
                wakeLock.release()
            }
        }
    }
}
