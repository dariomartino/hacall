package com.dario.hacall.ui.call

import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import com.dario.hacall.service.AnsweredCall
import com.dario.hacall.service.HACallConnectionManager
import com.dario.hacall.service.HACallConnectionService
import com.dario.hacall.ui.theme.HACallTheme
import java.util.UUID

class ActiveCallActivity : ComponentActivity() {

    companion object {
        const val ACTION_INCOMING_CALL = "com.dario.hacall.ACTION_INCOMING_CALL"
        const val ACTION_ANSWER_CALL = "com.dario.hacall.ACTION_ANSWER_CALL"
        const val ACTION_SHOW_CALL = "com.dario.hacall.ACTION_SHOW_CALL"

        const val EXTRA_CALL_ID = "call_id"
        const val EXTRA_TITLE = "title"
        const val EXTRA_PROMPT = "prompt"
        const val EXTRA_PRIORITY = "priority"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // Ensure lockscreen display and turn screen on
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(
                WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
                        WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON or
                        WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
            )
        }

        val callId = intent?.getStringExtra(EXTRA_CALL_ID) ?: UUID.randomUUID().toString()
        val title = intent?.getStringExtra(EXTRA_TITLE) ?: "Chiamata Assistente HA"
        val prompt = intent?.getStringExtra(EXTRA_PROMPT) ?: ""
        val isIncoming = intent?.action == ACTION_INCOMING_CALL
        handleAnswer(intent)

        setContent {
            HACallTheme(darkTheme = true) {
                ActiveCallScreen(
                    callId = callId,
                    isIncoming = isIncoming,
                    title = title,
                    prompt = prompt,
                    callToken = intent?.getStringExtra(HACallConnectionService.EXTRA_CALL_TOKEN).orEmpty(),
                    personaId = intent?.getStringExtra(HACallConnectionService.EXTRA_PERSONA_ID),
                    onCallEnded = { finish() }
                )
            }
        }
    }

    // singleTop: the notification's Rispondi may arrive while the full-screen ringing UI is open.
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleAnswer(intent)
    }

    private fun handleAnswer(intent: Intent?) {
        if (intent?.action != ACTION_ANSWER_CALL) return
        val callId = intent.getStringExtra(EXTRA_CALL_ID) ?: return
        HACallConnectionManager.answer(
            applicationContext,
            AnsweredCall(
                callId = callId,
                callToken = intent.getStringExtra(HACallConnectionService.EXTRA_CALL_TOKEN).orEmpty(),
                personaId = intent.getStringExtra(HACallConnectionService.EXTRA_PERSONA_ID),
                title = intent.getStringExtra(EXTRA_TITLE) ?: "Home Assistant"
            )
        )
    }
}
