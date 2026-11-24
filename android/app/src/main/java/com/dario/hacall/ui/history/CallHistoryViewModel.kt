package com.dario.hacall.ui.history

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.local.dao.CallHistoryDao
import com.dario.hacall.data.local.entity.CallRecordEntity
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class CallHistoryUiState(
    val calls: List<CallRecordEntity> = emptyList(),
    val filteredCalls: List<CallRecordEntity> = emptyList(),
    val statusFilter: String? = null,
    val expandedCallIds: Set<String> = emptySet(),
    val feedbackMessage: String? = null,
    val isLoading: Boolean = false,
    val errorMessage: String? = null
)

sealed interface CallHistoryUiEvent {
    data class StatusFilterSelected(val status: String?) : CallHistoryUiEvent
    data class ToggleCardExpanded(val callId: String) : CallHistoryUiEvent
    data class DeleteCallRecord(val callId: String) : CallHistoryUiEvent
    object ClearAllHistory : CallHistoryUiEvent
    object ClearFeedbackMessage : CallHistoryUiEvent
}

class CallHistoryViewModel(
    private val callHistoryDao: CallHistoryDao = HACallApp.database.callHistoryDao()
) : ViewModel() {

    private val _statusFilter = MutableStateFlow<String?>(null)
    private val _expandedCallIds = MutableStateFlow<Set<String>>(emptySet())
    private val _feedbackMessage = MutableStateFlow<String?>(null)
    private val _errorMessage = MutableStateFlow<String?>(null)

    val uiState: StateFlow<CallHistoryUiState> = combine(
        callHistoryDao.getAllCalls(),
        _statusFilter,
        _expandedCallIds,
        _feedbackMessage,
        _errorMessage
    ) { calls, filter, expanded, feedback, error ->
        val filtered = calls.filter { call ->
            filter == null || call.status.equals(filter, ignoreCase = true)
        }

        CallHistoryUiState(
            calls = calls,
            filteredCalls = filtered,
            statusFilter = filter,
            expandedCallIds = expanded,
            feedbackMessage = feedback,
            errorMessage = error
        )
    }.stateIn(
        scope = viewModelScope,
        started = SharingStarted.Eagerly,
        initialValue = CallHistoryUiState()
    )

    fun onEvent(event: CallHistoryUiEvent) {
        when (event) {
            is CallHistoryUiEvent.StatusFilterSelected -> _statusFilter.value = event.status
            is CallHistoryUiEvent.ToggleCardExpanded -> toggleExpanded(event.callId)
            is CallHistoryUiEvent.DeleteCallRecord -> deleteCall(event.callId)
            is CallHistoryUiEvent.ClearAllHistory -> clearAllHistory()
            is CallHistoryUiEvent.ClearFeedbackMessage -> _feedbackMessage.value = null
        }
    }

    private fun toggleExpanded(callId: String) {
        _expandedCallIds.update { set ->
            if (set.contains(callId)) set - callId else set + callId
        }
    }

    private fun deleteCall(callId: String) {
        viewModelScope.launch {
            callHistoryDao.deleteCall(callId)
            _expandedCallIds.update { it - callId }
            _feedbackMessage.value = "Chiamata rimossa dallo storico"
        }
    }

    private fun clearAllHistory() {
        viewModelScope.launch {
            callHistoryDao.clearHistory()
            _expandedCallIds.value = emptySet()
            _feedbackMessage.value = "Cronologia chiamate cancellata"
        }
    }
}
