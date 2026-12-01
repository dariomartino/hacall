package com.dario.hacall.service

import android.Manifest
import android.app.NotificationManager
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.telecom.TelecomManager
import android.util.Log
import androidx.core.app.ActivityCompat
import com.dario.hacall.HACallApp
import com.dario.hacall.data.persona.PersonaEntity
import com.dario.hacall.data.persona.computeSampleSize
import com.dario.hacall.network.BackendApi
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.OkHttpClient

data class IncomingCall(
    val callId: String,
    val callToken: String,
    val title: String,
    val personaId: String?,
    val level: String,
    val ts: Long,
    val links: List<Link> = emptyList()
) {
    override fun toString() = "IncomingCall(callId=$callId, callToken=***, title=$title, personaId=$personaId, level=$level, ts=$ts)"
}

const val MAX_CALL_AGE_MS = 45_000L
const val MAX_CLOCK_SKEW_MS = 60_000L
const val MIN_RING_MS = 15_000L

/** Ring for what is left of the 45 s window since [ts], but at least [MIN_RING_MS]. */
fun ringTimeoutMs(now: Long, ts: Long): Long =
    (MAX_CALL_AGE_MS - (now - ts)).coerceIn(MIN_RING_MS, MAX_CALL_AGE_MS)

/** Thread-safe LRU of recently seen call ids: FCM may deliver the same push twice. */
class RecentCallIds(private val capacity: Int = 50) {
    private val ids = object : LinkedHashMap<String, Unit>(16, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Unit>?) = size > capacity
    }

    /** Records [id]; true if it was not already among the recent ids. */
    @Synchronized
    fun add(id: String): Boolean = ids.put(id, Unit) == null
}

/** Null for other push types, missing fields, stale/future ts, or an already seen call id. */
fun parseIncomingCall(data: Map<String, String>, now: Long, seen: RecentCallIds): IncomingCall? {
    if (data["type"] != "incoming_call") return null
    val callId = data["call_id"]?.takeIf { it.isNotBlank() } ?: return null
    val callToken = data["call_token"]?.takeIf { it.isNotBlank() } ?: return null
    val ts = data["ts"]?.toLongOrNull() ?: return null
    if (now - ts > MAX_CALL_AGE_MS || ts - now > MAX_CLOCK_SKEW_MS) return null
    if (!seen.add(callId)) return null
    return IncomingCall(
        callId = callId,
        callToken = callToken,
        title = data["title"]?.takeIf { it.isNotBlank() } ?: "Home Assistant",
        personaId = data["persona_id"]?.takeIf { it.isNotBlank() },
        level = data["level"].orEmpty(),
        ts = ts,
        links = parseLinks(data["links"])
    )
}

/** Ringtone URI for this call; null means the system default ringtone. */
fun chooseRingtone(persona: PersonaEntity?, level: String): String? {
    if (level == "urgente") persona?.urgentRingtoneUri?.takeIf { it.isNotBlank() }?.let { return it }
    return persona?.ringtoneUri?.takeIf { it.isNotBlank() }
}

class HAFirebaseMessagingService : FirebaseMessagingService() {

    companion object {
        private const val TAG = "HAFcm"
        private const val AVATAR_PX = 256
        private val recentCallIds = RecentCallIds()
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

        val data = remoteMessage.data
        val notifier = CallNotificationManager.getInstance(applicationContext)
        when (data["type"]) {
            "alert" -> { parseAlert(data)?.let(notifier::showAlert); return }
            "alert_cancel" -> { data["request_id"]?.let(notifier::cancelRequest); return }
            "missed" -> {
                val id = data["request_id"]; val title = data["title"]
                if (!id.isNullOrBlank() && !title.isNullOrBlank()) notifier.showRequestMissed(id, title)
                return
            }
            "result" -> {
                val id = data["request_id"]; val title = data["title"]
                if (!id.isNullOrBlank() && !title.isNullOrBlank()) notifier.showRequestResult(id, title, data["text"].orEmpty())
                return
            }
        }

        val call = parseIncomingCall(remoteMessage.data, System.currentTimeMillis(), recentCallIds) ?: return

        val powerManager = getSystemService(Context.POWER_SERVICE) as? PowerManager
        val wakeLock = powerManager?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "hacall:fcm_wake_lock")
        wakeLock?.acquire(10_000L)

        try {
            val caller = resolveCaller(call)
            HACallConnectionManager.pendingCaller = caller
            if (!canPostRingingUi(call, caller, remoteMessage.data["links"])) return
            CallNotificationManager.getInstance(applicationContext).showIncomingCallNotification(call, caller)
        } finally {
            if (wakeLock?.isHeld == true) wakeLock.release()
        }
    }

    /** Hands the call to Telecom; false means it did and Telecom owns the ringing UI. True also in the car. */
    private fun canPostRingingUi(call: IncomingCall, caller: CallerInfo, linksJson: String?): Boolean {
        if (Build.VERSION.SDK_INT >= 34) {
            val nm = getSystemService(NotificationManager::class.java)
            if (nm?.canUseFullScreenIntent() == false) Log.w(TAG, "USE_FULL_SCREEN_INTENT not granted: ringing UI may not show on lock screen")
        }
        if (ActivityCompat.checkSelfPermission(this, Manifest.permission.MANAGE_OWN_CALLS) != PackageManager.PERMISSION_GRANTED) {
            return true
        }
        // In the car: Core-Telecom so Android Auto rings it; our notification still rings the phone.
        if (CarTelecom.inCar(waitMs = 1_000)) {
            CarTelecom.ringIncoming(applicationContext, call, caller.name)
            return true
        }
        return try {
            val telecomManager = getSystemService(Context.TELECOM_SERVICE) as TelecomManager
            val handle = HACallConnectionService.getPhoneAccountHandle(applicationContext)
            val extras = Bundle().apply {
                putString(HACallConnectionService.EXTRA_CALL_ID, call.callId)
                putString(HACallConnectionService.EXTRA_CALL_TOKEN, call.callToken)
                putString(HACallConnectionService.EXTRA_TITLE, call.title)
                putString(HACallConnectionService.EXTRA_PERSONA_ID, call.personaId)
                putString(HACallConnectionService.EXTRA_LEVEL, call.level)
                putString(HACallConnectionService.EXTRA_CALLER_NAME, caller.name)
                putLong(HACallConnectionService.EXTRA_TS, call.ts)
                putString(HACallConnectionService.EXTRA_LINKS, linksJson)
                putParcelable(TelecomManager.EXTRA_PHONE_ACCOUNT_HANDLE, handle)
            }
            telecomManager.addNewIncomingCall(handle, extras)
            false
        } catch (e: Exception) {
            Log.w(TAG, "addNewIncomingCall failed, using full-screen notification", e)
            true
        }
    }

    /** Persona name/photo/ringtone; on timeout or error falls back to the title and the system ringtone. */
    private fun resolveCaller(call: IncomingCall): CallerInfo {
        val found: Pair<PersonaEntity, Bitmap?>? = try {
            runBlocking(Dispatchers.IO) {
                withTimeoutOrNull(2_000) {
                    val p = HACallApp.personaRepository.forCall(call.personaId)
                    p to p.imagePath?.let { decodeAvatar(it) }
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "persona lookup failed", e)
            null
        }
        if (found == null) Log.w(TAG, "persona lookup timed out or failed for ${call.callId}")
        val persona = found?.first
        return CallerInfo(
            callId = call.callId,
            name = persona?.name ?: call.title,
            avatar = found?.second,
            ringtoneUri = chooseRingtone(persona, call.level),
            vibrate = persona?.vibrate ?: true
        )
    }

    private fun decodeAvatar(path: String): Bitmap? = try {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(path, bounds)
        val opts = BitmapFactory.Options().apply {
            inSampleSize = computeSampleSize(bounds.outWidth, bounds.outHeight, AVATAR_PX)
        }
        BitmapFactory.decodeFile(path, opts)
    } catch (e: Exception) {
        Log.w(TAG, "avatar decode failed", e)
        null
    }
}
