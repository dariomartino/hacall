package com.dario.hacall.service

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import android.telecom.Connection
import android.telecom.ConnectionRequest
import android.telecom.ConnectionService
import android.telecom.DisconnectCause
import android.telecom.PhoneAccount
import android.telecom.PhoneAccountHandle
import android.telecom.TelecomManager
import com.dario.hacall.R

class HACallConnectionService : ConnectionService() {
    companion object {
        const val ACCOUNT_ID = "ha_voice_call_account"
        const val EXTRA_CALL_ID = "call_id"
        const val EXTRA_CALL_TOKEN = "call_token"
        const val EXTRA_TITLE = "title"
        const val EXTRA_PERSONA_ID = "persona_id"
        const val EXTRA_LEVEL = "level"
        const val EXTRA_CALLER_NAME = "caller_name"
        const val EXTRA_TS = "ts"
        const val EXTRA_LINKS = "links"

        fun getPhoneAccountHandle(context: Context): PhoneAccountHandle {
            return PhoneAccountHandle(
                ComponentName(context, HACallConnectionService::class.java),
                ACCOUNT_ID
            )
        }

        fun registerPhoneAccount(context: Context) {
            val telecomManager = context.getSystemService(Context.TELECOM_SERVICE) as? TelecomManager ?: return
            val handle = getPhoneAccountHandle(context)
            val phoneAccount = PhoneAccount.builder(handle, "HA Voice Call")
                .setCapabilities(PhoneAccount.CAPABILITY_SELF_MANAGED)
                .setHighlightColor(context.getColor(R.color.ha_primary))
                .setShortDescription("Home Assistant AI Voice Assistant")
                .addSupportedUriScheme(PhoneAccount.SCHEME_SIP)
                .build()
            telecomManager.registerPhoneAccount(phoneAccount)
        }
    }

    override fun onCreateIncomingConnection(
        connectionManagerPhoneAccount: PhoneAccountHandle?,
        request: ConnectionRequest?
    ): Connection {
        val extras = request?.extras ?: return Connection.createFailedConnection(
            DisconnectCause(DisconnectCause.ERROR, "Missing extras")
        )

        val callId = extras.getString(EXTRA_CALL_ID) ?: return Connection.createFailedConnection(
            DisconnectCause(DisconnectCause.ERROR, "Missing call_id")
        )
        val callToken = extras.getString(EXTRA_CALL_TOKEN) ?: return Connection.createFailedConnection(
            DisconnectCause(DisconnectCause.ERROR, "Missing call_token")
        )
        val title = extras.getString(EXTRA_TITLE) ?: "Home Assistant"

        val connection = HACallConnection(applicationContext, isIncoming = true).apply {
            this.callId = callId
            this.callToken = callToken
            this.title = title
            this.personaId = extras.getString(EXTRA_PERSONA_ID)
            this.level = extras.getString(EXTRA_LEVEL).orEmpty()
            this.ts = extras.getLong(EXTRA_TS, System.currentTimeMillis())
            this.links = parseLinks(extras.getString(EXTRA_LINKS))

            setAddress(Uri.fromParts(PhoneAccount.SCHEME_SIP, "assistant@homeassistant.local", null), TelecomManager.PRESENTATION_ALLOWED)
            setCallerDisplayName(extras.getString(EXTRA_CALLER_NAME) ?: title, TelecomManager.PRESENTATION_ALLOWED)
            connectionCapabilities = Connection.CAPABILITY_MUTE or Connection.CAPABILITY_HOLD or Connection.CAPABILITY_SUPPORT_HOLD
            connectionProperties = Connection.PROPERTY_SELF_MANAGED
            audioModeIsVoip = true
            setRinging()
            startRingingTimeout(ringTimeoutMs(System.currentTimeMillis(), this.ts))
        }

        HACallConnectionManager.setActiveConnection(connection)
        return connection
    }

    override fun onCreateIncomingConnectionFailed(
        connectionManagerPhoneAccount: PhoneAccountHandle?,
        request: ConnectionRequest?
    ) {
        super.onCreateIncomingConnectionFailed(connectionManagerPhoneAccount, request)
        val extras = request?.extras
        val callId = extras?.getString(EXTRA_CALL_ID)
        val title = extras?.getString(EXTRA_TITLE) ?: "Home Assistant"
        val notifications = CallNotificationManager.getInstance(applicationContext)
        if (callId != null) {
            notifications.cancelRingingNotification(callId) // also clears pendingCaller
            HACallConnectionManager.decline(callId, "no_answer")
        }
        notifications.showMissedCallNotification(
            callId ?: "unknown", title, "Chiamata non riuscita (linea occupata)"
        )
    }

    override fun onCreateOutgoingConnection(
        connectionManagerPhoneAccount: PhoneAccountHandle?,
        request: ConnectionRequest?
    ): Connection {
        val connection = HACallConnection(applicationContext, isIncoming = false).apply {
            callId = java.util.UUID.randomUUID().toString()
            title = "Home Assistant Voice"
            setAddress(request?.address, TelecomManager.PRESENTATION_ALLOWED)
            setCallerDisplayName(title, TelecomManager.PRESENTATION_ALLOWED)
            connectionCapabilities = Connection.CAPABILITY_MUTE or Connection.CAPABILITY_HOLD
            connectionProperties = Connection.PROPERTY_SELF_MANAGED
            audioModeIsVoip = true
            setDialing()
        }
        HACallConnectionManager.setActiveConnection(connection)
        return connection
    }
}
