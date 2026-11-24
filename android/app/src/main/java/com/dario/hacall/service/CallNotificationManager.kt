package com.dario.hacall.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import androidx.core.app.NotificationCompat
import com.dario.hacall.R
import com.dario.hacall.ui.call.ActiveCallActivity

class CallNotificationManager private constructor(private val context: Context) {

    private val notificationManager = context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager

    companion object {
        const val CHANNEL_ID_INCOMING = "ha_incoming_calls"
        const val CHANNEL_ID_ACTIVE = "ha_active_calls"
        const val CHANNEL_ID_MISSED = "ha_missed_calls"

        const val NOTIFICATION_ID_ACTIVE = 1001
        const val NOTIFICATION_ID_INCOMING_BASE = 2000

        @Volatile private var instance: CallNotificationManager? = null

        fun getInstance(context: Context): CallNotificationManager =
            instance ?: synchronized(this) {
                instance ?: CallNotificationManager(context.applicationContext).also { instance = it }
            }
    }

    fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && notificationManager != null) {
            val ringtoneUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
            val audioAttributes = AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build()

            val incomingChannel = NotificationChannel(
                CHANNEL_ID_INCOMING,
                context.getString(R.string.channel_incoming_call),
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = context.getString(R.string.channel_incoming_call_desc)
                setSound(ringtoneUri, audioAttributes)
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 1000, 1000, 1000, 1000)
                lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            }

            val activeChannel = NotificationChannel(
                CHANNEL_ID_ACTIVE,
                context.getString(R.string.channel_active_call),
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = context.getString(R.string.channel_active_call_desc)
                setShowBadge(false)
            }

            val missedChannel = NotificationChannel(
                CHANNEL_ID_MISSED,
                context.getString(R.string.channel_missed_call),
                NotificationManager.IMPORTANCE_DEFAULT
            ).apply {
                description = context.getString(R.string.channel_missed_call_desc)
            }

            notificationManager.createNotificationChannels(listOf(incomingChannel, activeChannel, missedChannel))
        }
    }

    fun showIncomingCallNotification(callId: String, title: String, prompt: String, priority: String) {
        val fullScreenIntent = Intent(context, ActiveCallActivity::class.java).apply {
            action = ActiveCallActivity.ACTION_INCOMING_CALL
            putExtra(HACallConnectionService.EXTRA_CALL_ID, callId)
            putExtra(HACallConnectionService.EXTRA_TITLE, title)
            putExtra(HACallConnectionService.EXTRA_PROMPT, prompt)
            putExtra(HACallConnectionService.EXTRA_PRIORITY, priority)
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }

        val fullScreenPendingIntent = PendingIntent.getActivity(
            context,
            callId.hashCode(),
            fullScreenIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        // Answer intent
        val answerIntent = Intent(context, ActiveCallActivity::class.java).apply {
            action = ActiveCallActivity.ACTION_ANSWER_CALL
            putExtra(HACallConnectionService.EXTRA_CALL_ID, callId)
            flags = Intent.FLAG_ACTIVITY_NEW_TASK
        }
        val answerPendingIntent = PendingIntent.getActivity(
            context,
            (callId + "_ans").hashCode(),
            answerIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        // Reject intent
        val rejectIntent = Intent(context, CallActionReceiver::class.java).apply {
            action = CallActionReceiver.ACTION_REJECT_CALL
            putExtra(HACallConnectionService.EXTRA_CALL_ID, callId)
        }
        val rejectPendingIntent = PendingIntent.getBroadcast(
            context,
            (callId + "_rej").hashCode(),
            rejectIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val notification = NotificationCompat.Builder(context, CHANNEL_ID_INCOMING)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle(title)
            .setContentText(prompt.ifEmpty { "Chiamata vocale Home Assistant" })
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setAutoCancel(false)
            .setFullScreenIntent(fullScreenPendingIntent, true)
            .addAction(R.drawable.ic_call_end, context.getString(R.string.action_reject), rejectPendingIntent)
            .addAction(R.drawable.ic_call, context.getString(R.string.action_answer), answerPendingIntent)
            .build()

        val notificationId = NOTIFICATION_ID_INCOMING_BASE + (kotlin.math.abs(callId.hashCode()) % 1000)
        notificationManager?.notify(notificationId, notification)
    }

    fun cancelRingingNotification(callId: String) {
        val notificationId = NOTIFICATION_ID_INCOMING_BASE + (kotlin.math.abs(callId.hashCode()) % 1000)
        notificationManager?.cancel(notificationId)
    }

    fun startActiveCallForeground(callId: String, title: String) {
        val intent = Intent(context, ActiveCallActivity::class.java).apply {
            action = ActiveCallActivity.ACTION_SHOW_CALL
            putExtra(HACallConnectionService.EXTRA_CALL_ID, callId)
        }
        val pendingIntent = PendingIntent.getActivity(
            context, 0, intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val hangupIntent = Intent(context, CallActionReceiver::class.java).apply {
            action = CallActionReceiver.ACTION_HANGUP_CALL
            putExtra(HACallConnectionService.EXTRA_CALL_ID, callId)
        }
        val hangupPendingIntent = PendingIntent.getBroadcast(
            context, 1, hangupIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val notification = NotificationCompat.Builder(context, CHANNEL_ID_ACTIVE)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle(context.getString(R.string.active_call_ongoing))
            .setContentText(title)
            .setOngoing(true)
            .setContentIntent(pendingIntent)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .addAction(R.drawable.ic_call_end, context.getString(R.string.action_hangup), hangupPendingIntent)
            .build()

        notificationManager?.notify(NOTIFICATION_ID_ACTIVE, notification)
    }

    fun cancelActiveCallForeground() {
        notificationManager?.cancel(NOTIFICATION_ID_ACTIVE)
    }

    fun silenceRinging() {
        // Silences ringing audio if needed
    }

    fun showMissedCallNotification(callId: String, title: String, reason: String) {
        val notification = NotificationCompat.Builder(context, CHANNEL_ID_MISSED)
            .setSmallIcon(R.drawable.ic_call_missed)
            .setContentTitle("${context.getString(R.string.call_missed_title)}: $title")
            .setContentText(reason)
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setAutoCancel(true)
            .build()
        notificationManager?.notify(kotlin.math.abs(callId.hashCode()), notification)
    }
}
