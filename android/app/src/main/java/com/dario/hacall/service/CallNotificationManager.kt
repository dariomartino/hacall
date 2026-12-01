package com.dario.hacall.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.VibrationAttributes
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.Person
import androidx.core.graphics.drawable.IconCompat
import com.dario.hacall.R
import com.dario.hacall.ui.MainActivity
import com.dario.hacall.ui.alert.SuppressConfirmActivity
import com.dario.hacall.ui.call.ActiveCallActivity

class CallNotificationManager private constructor(private val context: Context) {

    private val notificationManager = context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
    private val vibrator = context.getSystemService(Vibrator::class.java)
    private val mainHandler = Handler(Looper.getMainLooper())
    private var player: MediaPlayer? = null
    private var wakeLock: PowerManager.WakeLock? = null
    @Volatile private var ringingCallId: String? = null

    companion object {
        private const val TAG = "HACallNotif"
        private const val LEGACY_CHANNEL_ID_INCOMING = "ha_incoming_calls"
        const val CHANNEL_ID_INCOMING = "ha_incoming_ring"
        const val CHANNEL_ID_ACTIVE = "ha_active_calls"
        const val CHANNEL_ID_MISSED = "ha_missed_calls"

        const val CHANNEL_ID_ALERTS = "alerts"
        const val CHANNEL_ID_ALERTS_INFO = "alerts_info"

        /** Stable per request; above the fixed ids and the call ids. */
        fun requestNotificationId(requestId: String) = 10_000 + (requestId.hashCode() and 0x7fffffff) % 900_000

        const val NOTIFICATION_ID_ACTIVE = 1001
        const val NOTIFICATION_ID_MIC_PERMISSION = 1002
        const val NOTIFICATION_ID_INCOMING_BASE = 2000

        @Volatile private var instance: CallNotificationManager? = null

        fun getInstance(context: Context): CallNotificationManager =
            instance ?: synchronized(this) {
                instance ?: CallNotificationManager(context.applicationContext).also { instance = it }
            }
    }

    fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && notificationManager != null) {
            // Channel sound is fixed at creation; the per-persona ringtone is played by startRinging().
            notificationManager.deleteNotificationChannel(LEGACY_CHANNEL_ID_INCOMING)
            val incomingChannel = NotificationChannel(
                CHANNEL_ID_INCOMING,
                context.getString(R.string.channel_incoming_call),
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = context.getString(R.string.channel_incoming_call_desc)
                setSound(null, null)
                enableVibration(false)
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

            val alertsChannel = NotificationChannel(CHANNEL_ID_ALERTS, "Segnalazioni", NotificationManager.IMPORTANCE_HIGH)
            val alertsInfoChannel = NotificationChannel(CHANNEL_ID_ALERTS_INFO, "Segnalazioni informative", NotificationManager.IMPORTANCE_DEFAULT)

            notificationManager.createNotificationChannels(
                listOf(incomingChannel, activeChannel, missedChannel, alertsChannel, alertsInfoChannel)
            )
        }
    }

    private fun requestAction(requestId: String, action: String, label: String): NotificationCompat.Action {
        val intent = Intent(context, AlertActionReceiver::class.java).apply {
            this.action = AlertActionReceiver.ACTION_RESPOND
            putExtra(AlertActionReceiver.EXTRA_REQUEST_ID, requestId)
            putExtra(AlertActionReceiver.EXTRA_ACTION, action)
        }
        val pi = PendingIntent.getBroadcast(
            context, (requestId + "_" + action).hashCode(), intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Action.Builder(0, label, pi).build()
    }

    /** Opens the link directly (no receiver): a tap never answers, declines or responds. Null if its app is missing. */
    private fun linkAction(key: String, index: Int, link: Link): NotificationCompat.Action? = try {
        val intent = linkIntent(context, link)
        intent?.let {
            val pi = PendingIntent.getActivity(
                context, (key + "_link" + index).hashCode(), it,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            NotificationCompat.Action.Builder(0, link.title, pi).build()
        }
    } catch (e: Exception) {
        // A bad link (e.g. file:// -> FileUriExposedException) must never block the alert or the ringing call.
        Log.w("CallNotificationManager", "link skipped: ${e.javaClass.simpleName}")
        null
    }

    /** Links go after the existing actions: Android shows at most 3, so they only fill free slots. */
    private fun NotificationCompat.Builder.addLinks(key: String, links: List<Link>) = apply {
        links.forEachIndexed { i, link -> linkAction(key, i, link)?.let(::addAction) }
    }

    /** Alert with Chiamami/Ignora/(Gestisci tu)/Non segnalare più; later result/missed/cancel reuse the same id. */
    fun showAlert(alert: Alert) {
        val suppress = PendingIntent.getActivity(
            context, (alert.requestId + "_suppress").hashCode(),
            Intent(context, SuppressConfirmActivity::class.java).apply {
                putExtra(AlertActionReceiver.EXTRA_REQUEST_ID, alert.requestId)
                flags = Intent.FLAG_ACTIVITY_NEW_TASK
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val urgent = alert.level != "info"
        val builder = NotificationCompat.Builder(context, if (urgent) CHANNEL_ID_ALERTS else CHANNEL_ID_ALERTS_INFO)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle(alert.title)
            .setContentText(alert.context)
            .setStyle(NotificationCompat.BigTextStyle().bigText(alert.context))
            .setPriority(if (urgent) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .addAction(requestAction(alert.requestId, "call", "Chiamami"))
            .addAction(requestAction(alert.requestId, "ignore", "Ignora"))
        if (alert.canHandle) builder.addAction(requestAction(alert.requestId, "handle", "Gestisci tu"))
        builder.addAction(NotificationCompat.Action.Builder(0, "Non segnalare più", suppress).build())
        builder.addLinks(alert.requestId, alert.links)
        notificationManager?.notify(requestNotificationId(alert.requestId), builder.build())
    }

    fun cancelRequest(requestId: String) {
        notificationManager?.cancel(requestNotificationId(requestId))
    }

    /** Persistent (not auto-cancel) with a Richiama button. */
    fun showRequestMissed(requestId: String, title: String) {
        val n = NotificationCompat.Builder(context, CHANNEL_ID_MISSED)
            .setSmallIcon(R.drawable.ic_call_missed)
            .setContentTitle("${context.getString(R.string.call_missed_title)}: $title")
            .addAction(requestAction(requestId, "call", "Richiama"))
            .setAutoCancel(false)
            .build()
        notificationManager?.notify(requestNotificationId(requestId), n)
    }

    fun showRequestResult(requestId: String, title: String, text: String) {
        val n = NotificationCompat.Builder(context, CHANNEL_ID_ALERTS_INFO)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .build()
        notificationManager?.notify(requestNotificationId(requestId), n)
    }

    /** Replaces the alert: the request was already closed on the backend. */
    fun showRequestClosed(requestId: String) {
        val n = NotificationCompat.Builder(context, CHANNEL_ID_ALERTS_INFO)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle("Già chiusa")
            .setAutoCancel(true)
            .setTimeoutAfter(10_000)
            .build()
        notificationManager?.notify(requestNotificationId(requestId), n)
    }

    /** Separate id so the alert and its buttons stay available for a retry. */
    fun showRespondFailed(requestId: String) {
        val n = NotificationCompat.Builder(context, CHANNEL_ID_ALERTS)
            .setSmallIcon(R.drawable.ic_call_missed)
            .setContentTitle("Non riuscito, riprova")
            .setAutoCancel(true)
            .setTimeoutAfter(30_000)
            .build()
        notificationManager?.notify(requestNotificationId(requestId) + 1_000_000, n)
    }

    /** Ringing notification (CallStyle with persona name/photo) plus the persona ringtone. */
    fun showIncomingCallNotification(call: IncomingCall, caller: CallerInfo?) {
        val callId = call.callId
        val fullScreenIntent = Intent(context, ActiveCallActivity::class.java).apply {
            action = ActiveCallActivity.ACTION_INCOMING_CALL
            putExtra(HACallConnectionService.EXTRA_CALL_ID, callId)
            putExtra(HACallConnectionService.EXTRA_TITLE, call.title)
            putExtra(HACallConnectionService.EXTRA_CALL_TOKEN, call.callToken)
            putExtra(HACallConnectionService.EXTRA_PERSONA_ID, call.personaId)
            putExtra(HACallConnectionService.EXTRA_LEVEL, call.level)
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val fullScreenPendingIntent = PendingIntent.getActivity(
            context,
            callId.hashCode(),
            fullScreenIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        // An activity, not a receiver: Android 12+ blocks activity starts from notification trampolines.
        val answerIntent = Intent(context, ActiveCallActivity::class.java).apply {
            action = ActiveCallActivity.ACTION_ANSWER_CALL
            putExtra(HACallConnectionService.EXTRA_CALL_ID, callId)
            putExtra(HACallConnectionService.EXTRA_CALL_TOKEN, call.callToken)
            putExtra(HACallConnectionService.EXTRA_PERSONA_ID, call.personaId)
            putExtra(HACallConnectionService.EXTRA_TITLE, call.title)
            flags = Intent.FLAG_ACTIVITY_NEW_TASK
        }
        val answerPendingIntent = PendingIntent.getActivity(
            context,
            (callId + "_ans").hashCode(),
            answerIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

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

        val timeoutMs = ringTimeoutMs(System.currentTimeMillis(), call.ts)
        val person = Person.Builder()
            .setName(caller?.name ?: call.title)
            .setImportant(true)
            .apply { caller?.avatar?.let { setIcon(IconCompat.createWithBitmap(it)) } }
            .build()

        val notification = NotificationCompat.Builder(context, CHANNEL_ID_INCOMING)
            .setSmallIcon(R.drawable.ic_call)
            .setContentText(call.title)
            .setStyle(NotificationCompat.CallStyle.forIncomingCall(person, rejectPendingIntent, answerPendingIntent))
            .addPerson(person)
            .setPriority(NotificationCompat.PRIORITY_MAX)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setOngoing(true)
            .setAutoCancel(false)
            .setTimeoutAfter(timeoutMs)
            .setFullScreenIntent(fullScreenPendingIntent, true)
            .addLinks(callId, call.links)
            .build()

        notificationManager?.notify(incomingNotificationId(callId), notification)
        startRinging(callId, caller?.ringtoneUri, caller?.vibrate ?: true, timeoutMs)
        mainHandler.postDelayed({ onRingingTimeout(call) }, timeoutMs)
    }

    /** Covers the fallback path (no Telecom connection); with a connection its own timeout fires first. */
    private fun onRingingTimeout(call: IncomingCall) {
        if (ringingCallId != call.callId) return
        cancelRingingNotification(call.callId)
        if (HACallConnectionManager.getActiveConnection()?.callId != call.callId) {
            HACallConnectionManager.decline(call.callId, "no_answer")
            showMissedCallNotification(call.callId, call.title, "Nessuna risposta")
        }
    }

    fun cancelRingingNotification(callId: String) {
        notificationManager?.cancel(incomingNotificationId(callId))
        HACallConnectionManager.clearPendingCaller(callId)
        if (ringingCallId == callId) silenceRinging()
    }

    private fun incomingNotificationId(callId: String) =
        NOTIFICATION_ID_INCOMING_BASE + (kotlin.math.abs(callId.hashCode()) % 1000)

    @Synchronized
    private fun startRinging(callId: String, ringtoneUri: String?, vibrate: Boolean, timeoutMs: Long) {
        silenceRinging()
        ringingCallId = callId
        // Keeps the Handler timeout running in deep sleep; released by silenceRinging().
        wakeLock = (context.getSystemService(Context.POWER_SERVICE) as? PowerManager)
            ?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "hacall:ringing")
            ?.apply { acquire(timeoutMs + 5_000) }
        val am = context.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
        val mode = am?.ringerMode ?: AudioManager.RINGER_MODE_NORMAL
        val attrs = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
            .build()
        if (mode == AudioManager.RINGER_MODE_NORMAL) {
            // Persona ringtone first; the system default if it is missing or unreadable.
            val candidates = listOfNotNull(
                ringtoneUri?.let(Uri::parse),
                RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
            )
            for (uri in candidates) {
                val mp = MediaPlayer()
                try {
                    mp.setAudioAttributes(attrs)
                    mp.setDataSource(context, uri)
                    mp.isLooping = true
                    mp.prepare()
                    mp.start()
                    player = mp
                    break
                } catch (e: Exception) {
                    Log.w(TAG, "cannot play ringtone $uri", e)
                    mp.release()
                }
            }
        }
        if (vibrate && mode != AudioManager.RINGER_MODE_SILENT) {
            val effect = VibrationEffect.createWaveform(longArrayOf(0, 1000, 1000), 0)
            if (Build.VERSION.SDK_INT >= 33) {
                vibrator?.vibrate(effect, VibrationAttributes.createForUsage(VibrationAttributes.USAGE_RINGTONE))
            } else {
                @Suppress("DEPRECATION")
                vibrator?.vibrate(effect, attrs)
            }
        }
    }

    @Synchronized
    fun silenceRinging() {
        ringingCallId = null
        player?.let {
            try { it.stop() } catch (e: IllegalStateException) { /* never started */ }
            it.release()
        }
        player = null
        vibrator?.cancel()
        wakeLock?.let { if (it.isHeld) it.release() }
        wakeLock = null
    }

    /** The ongoing-call notification; CallAudioService posts it as its foreground notification. */
    fun buildActiveCallNotification(callId: String, title: String): Notification {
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

        return NotificationCompat.Builder(context, CHANNEL_ID_ACTIVE)
            .setSmallIcon(R.drawable.ic_call)
            .setContentTitle(context.getString(R.string.active_call_ongoing))
            .setContentText(title)
            .setOngoing(true)
            .setContentIntent(pendingIntent)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .addAction(R.drawable.ic_call_end, context.getString(R.string.action_hangup), hangupPendingIntent)
            .build()
    }

    fun cancelActiveCallForeground() {
        notificationManager?.cancel(NOTIFICATION_ID_ACTIVE)
    }

    /** A call could not start because RECORD_AUDIO is missing: ask the user to open the app and grant it. */
    fun showMicPermissionNotification() {
        val openApp = PendingIntent.getActivity(
            context, 2, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_ID_MISSED)
            .setSmallIcon(R.drawable.ic_call_missed)
            .setContentTitle(context.getString(R.string.mic_permission_title))
            .setContentText(context.getString(R.string.mic_permission_text))
            .setStyle(NotificationCompat.BigTextStyle().bigText(context.getString(R.string.mic_permission_text)))
            .setContentIntent(openApp)
            .setAutoCancel(true)
            .build()
        notificationManager?.notify(NOTIFICATION_ID_MIC_PERMISSION, notification)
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
