package com.dario.hacall.ui.call

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.telecom.CallAudioState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.audio.CallAudioEngine
import com.dario.hacall.data.persona.computeSampleSize
import com.dario.hacall.network.ServerMsg
import com.dario.hacall.service.AnsweredCall
import com.dario.hacall.service.CallEngineHolder
import com.dario.hacall.service.CallEvent
import com.dario.hacall.service.CallState
import com.dario.hacall.service.HACallConnectionManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID

data class CallLine(val role: Role, val text: String) {
    enum class Role { USER, ASSISTANT, ACTION }
}

class PersonaView(val name: String, val avatar: Bitmap?)

data class ActiveCallUiState(
    val callId: String = "",
    val title: String = "Chiamata Assistente HA",
    val prompt: String = "",
    /** Request level: urgente | normale | info. */
    val priority: String = "normale",
    val callState: CallState = CallState.ACTIVE,
    val callDurationSeconds: Int = 0,
    val connected: Boolean = false,
    val isMuted: Boolean = false,
    val isSpeakerphoneOn: Boolean = false,
    val level: Float = 0f,
    val personaName: String = "",
    val avatar: Bitmap? = null,
    val lines: List<CallLine> = emptyList(),
    val inProgress: CallLine? = null,
    val needsConfirmation: Boolean = false,
    val endMessage: String? = null,
    /** The activity should close. */
    val finish: Boolean = false
)

sealed interface ActiveCallUiEvent {
    object AnswerCall : ActiveCallUiEvent
    object DeclineCall : ActiveCallUiEvent
    object EndCall : ActiveCallUiEvent
    data class ToggleMute(val muted: Boolean) : ActiveCallUiEvent
    data class ToggleSpeakerphone(val speakerOn: Boolean) : ActiveCallUiEvent
}

fun endMessageFor(reason: String): String = when (reason) {
    "ai_unavailable" -> "Assistente non disponibile"
    "dropped" -> "Chiamata interrotta"
    "expired" -> "Chiamata scaduta"
    "error" -> "Errore durante la chiamata"
    "timeout" -> "Chiamata terminata per inattività"
    else -> "Chiamata terminata"
}

private const val AVATAR_PX = 256

private suspend fun defaultLoadPersona(personaId: String?): PersonaView {
    val p = HACallApp.personaRepository.forCall(personaId)
    val avatar = p.imagePath?.let { path ->
        withContext(Dispatchers.IO) {
            try {
                val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                BitmapFactory.decodeFile(path, bounds)
                BitmapFactory.decodeFile(
                    path,
                    BitmapFactory.Options().apply { inSampleSize = computeSampleSize(bounds.outWidth, bounds.outHeight, AVATAR_PX) }
                )
            } catch (e: Exception) {
                null
            }
        }
    }
    return PersonaView(p.name, avatar)
}

@OptIn(ExperimentalCoroutinesApi::class)
class ActiveCallViewModel(
    private val appContext: () -> Context = { HACallApp.instance },
    private val engines: StateFlow<CallAudioEngine?> = CallEngineHolder.current,
    private val callEvents: SharedFlow<CallEvent> = HACallConnectionManager.callEvents,
    private val setSpeaker: (Boolean) -> Unit = CallEngineHolder::setSpeaker,
    private val loadPersona: suspend (String?) -> PersonaView = ::defaultLoadPersona,
    private val closeDelayMs: Long = 2000,
    /** Is this call still ringing (Telecom connection or pending fallback ringing)? */
    private val isRinging: (String) -> Boolean = { id ->
        HACallConnectionManager.getActiveConnection()?.callId == id ||
            HACallConnectionManager.callerFor(id) != null ||
            HACallConnectionManager.answeredCall.value?.callId == id
    }
) : ViewModel() {

    private var callToken: String = ""
    private var personaId: String? = null
    private var initialized = false

    private val _uiState = MutableStateFlow(ActiveCallUiState())
    val uiState: StateFlow<ActiveCallUiState> = _uiState.asStateFlow()

    private var timerJob: Job? = null
    private var engineJob: Job? = null
    private var personaJob: Job? = null
    private var eventsJob: Job? = null

    /** Idempotent for the same callId; a different callId resets everything. */
    fun initializeCall(
        callId: String,
        isIncoming: Boolean,
        title: String = "",
        prompt: String = "",
        callToken: String = "",
        personaId: String? = null,
        level: String = ""
    ) {
        val id = if (callId.isNotBlank()) callId else UUID.randomUUID().toString()
        if (initialized && _uiState.value.callId == id) return
        initialized = true
        timerJob?.cancel(); engineJob?.cancel(); personaJob?.cancel(); eventsJob?.cancel()
        this.callToken = callToken
        this.personaId = personaId
        _uiState.value = ActiveCallUiState(
            callId = id,
            title = title.ifBlank { "Chiamata Domotica HA" },
            prompt = prompt,
            priority = level.ifBlank { "normale" },
            callState = if (isIncoming) CallState.RINGING else CallState.ACTIVE
        )
        personaJob = viewModelScope.launch {
            val p = try { loadPersona(personaId) } catch (e: Exception) { return@launch }
            _uiState.update { it.copy(personaName = p.name, avatar = p.avatar) }
        }
        eventsJob = viewModelScope.launch { callEvents.collect { onCallEvent(it) } }
        if (!isIncoming) startEngineCollection()
        // An event emitted before collection started would be missed: check the state once.
        else if (!isRinging(id)) endCall("user")
    }

    private fun onCallEvent(e: CallEvent) {
        val s = _uiState.value
        when (e) {
            is CallEvent.Answered ->
                if (e.callId == s.callId && s.callState == CallState.RINGING) activate()
            is CallEvent.Rejected ->
                if (e.callId == s.callId && s.callState == CallState.RINGING) endCall("user")
            is CallEvent.Disconnected ->
                if (e.callId == s.callId) endCall("user")
            is CallEvent.AudioStateChanged ->
                _uiState.update { it.copy(isSpeakerphoneOn = e.route and CallAudioState.ROUTE_SPEAKER != 0) }
            is CallEvent.HoldChanged -> Unit
        }
    }

    fun onEvent(event: ActiveCallUiEvent) {
        when (event) {
            ActiveCallUiEvent.AnswerCall -> answerCall()
            ActiveCallUiEvent.DeclineCall -> declineCall()
            ActiveCallUiEvent.EndCall -> userEndCall()
            is ActiveCallUiEvent.ToggleMute -> engines.value?.setMuted(event.muted)
            is ActiveCallUiEvent.ToggleSpeakerphone -> {
                setSpeaker(event.speakerOn)
                _uiState.update { it.copy(isSpeakerphoneOn = event.speakerOn) }
            }
        }
    }

    private fun activate() {
        _uiState.update { it.copy(callState = CallState.ACTIVE) }
        startEngineCollection()
    }

    private fun answerCall() {
        val s = _uiState.value
        if (s.callState != CallState.RINGING) return
        activate() // before answer(): a second tap is ignored by the state check
        HACallConnectionManager.answer(appContext(), AnsweredCall(s.callId, callToken, personaId, s.title))
    }

    private fun declineCall() {
        val s = _uiState.value
        if (s.callState != CallState.RINGING) return
        endCall("user")
        HACallConnectionManager.reject(appContext(), s.callId)
    }

    private fun userEndCall() {
        val s = _uiState.value
        if (s.callState == CallState.DISCONNECTED) return
        HACallConnectionManager.endActiveCall(appContext(), s.callId)
        // The engine's ended/Disconnected normally finishes the screen; do it here too in case no engine runs.
        endCall("user")
    }

    private fun startEngineCollection() {
        engineJob?.cancel()
        engineJob = viewModelScope.launch {
            // Only this call's live engine: a previous call's engine may still be held and already ended.
            engines.filterNotNull().filter { it.callId == _uiState.value.callId && it.ended.value == null }.collectLatest { e ->
                // Subscribe to events first: they have no replay.
                launch { e.events.collect { onServerMsg(it) } }
                launch { e.ready.collect { r -> if (r) onReady() } }
                launch { e.levels.collect { l -> _uiState.update { it.copy(level = l) } } }
                launch { e.muted.collect { m -> _uiState.update { it.copy(isMuted = m) } } }
                launch { e.ended.filterNotNull().collect { endCall(it) } }
            }
        }
    }

    private fun onReady() {
        if (_uiState.value.connected || _uiState.value.callState == CallState.DISCONNECTED) return
        _uiState.update { it.copy(connected = true) }
        timerJob?.cancel()
        timerJob = viewModelScope.launch {
            while (true) {
                delay(1000)
                _uiState.update { it.copy(callDurationSeconds = it.callDurationSeconds + 1) }
            }
        }
    }

    private fun onServerMsg(m: ServerMsg) {
        _uiState.update { s ->
            when (m) {
                is ServerMsg.Transcript -> {
                    val line = CallLine(if (m.role == "user") CallLine.Role.USER else CallLine.Role.ASSISTANT, m.text)
                    if (m.final) s.copy(lines = s.lines + line, inProgress = null) else s.copy(inProgress = line)
                }
                is ServerMsg.Action ->
                    if (m.status == "needs_confirmation") s.copy(needsConfirmation = true)
                    else s.copy(needsConfirmation = false, lines = s.lines + CallLine(CallLine.Role.ACTION, m.message))
                else -> s
            }
        }
    }

    private fun endCall(reason: String) {
        val was = _uiState.value.callState
        if (was == CallState.DISCONNECTED) return
        timerJob?.cancel()
        _uiState.update {
            it.copy(callState = CallState.DISCONNECTED, endMessage = endMessageFor(reason), needsConfirmation = false, inProgress = null)
        }
        viewModelScope.launch {
            if (was != CallState.RINGING) delay(closeDelayMs) // a ringing call has nothing to show
            _uiState.update { it.copy(finish = true) }
        }
    }

    override fun onCleared() {
        super.onCleared()
        timerJob?.cancel()
    }
}
