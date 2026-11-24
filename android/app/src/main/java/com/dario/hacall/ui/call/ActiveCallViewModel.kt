package com.dario.hacall.ui.call

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.audio.AudioVisualizerHelper
import com.dario.hacall.data.local.dao.CallHistoryDao
import com.dario.hacall.data.local.entity.CallRecordEntity
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.network.models.ActionProposedMessage
import com.dario.hacall.network.models.TranscriptionMessage
import android.content.Context
import com.dario.hacall.service.AnsweredCall
import com.dario.hacall.service.CallState
import com.dario.hacall.service.HACallConnectionManager
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.util.UUID

data class ActiveCallUiState(
    val callId: String = "",
    val title: String = "Chiamata Assistente HA",
    val prompt: String = "",
    val priority: String = "medium",
    val callState: CallState = CallState.ACTIVE,
    val callDurationSeconds: Int = 0,
    val isMuted: Boolean = false,
    val isSpeakerphoneOn: Boolean = false,
    val currentRmsAmplitude: Float = 0.05f,
    val waveformBars: FloatArray = FloatArray(32) { 0.05f },
    val transcriptions: List<TranscriptionMessage> = emptyList(),
    val inProgressTranscript: String = "",
    val proposedAction: ActionProposedMessage? = null,
    val showActionConfirmationSheet: Boolean = false,
    val aiProvider: String = "gemini",
    val errorMessage: String? = null
) {
    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (javaClass != other?.javaClass) return false

        other as ActiveCallUiState
        return callId == other.callId &&
                title == other.title &&
                prompt == other.prompt &&
                priority == other.priority &&
                callState == other.callState &&
                callDurationSeconds == other.callDurationSeconds &&
                isMuted == other.isMuted &&
                isSpeakerphoneOn == other.isSpeakerphoneOn &&
                currentRmsAmplitude == other.currentRmsAmplitude &&
                waveformBars.contentEquals(other.waveformBars) &&
                transcriptions == other.transcriptions &&
                inProgressTranscript == other.inProgressTranscript &&
                proposedAction == other.proposedAction &&
                showActionConfirmationSheet == other.showActionConfirmationSheet &&
                aiProvider == other.aiProvider &&
                errorMessage == other.errorMessage
    }

    override fun hashCode(): Int {
        var result = callId.hashCode()
        result = 31 * result + title.hashCode()
        result = 31 * result + prompt.hashCode()
        result = 31 * result + priority.hashCode()
        result = 31 * result + callState.hashCode()
        result = 31 * result + callDurationSeconds
        result = 31 * result + isMuted.hashCode()
        result = 31 * result + isSpeakerphoneOn.hashCode()
        result = 31 * result + currentRmsAmplitude.hashCode()
        result = 31 * result + waveformBars.contentHashCode()
        result = 31 * result + transcriptions.hashCode()
        result = 31 * result + inProgressTranscript.hashCode()
        result = 31 * result + (proposedAction?.hashCode() ?: 0)
        result = 31 * result + showActionConfirmationSheet.hashCode()
        result = 31 * result + aiProvider.hashCode()
        result = 31 * result + (errorMessage?.hashCode() ?: 0)
        return result
    }
}

sealed interface ActiveCallUiEvent {
    object AnswerCall : ActiveCallUiEvent
    object DeclineCall : ActiveCallUiEvent
    object EndCall : ActiveCallUiEvent
    data class ToggleMute(val muted: Boolean) : ActiveCallUiEvent
    data class ToggleSpeakerphone(val speakerOn: Boolean) : ActiveCallUiEvent
    data class ConfirmProposedAction(val approved: Boolean) : ActiveCallUiEvent
    object DismissConfirmationSheet : ActiveCallUiEvent
    data class UpdateAmplitude(val amplitude: Float) : ActiveCallUiEvent
    data class ReceiveTranscription(val message: TranscriptionMessage) : ActiveCallUiEvent
    data class ProposeAction(val action: ActionProposedMessage) : ActiveCallUiEvent
}

class ActiveCallViewModel(
    private val callHistoryDao: CallHistoryDao = HACallApp.database.callHistoryDao(),
    private val userPreferences: UserPreferences = HACallApp.userPreferences,
    private val appContext: () -> Context = { HACallApp.instance }
) : ViewModel() {

    private var callToken: String = ""
    private var personaId: String? = null

    private val _uiState = MutableStateFlow(ActiveCallUiState())
    val uiState: StateFlow<ActiveCallUiState> = _uiState.asStateFlow()

    private var durationTimerJob: Job? = null
    private var visualizerJob: Job? = null
    private var waveformPhase: Float = 0f

    fun initializeCall(
        callId: String,
        isIncoming: Boolean,
        title: String = "",
        prompt: String = "",
        callToken: String = "",
        personaId: String? = null
    ) {
        this.callToken = callToken
        this.personaId = personaId
        val initialCallId = if (callId.isNotBlank()) callId else UUID.randomUUID().toString()
        _uiState.update { state ->
            state.copy(
                callId = initialCallId,
                title = if (title.isNotBlank()) title else "Chiamata Domotica HA",
                prompt = prompt,
                callState = if (isIncoming) CallState.RINGING else CallState.ACTIVE
            )
        }

        if (!isIncoming) {
            startCallTimer()
            startVisualizerAnimation()
        }
    }

    fun onEvent(event: ActiveCallUiEvent) {
        when (event) {
            is ActiveCallUiEvent.AnswerCall -> answerCall()
            is ActiveCallUiEvent.DeclineCall -> declineCall()
            is ActiveCallUiEvent.EndCall -> endCall()
            is ActiveCallUiEvent.ToggleMute -> toggleMute(event.muted)
            is ActiveCallUiEvent.ToggleSpeakerphone -> toggleSpeakerphone(event.speakerOn)
            is ActiveCallUiEvent.ConfirmProposedAction -> confirmProposedAction(event.approved)
            is ActiveCallUiEvent.DismissConfirmationSheet -> dismissConfirmationSheet()
            is ActiveCallUiEvent.UpdateAmplitude -> updateAudioAmplitude(event.amplitude)
            is ActiveCallUiEvent.ReceiveTranscription -> receiveTranscription(event.message)
            is ActiveCallUiEvent.ProposeAction -> proposeAction(event.action)
        }
    }

    private fun answerCall() {
        if (_uiState.value.callState != CallState.RINGING) return
        val s = _uiState.value
        HACallConnectionManager.answer(appContext(), AnsweredCall(s.callId, callToken, personaId, s.title))
        _uiState.update { it.copy(callState = CallState.ACTIVE) }
        startCallTimer()
        startVisualizerAnimation()
    }

    private fun declineCall() {
        if (_uiState.value.callState != CallState.RINGING) return
        durationTimerJob?.cancel()
        visualizerJob?.cancel()
        HACallConnectionManager.reject(appContext(), _uiState.value.callId)
        _uiState.update { it.copy(callState = CallState.DISCONNECTED) }
        persistCallRecord("REJECTED")
    }

    private fun endCall() {
        durationTimerJob?.cancel()
        visualizerJob?.cancel()
        HACallConnectionManager.endActiveCall(appContext(), _uiState.value.callId)
        _uiState.update { it.copy(callState = CallState.DISCONNECTED) }
        persistCallRecord("COMPLETED")
    }

    private fun toggleMute(muted: Boolean) {
        _uiState.update { it.copy(isMuted = muted) }
    }

    private fun toggleSpeakerphone(speakerOn: Boolean) {
        _uiState.update { it.copy(isSpeakerphoneOn = speakerOn) }
    }

    private fun confirmProposedAction(approved: Boolean) {
        val action = _uiState.value.proposedAction
        _uiState.update {
            it.copy(
                showActionConfirmationSheet = false,
                proposedAction = null
            )
        }
        if (approved && action != null) {
            // Append assistant confirmation note to transcript
            val confirmMsg = TranscriptionMessage(
                sender = "assistant",
                text = "Eseguo l'azione: ${action.description}",
                isFinal = true
            )
            receiveTranscription(confirmMsg)
        }
    }

    private fun dismissConfirmationSheet() {
        _uiState.update { it.copy(showActionConfirmationSheet = false) }
    }

    private fun updateAudioAmplitude(amplitude: Float) {
        val clamped = if (amplitude.isNaN() || amplitude < 0.0f) 0.0f else amplitude.coerceAtMost(1.0f)
        waveformPhase += 0.2f
        val bars = AudioVisualizerHelper.generateWaveformBars(clamped, 32, waveformPhase)
        _uiState.update {
            it.copy(
                currentRmsAmplitude = clamped,
                waveformBars = bars
            )
        }
    }

    private fun receiveTranscription(message: TranscriptionMessage) {
        _uiState.update { state ->
            if (message.isFinal) {
                state.copy(
                    transcriptions = state.transcriptions + message,
                    inProgressTranscript = ""
                )
            } else {
                state.copy(
                    inProgressTranscript = message.text
                )
            }
        }
    }

    private fun proposeAction(action: ActionProposedMessage) {
        _uiState.update {
            it.copy(
                proposedAction = action,
                showActionConfirmationSheet = true
            )
        }
    }

    private fun startCallTimer() {
        durationTimerJob?.cancel()
        durationTimerJob = viewModelScope.launch {
            while (isActive && _uiState.value.callState == CallState.ACTIVE) {
                delay(1000)
                _uiState.update { it.copy(callDurationSeconds = it.callDurationSeconds + 1) }
            }
        }
    }

    private fun startVisualizerAnimation() {
        visualizerJob?.cancel()
        visualizerJob = viewModelScope.launch {
            while (isActive && _uiState.value.callState == CallState.ACTIVE) {
                delay(80)
                val currentAmp = _uiState.value.currentRmsAmplitude
                waveformPhase += 0.15f
                val safeAmp = if (currentAmp.isNaN() || currentAmp < 0.05f) 0.08f else currentAmp.coerceAtMost(1.0f)
                val bars = AudioVisualizerHelper.generateWaveformBars(
                    safeAmp,
                    32,
                    waveformPhase
                )
                _uiState.update { it.copy(waveformBars = bars) }
            }
        }
    }

    private fun persistCallRecord(status: String) {
        val currentState = _uiState.value
        viewModelScope.launch {
            try {
                val transcriptJson = Json.encodeToString(currentState.transcriptions)
                val record = CallRecordEntity(
                    callId = if (currentState.callId.isNotBlank()) currentState.callId else UUID.randomUUID().toString(),
                    triggerTitle = currentState.title,
                    durationSeconds = currentState.callDurationSeconds,
                    status = status,
                    aiProvider = currentState.aiProvider,
                    transcriptJson = transcriptJson,
                    executedActionsJson = "[]"
                )
                callHistoryDao.insertCall(record)
            } catch (e: Exception) {
                // Ignore persistence errors in offline/test mode
            }
        }
    }

    override fun onCleared() {
        super.onCleared()
        durationTimerJob?.cancel()
        visualizerJob?.cancel()
    }
}
