package com.dario.hacall.ui.call

import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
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

        params = paramsOf(intent) ?: paramsOf(null)!!
        handleAnswer(intent)

        setContent {
            val p = params
            HACallTheme(darkTheme = true) {
                ActiveCallScreen(
                    callId = p.callId,
                    isIncoming = p.isIncoming,
                    title = p.title,
                    prompt = p.prompt,
                    callToken = p.token,
                    personaId = p.personaId,
                    level = p.level,
                    onCallEnded = { finish() }
                )
            }
        }
    }

    private class CallParams(
        val callId: String, val isIncoming: Boolean, val title: String,
        val prompt: String, val token: String, val personaId: String?, val level: String
    )

    private var params by mutableStateOf(CallParams("", false, "", "", "", null, ""))

    /** Null when the intent names no call (keeps the current one on screen). */
    private fun paramsOf(i: Intent?): CallParams? {
        val id = i?.getStringExtra(EXTRA_CALL_ID)
        if (id == null && i != null) return null
        return CallParams(
            callId = id ?: UUID.randomUUID().toString(),
            isIncoming = i?.action == ACTION_INCOMING_CALL,
            title = i?.getStringExtra(EXTRA_TITLE) ?: "Chiamata Assistente HA",
            prompt = i?.getStringExtra(EXTRA_PROMPT) ?: "",
            token = i?.getStringExtra(HACallConnectionService.EXTRA_CALL_TOKEN).orEmpty(),
            personaId = i?.getStringExtra(HACallConnectionService.EXTRA_PERSONA_ID),
            level = i?.getStringExtra(HACallConnectionService.EXTRA_LEVEL).orEmpty()
        )
    }

    // singleTop: a new call or the notification's Rispondi may arrive while this UI is open.
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        paramsOf(intent)?.let { params = it } // the screen re-initializes when callId changes
        handleAnswer(intent)
    }

    private fun handleAnswer(intent: Intent?) {
        if (intent?.action != ACTION_ANSWER_CALL) return
        val callId = intent.getStringExtra(EXTRA_CALL_ID) ?: return
        // A recreation must not re-answer.
        setIntent(Intent(intent).setAction(null))
        if (HACallConnectionManager.answeredCall.value?.callId == callId) return // already answered: no second onAnswer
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
