package com.dario.hacall.service

import com.google.firebase.messaging.FirebaseMessaging
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume

/** Current FCM token, or null when Firebase is not initialised (no google-services.json) or the fetch fails. */
suspend fun fetchFcmToken(): String? = try {
    suspendCancellableCoroutine { cont ->
        FirebaseMessaging.getInstance().token.addOnCompleteListener {
            cont.resume(if (it.isSuccessful) it.result else null)
        }
    }
} catch (e: IllegalStateException) {
    null
}
