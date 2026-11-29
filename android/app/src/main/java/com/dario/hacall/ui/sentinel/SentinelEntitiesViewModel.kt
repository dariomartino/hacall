package com.dario.hacall.ui.sentinel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.network.SentinelEntityDto
import com.dario.hacall.network.backendErrorMessage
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

const val NO_AREA = "Senza stanza"

/** Filters by name, entity_id or area (case-insensitive) and groups by area; "Senza stanza" last. */
fun groupByArea(entities: List<SentinelEntityDto>, query: String): List<Pair<String, List<SentinelEntityDto>>> {
    val q = query.trim()
    return entities
        .filter { q.isEmpty() || listOfNotNull(it.name, it.entityId, it.area).any { f -> f.contains(q, ignoreCase = true) } }
        .groupBy { it.area?.takeIf(String::isNotBlank) ?: NO_AREA }
        .toList()
        .sortedWith(compareBy({ it.first == NO_AREA }, { it.first.lowercase() }))
        .map { (area, list) -> area to list.sortedBy { it.name.ifBlank { it.entityId }.lowercase() } }
}

data class SentinelEntitiesUiState(
    val entities: List<SentinelEntityDto> = emptyList(),
    val query: String = "",
    val loading: Boolean = false,
    val loadError: String? = null,
    val error: String? = null
)

class SentinelEntitiesViewModel(
    private val prefs: UserPreferences = HACallApp.userPreferences,
    private val apiFactory: ApiFactory = defaultFactory,
    private val io: CoroutineDispatcher = Dispatchers.IO
) : ViewModel() {

    private val _uiState = MutableStateFlow(SentinelEntitiesUiState())
    val uiState: StateFlow<SentinelEntitiesUiState> = _uiState.asStateFlow()

    init { refresh() }

    fun refresh() {
        _uiState.update { it.copy(loading = true, loadError = null, error = null) }
        viewModelScope.launch {
            try {
                val list = prefs.api(apiFactory, io).sentinelEntities()
                _uiState.update { it.copy(entities = list) }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                _uiState.update { it.copy(loadError = backendErrorMessage(e)) }
            } finally {
                _uiState.update { it.copy(loading = false) }
            }
        }
    }

    fun setQuery(q: String) = _uiState.update { it.copy(query = q) }

    /** Optimistic: flips the row now, rolls back and reports on failure. */
    fun setIgnored(entityId: String, ignored: Boolean) {
        // Clearing first lets a repeated identical error re-trigger the snackbar.
        _uiState.update { it.copy(error = null, entities = it.entities.withIgnored(entityId, ignored)) }
        viewModelScope.launch {
            try {
                prefs.api(apiFactory, io).setSentinelIgnored(entityId, ignored)
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                _uiState.update { it.copy(entities = it.entities.withIgnored(entityId, !ignored), error = backendErrorMessage(e)) }
            }
        }
    }

    private fun List<SentinelEntityDto>.withIgnored(id: String, ignored: Boolean) =
        map { if (it.entityId == id) it.copy(ignored = ignored) else it }
}
