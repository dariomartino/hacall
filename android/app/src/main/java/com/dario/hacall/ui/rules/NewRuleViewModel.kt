package com.dario.hacall.ui.rules

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.network.RuleDraftDto
import com.dario.hacall.network.rulesErrorMessage
import com.dario.hacall.ui.history.ApiFactory
import com.dario.hacall.ui.history.api
import com.dario.hacall.ui.history.defaultFactory
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

val ruleExamples = listOf(
    "Chiamami se una finestra resta aperta più di 10 minuti con il riscaldamento acceso",
    "Chiamami se il cancello resta aperto più di 10 minuti di notte",
    "Chiamami subito se c'è una perdita d'acqua",
    "Avvisami se esco di casa e restano luci accese",
    "Avvisami se la lavatrice ha finito",
    "Chiamami se la porta d'ingresso si apre di notte"
)

data class NewRuleUiState(
    val draft: RuleDraftDto? = null,
    val loading: Boolean = false,
    val error: String? = null,
    val created: Boolean = false
)

class NewRuleViewModel(
    private val prefs: UserPreferences = HACallApp.userPreferences,
    private val apiFactory: ApiFactory = defaultFactory,
    private val io: CoroutineDispatcher = Dispatchers.IO
) : ViewModel() {

    private val _uiState = MutableStateFlow(NewRuleUiState())
    val uiState: StateFlow<NewRuleUiState> = _uiState.asStateFlow()

    /** First call drafts; once a draft exists, later calls refine it via previous_draft_id. */
    fun generate(text: String) {
        if (_uiState.value.loading) return
        val prev = _uiState.value.draft?.draftId
        _uiState.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val d = prefs.api(apiFactory, io).draftRule(text.trim(), prev)
                _uiState.update { it.copy(draft = d) }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                _uiState.update { it.copy(error = rulesErrorMessage(e)) }
            } finally {
                _uiState.update { it.copy(loading = false) }
            }
        }
    }

    fun create() {
        val id = _uiState.value.draft?.draftId ?: return
        if (_uiState.value.loading) return
        _uiState.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                prefs.api(apiFactory, io).createRule(id)
                _uiState.update { it.copy(created = true) }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                _uiState.update { it.copy(error = rulesErrorMessage(e)) }
            } finally {
                _uiState.update { it.copy(loading = false) }
            }
        }
    }
}
