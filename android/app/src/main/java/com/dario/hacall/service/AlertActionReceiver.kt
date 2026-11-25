package com.dario.hacall.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.dario.hacall.HACallApp
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.BackendException
import com.dario.hacall.network.sharedHttpClient
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import java.util.concurrent.TimeUnit

/** POSTs the chosen action for a request; also used by SuppressConfirmActivity via [respond]. */
class AlertActionReceiver : BroadcastReceiver() {
    companion object {
        const val ACTION_RESPOND = "com.dario.hacall.ACTION_RESPOND_REQUEST"
        const val EXTRA_REQUEST_ID = "request_id"
        const val EXTRA_ACTION = "action"

        // goAsync gives ~10 s: fail fast so the retry notice is posted in time.
        private val shortClient by lazy { sharedHttpClient.newBuilder().callTimeout(8, TimeUnit.SECONDS).build() }

        /** Sends [action]; on success (or a request that is gone/closed) removes the notification, else shows the retry hint. */
        suspend fun respond(context: Context, requestId: String, action: String) {
            val notifier = CallNotificationManager.getInstance(context)
            try {
                val prefs = HACallApp.userPreferences
                val url = prefs.userSettingsFlow.first().backendUrl
                BackendApi(url, prefs.deviceKey, shortClient).respond(requestId, action)
                notifier.cancelRequest(requestId)
            } catch (e: BackendException) {
                if (e.code == 404 || e.code == 409) notifier.cancelRequest(requestId) else notifier.showRespondFailed(requestId)
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                notifier.showRespondFailed(requestId)
            }
        }
    }

    override fun onReceive(context: Context, intent: Intent?) {
        if (intent?.action != ACTION_RESPOND) return
        val requestId = intent.getStringExtra(EXTRA_REQUEST_ID) ?: return
        val action = intent.getStringExtra(EXTRA_ACTION) ?: return
        val pending = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                respond(context.applicationContext, requestId, action)
            } finally {
                pending.finish()
            }
        }
    }
}
