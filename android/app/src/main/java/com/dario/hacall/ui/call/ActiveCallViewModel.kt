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
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.BackendException
import com.dario.hacall.network.ServerMsg
import com.dario.hacall.network.backendErrorMessage
import com.dario.hacall.network.sharedHttpClient
import com.dario.hacall.service.AnsweredCall
import com.dario.hacall.service.CallAudioService
import com.dario.hacall.service.CallEngineHolder
import com.dario.hacall.service.CallEvent
import com.dario.hacall.service.CallState
import com.dario.hacall.service.CarTelecom
import com.dario.hacall.service.HACallConnectionManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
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
import kotlinx.coroutines.flow.first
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
    /** Outgoing call placed, ringback playing, audio not started yet. */
    val dialing: Boolean = false,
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
private const val RINGS = 2
private const val RING_ON_MS = 1000
private const val RING_CYCLE_MS = 3000L

/** POST /api/calls/outgoing; a stale default voice profile is cleared and the server's used instead. */
private suspend fun defaultPlaceCall(): AnsweredCall = withContext(Dispatchers.IO) {
    val prefs = HACallApp.userPreferences
    val settings = prefs.userSettingsFlow.first()
    val api = BackendApi(settings.backendUrl, prefs.deviceKey, sharedHttpClient)
    val r = try {
        api.outgoingCall(null, settings.defaultVoiceProfile.ifBlank { null })
    } catch (e: BackendException) {
        if (e.code != 422 || e.detail != "unknown_voice_profile") throw e
        prefs.updateDefaultVoiceProfile("")
        api.outgoingCall(null, null)
    }
    AnsweredCall(r.callId, r.callToken, r.personaId.ifBlank { null }, r.title)
}

/**
 * Same as an answered incoming call on the fallback path: no Telecom connection, the service owns the audio.
 * In the car the call also goes through Core-Telecom, so Android Auto shows it and routes the audio.
 * Hands the call to the service started at dial time; false (call ended locally) if that service is not running.
 */
private fun defaultStartAudio(call: AnsweredCall): Boolean {
    HACallConnectionManager.markAnswered(call)
    val inCar = CarTelecom.inCar()
    var started = false
    if (inCar) CarTelecom.startOutgoing(HACallApp.instance, call) { added ->
        if (!started) startAudioFromCar(call, added)
    }
    started = CallAudioService.dialed(call)
    if (started || inCar) return true
    CallAudioService.endCall(HACallApp.instance, call.callId, "error")
    return false
}

/**
 * From the car the app has no visible screen, so Android may refuse the microphone service at dial
 * time. An app with a call in Telecom may start it: try again once Telecom has ours.
 */
private fun startAudioFromCar(call: AnsweredCall, added: Boolean) {
    fun current() = HACallConnectionManager.answeredCall.value?.callId == call.callId
    if (current()) {
        if (added) CallAudioService.start(HACallApp.instance, call)
        else CallAudioService.endCall(HACallApp.instance, call.callId, "error")
    }
    if (!current()) HACallConnectionManager.decline(call.callId, "rejected") // free the backend's call slot
}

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
    },
    private val placeCall: suspend () -> AnsweredCall = ::defaultPlaceCall,
    private val ringback: () -> Ringback = { ToneRingback() },
    private val startAudio: (AnsweredCall) -> Boolean = ::defaultStartAudio,
    /** Frees the backend's call slot when Dario hangs up before the audio started. */
    private val declineOutgoing: (String) -> Unit = { HACallConnectionManager.decline(it, "rejected") },
    /** Starts the call's foreground service while this screen is visible; [stopDialing] releases it unused. */
    private val startDialing: () -> Unit = { CallAudioService.startDialing(HACallApp.instance) },
    private val stopDialing: () -> Unit = { CallAudioService.dialed(null) },
    /** Outlives this ViewModel: a call placed after the screen closed must still be declined. */
    private val processScope: CoroutineScope = HACallConnectionManager.scope
) : ViewModel() {

    private var callToken: String = ""
    private var personaId: String? = null
    private var initialized = false
    @Volatile private var cleared = false

    private val _uiState = MutableStateFlow(ActiveCallUiState())
    val uiState: StateFlow<ActiveCallUiState> = _uiState.asStateFlow()

    private var timerJob: Job? = null
    private var engineJob: Job? = null
    private var personaJob: Job? = null
    private var eventsJob: Job? = null
    private var ringsJob: Job? = null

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

    /** Dario calls home: ringback while the call is created, then the audio starts like an answered call. */
    fun initializeOutgoing() {
        if (initialized) return
        initialized = true
        _uiState.value = ActiveCallUiState(title = "Chiama casa", dialing = true)
        eventsJob = viewModelScope.launch { callEvents.collect { onCallEvent(it) } }
        // The microphone service cannot start from the background (screen off or Home during the ringback).
        startDialing()
        val rings = viewModelScope.launch {
            val tone = ringback()
            try {
                repeat(RINGS) { tone.ring(RING_ON_MS); delay(RING_CYCLE_MS) }
            } finally {
                tone.stop()
            }
        }
        ringsJob = rings
        processScope.launch {
            val call = try {
                placeCall()
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                withContext(Dispatchers.Main) {
                    stopDialing()
                    rings.cancel()
                    endCall("error", backendErrorMessage(e))
                }
                return@launch
            }
            rings.join() // returns at once if the screen closed and cancelled it
            withContext(Dispatchers.Main) {
                if (cleared || _uiState.value.callState == CallState.DISCONNECTED) {
                    stopDialing()
                    declineOutgoing(call.callId)
                    return@withContext
                }
                personaId = call.personaId
                _uiState.update { it.copy(callId = call.callId, title = call.title.ifBlank { it.title }, dialing = false) }
                personaJob = viewModelScope.launch {
                    val p = try { loadPersona(call.personaId) } catch (e: Exception) { return@launch }
                    _uiState.update { it.copy(personaName = p.name, avatar = p.avatar) }
                }
                startEngineCollection()
                if (!startAudio(call)) {
                    declineOutgoing(call.callId)
                    endCall("error")
                }
            }
        }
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
        ringsJob?.cancel()
        if (!s.dialing) HACallConnectionManager.endActiveCall(appContext(), s.callId)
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

    private fun endCall(reason: String, message: String = endMessageFor(reason)) {
        val was = _uiState.value.callState
        if (was == CallState.DISCONNECTED) return
        timerJob?.cancel()
        _uiState.update {
            it.copy(callState = CallState.DISCONNECTED, endMessage = message, needsConfirmation = false, inProgress = null)
        }
        viewModelScope.launch {
            if (was != CallState.RINGING) delay(closeDelayMs) // a ringing call has nothing to show
            _uiState.update { it.copy(finish = true) }
        }
    }

    override fun onCleared() {
        super.onCleared()
        cleared = true
        timerJob?.cancel()
    }
}
