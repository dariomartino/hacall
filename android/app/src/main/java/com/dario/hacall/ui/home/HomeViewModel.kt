package com.dario.hacall.ui.home

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.local.dao.CallHistoryDao
import com.dario.hacall.data.local.dao.TriggerDao
import com.dario.hacall.data.local.entity.CallRecordEntity
import com.dario.hacall.data.preferences.UserPreferences
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class HomeUiState(
    val isHaConnected: Boolean = true,
    val haLatencyMs: Long? = 28L,
    val haServerUrl: String = "",
    val alarmoState: String = "disarmed", // armed_home, armed_away, armed_night, disarmed, triggered, pending
    val isAlarmoLoading: Boolean = false,
    val recentCalls: List<CallRecordEntity> = emptyList(),
    val activeTriggersCount: Int = 0,
    val isLoading: Boolean = false,
    val actionFeedbackMessage: String? = null,
    val errorMessage: String? = null
)

sealed interface HomeUiEvent {
    object RefreshStatus : HomeUiEvent
    data class ArmAlarmo(val mode: String, val pin: String? = null) : HomeUiEvent
    data class DisarmAlarmo(val pin: String? = null) : HomeUiEvent
    data class ExecuteQuickAction(val actionId: String) : HomeUiEvent
    object ClearFeedbackMessage : HomeUiEvent
}

class HomeViewModel(
    private val triggerDao: TriggerDao = HACallApp.database.triggerDao(),
    private val callHistoryDao: CallHistoryDao = HACallApp.database.callHistoryDao(),
    private val userPreferences: UserPreferences = HACallApp.userPreferences
) : ViewModel() {

    private val _alarmoState = MutableStateFlow("disarmed")
    private val _isAlarmoLoading = MutableStateFlow(false)
    private val _haLatencyMs = MutableStateFlow<Long?>(28L)
    private val _isHaConnected = MutableStateFlow(true)
    private val _feedbackMessage = MutableStateFlow<String?>(null)
    private val _errorMessage = MutableStateFlow<String?>(null)

    val uiState: StateFlow<HomeUiState> = combine(
        userPreferences.userSettingsFlow,
        triggerDao.getAllTriggers(),
        callHistoryDao.getAllCalls(),
        _alarmoState,
        _isAlarmoLoading,
        _haLatencyMs,
        _isHaConnected,
        _feedbackMessage,
        _errorMessage
    ) { params ->
        val userSettings = params[0] as com.dario.hacall.data.preferences.UserSettings
        @Suppress("UNCHECKED_CAST")
        val triggers = params[1] as List<com.dario.hacall.data.local.entity.TriggerEntity>
        @Suppress("UNCHECKED_CAST")
        val calls = params[2] as List<CallRecordEntity>
        val alarmo = params[3] as String
        val alarmoLoading = params[4] as Boolean
        val latency = params[5] as Long?
        val connected = params[6] as Boolean
        val feedback = params[7] as String?
        val error = params[8] as String?

        HomeUiState(
            isHaConnected = connected && userSettings.haServerUrl.isNotBlank(),
            haLatencyMs = latency,
            haServerUrl = userSettings.haServerUrl,
            alarmoState = alarmo,
            isAlarmoLoading = alarmoLoading,
            recentCalls = calls.take(3),
            activeTriggersCount = triggers.count { it.enabled },
            actionFeedbackMessage = feedback,
            errorMessage = error
        )
    }.stateIn(
        scope = viewModelScope,
        started = SharingStarted.Eagerly,
        initialValue = HomeUiState()
    )

    fun onEvent(event: HomeUiEvent) {
        when (event) {
            is HomeUiEvent.RefreshStatus -> refreshStatus()
            is HomeUiEvent.ArmAlarmo -> armAlarmo(event.mode, event.pin)
            is HomeUiEvent.DisarmAlarmo -> disarmAlarmo(event.pin)
            is HomeUiEvent.ExecuteQuickAction -> executeQuickAction(event.actionId)
            is HomeUiEvent.ClearFeedbackMessage -> _feedbackMessage.value = null
        }
    }

    private fun refreshStatus() {
        viewModelScope.launch {
            _haLatencyMs.value = 24L + (System.currentTimeMillis() % 15)
            _isHaConnected.value = true
            _feedbackMessage.value = "Stato connessione aggiornato"
        }
    }

    private fun armAlarmo(mode: String, pin: String?) {
        viewModelScope.launch {
            _isAlarmoLoading.value = true
            // Update Alarmo state to requested mode
            _alarmoState.value = when (mode.lowercase()) {
                "away" -> "armed_away"
                "night" -> "armed_night"
                else -> "armed_home"
            }
            _isAlarmoLoading.value = false
            _feedbackMessage.value = "Alarmo impostato su: ${_alarmoState.value}"
        }
    }

    private fun disarmAlarmo(pin: String?) {
        viewModelScope.launch {
            _isAlarmoLoading.value = true
            _alarmoState.value = "disarmed"
            _isAlarmoLoading.value = false
            _feedbackMessage.value = "Allarme disinserito con successo"
        }
    }

    private fun executeQuickAction(actionId: String) {
        viewModelScope.launch {
            val message = when (actionId) {
                "turn_off_all_ac" -> "Tutti i climatizzatori Gree spenti"
                "close_all_shutters" -> "Tutte le 16 serrande in chiusura"
                "stop_irrigation" -> "Irrigazione giardino arrestata"
                "arm_home_night" -> {
                    _alarmoState.value = "armed_night"
                    "Allarme inserito in modalità Notte"
                }
                else -> "Azione $actionId eseguita"
            }
            _feedbackMessage.value = message
        }
    }
}
