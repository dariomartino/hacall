package com.dario.hacall.ui.actions

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.local.dao.ActionDao
import com.dario.hacall.data.local.entity.ActionEntity
import com.dario.hacall.data.preferences.UserPreferences
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.UUID

data class ActionsUiState(
    val actions: List<ActionEntity> = emptyList(),
    val filteredActions: List<ActionEntity> = emptyList(),
    val searchQuery: String = "",
    val selectedDomainFilter: String? = null,
    val firingActionId: String? = null,
    val feedbackMessage: String? = null,
    val isLoading: Boolean = false,
    val errorMessage: String? = null
)

sealed interface ActionsUiEvent {
    data class SearchQueryChanged(val query: String) : ActionsUiEvent
    data class DomainFilterSelected(val domain: String?) : ActionsUiEvent
    data class TestFireAction(val action: ActionEntity) : ActionsUiEvent
    data class AddAction(val action: ActionEntity) : ActionsUiEvent
    data class DeleteAction(val action: ActionEntity) : ActionsUiEvent
    object ClearFeedbackMessage : ActionsUiEvent
}

class ActionsViewModel(
    private val actionDao: ActionDao = HACallApp.database.actionDao(),
    private val userPreferences: UserPreferences = HACallApp.userPreferences
) : ViewModel() {

    private val _searchQuery = MutableStateFlow("")
    private val _domainFilter = MutableStateFlow<String?>(null)
    private val _firingActionId = MutableStateFlow<String?>(null)
    private val _feedbackMessage = MutableStateFlow<String?>(null)
    private val _errorMessage = MutableStateFlow<String?>(null)

    private data class ActionFilter(val query: String, val domain: String?)
    private data class ActionStatus(val firingId: String?, val feedback: String?, val error: String?)

    private val _filterFlow = combine(_searchQuery, _domainFilter) { query, domain ->
        ActionFilter(query, domain)
    }

    private val _statusFlow = combine(_firingActionId, _feedbackMessage, _errorMessage) { firingId, feedback, error ->
        ActionStatus(firingId, feedback, error)
    }

    val uiState: StateFlow<ActionsUiState> = combine(
        actionDao.getAllActions(),
        _filterFlow,
        _statusFlow
    ) { actions, filter, status ->
        val filtered = actions.filter { action ->
            val matchesQuery = filter.query.isBlank() ||
                    action.name.contains(filter.query, ignoreCase = true) ||
                    action.service.contains(filter.query, ignoreCase = true) ||
                    action.domain.contains(filter.query, ignoreCase = true) ||
                    action.targetEntities.any { it.contains(filter.query, ignoreCase = true) }
            val matchesDomain = filter.domain == null || action.domain.equals(filter.domain, ignoreCase = true)
            matchesQuery && matchesDomain
        }

        ActionsUiState(
            actions = actions,
            filteredActions = filtered,
            searchQuery = filter.query,
            selectedDomainFilter = filter.domain,
            firingActionId = status.firingId,
            feedbackMessage = status.feedback,
            errorMessage = status.error
        )
    }.stateIn(
        scope = viewModelScope,
        started = SharingStarted.Eagerly,
        initialValue = ActionsUiState()
    )

    fun onEvent(event: ActionsUiEvent) {
        when (event) {
            is ActionsUiEvent.SearchQueryChanged -> _searchQuery.value = event.query
            is ActionsUiEvent.DomainFilterSelected -> _domainFilter.value = event.domain
            is ActionsUiEvent.TestFireAction -> testFireAction(event.action)
            is ActionsUiEvent.AddAction -> addAction(event.action)
            is ActionsUiEvent.DeleteAction -> deleteAction(event.action)
            is ActionsUiEvent.ClearFeedbackMessage -> _feedbackMessage.value = null
        }
    }

    private fun testFireAction(action: ActionEntity) {
        viewModelScope.launch {
            _firingActionId.value = action.id
            delay(500) // Simulate network/HA service dispatch
            _firingActionId.value = null
            _feedbackMessage.value = "Azione '${action.name}' (${action.service}) eseguita con successo!"
        }
    }

    private fun addAction(action: ActionEntity) {
        viewModelScope.launch {
            actionDao.insertAction(action)
            _feedbackMessage.value = "Nuova azione '${action.name}' registrata!"
        }
    }

    private fun deleteAction(action: ActionEntity) {
        viewModelScope.launch {
            actionDao.deleteAction(action)
            _feedbackMessage.value = "Azione '${action.name}' rimossa"
        }
    }
}
