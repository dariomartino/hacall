package com.dario.hacall.ui.rules

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.RuleDto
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

data class RulesUiState(
    val rules: List<RuleDto> = emptyList(),
    val loading: Boolean = false,
    val error: String? = null,
    val yaml: String? = null
)

class RulesViewModel(
    private val prefs: UserPreferences = HACallApp.userPreferences,
    private val apiFactory: ApiFactory = defaultFactory,
    private val io: CoroutineDispatcher = Dispatchers.IO
) : ViewModel() {

    private val _uiState = MutableStateFlow(RulesUiState())
    val uiState: StateFlow<RulesUiState> = _uiState.asStateFlow()

    init { refresh() }

    private fun run(block: suspend (BackendApi) -> Unit) {
        _uiState.update { it.copy(error = null) }  // a repeated identical error must re-trigger the snackbar
        viewModelScope.launch {
            try {
                block(prefs.api(apiFactory, io))
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                _uiState.update { it.copy(error = rulesErrorMessage(e)) }
            } finally {
                _uiState.update { it.copy(loading = false) }
            }
        }
    }

    fun refresh() {
        _uiState.update { it.copy(loading = true, error = null) }
        run { api -> val r = api.rules(); _uiState.update { it.copy(rules = r) } }
    }

    fun toggle(id: String, enabled: Boolean) = run { api ->
        api.setRuleEnabled(id, enabled)
        _uiState.update { s -> s.copy(rules = s.rules.map { if (it.id == id) it.copy(enabled = enabled) else it }) }
    }

    fun delete(id: String) = run { api ->
        api.deleteRule(id)
        _uiState.update { s -> s.copy(rules = s.rules.filter { it.id != id }) }
    }

    fun showYaml(id: String) = run { api ->
        val y = api.rule(id).yaml.orEmpty()
        _uiState.update { it.copy(yaml = y) }
    }

    fun dismissYaml() = _uiState.update { it.copy(yaml = null) }
}
