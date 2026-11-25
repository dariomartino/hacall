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

        /** Sends [action], then updates the notification as [respondOutcome] says. */
        suspend fun respond(context: Context, requestId: String, action: String) {
            val notifier = CallNotificationManager.getInstance(context)
            val outcome = try {
                val prefs = HACallApp.userPreferences
                val url = prefs.userSettingsFlow.first().backendUrl
                BackendApi(url, prefs.deviceKey, shortClient).respond(requestId, action)
                respondOutcome(action, null)
            } catch (e: BackendException) {
                respondOutcome(action, e.code)
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                RespondOutcome.RETRY
            }
            when (outcome) {
                RespondOutcome.CANCEL -> notifier.cancelRequest(requestId)
                RespondOutcome.KEEP -> Unit
                RespondOutcome.ALREADY_CLOSED -> notifier.showRequestClosed(requestId)
                RespondOutcome.RETRY -> notifier.showRespondFailed(requestId)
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

enum class RespondOutcome { CANCEL, KEEP, ALREADY_CLOSED, RETRY }

/** [code]: HTTP error code, null on success. */
fun respondOutcome(action: String, code: Int?): RespondOutcome = when (code) {
    null -> if (action == "handle") RespondOutcome.KEEP else RespondOutcome.CANCEL // the result push already replaced the alert
    409 -> if (action == "call" || action == "handle") RespondOutcome.ALREADY_CLOSED else RespondOutcome.CANCEL
    404 -> RespondOutcome.CANCEL
    else -> RespondOutcome.RETRY
}
