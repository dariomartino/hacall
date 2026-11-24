package com.dario.hacall.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

class CallActionReceiver : BroadcastReceiver() {
    companion object {
        const val ACTION_ANSWER_CALL = "com.dario.hacall.ACTION_ANSWER_CALL"
        const val ACTION_REJECT_CALL = "com.dario.hacall.ACTION_REJECT_CALL"
        const val ACTION_HANGUP_CALL = "com.dario.hacall.ACTION_HANGUP_CALL"
    }

    override fun onReceive(context: Context, intent: Intent?) {
        val callId = intent?.getStringExtra(HACallConnectionService.EXTRA_CALL_ID) ?: return
        when (intent.action) {
            ACTION_ANSWER_CALL -> {
                val conn = HACallConnectionManager.getActiveConnection()
                if (conn != null && conn.callId == callId) {
                    conn.onAnswer()
                }
            }
            ACTION_REJECT_CALL -> {
                val conn = HACallConnectionManager.getActiveConnection()
                if (conn != null && conn.callId == callId) {
                    conn.onReject()
                } else {
                    // Fallback notification without a Telecom connection.
                    CallNotificationManager.getInstance(context).cancelRingingNotification(callId)
                    val pending = goAsync()
                    HACallConnectionManager.decline(callId, "rejected").invokeOnCompletion { pending.finish() }
                }
            }
            ACTION_HANGUP_CALL -> {
                val conn = HACallConnectionManager.getActiveConnection()
                if (conn != null && conn.callId == callId) {
                    conn.onDisconnect()
                } else {
                    CallNotificationManager.getInstance(context).cancelActiveCallForeground()
                }
            }
        }
    }
}
