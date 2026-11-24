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
                // Decline runs on the manager's IO scope; not held via goAsync to avoid a receiver ANR.
                HACallConnectionManager.reject(context, callId)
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
