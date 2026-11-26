package com.dario.hacall.ui.history

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.CallDetailDto
import com.dario.hacall.network.CallDto
import com.dario.hacall.network.RequestDto
import com.dario.hacall.network.backendErrorMessage
import com.dario.hacall.network.sharedHttpClient
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private const val PAGE = 50

fun statusLabel(status: String) = when (status) {
    "completed" -> "Completata"
    "no_answer" -> "Senza risposta"
    "rejected" -> "Rifiutata"
    "dropped" -> "Interrotta"
    "failed" -> "Fallita"
    "ringing", "active" -> "In corso"
    else -> status
}

internal typealias ApiFactory = (String, String?) -> BackendApi

internal val defaultFactory: ApiFactory = { url, key -> BackendApi(url, key, sharedHttpClient) }

internal suspend fun UserPreferences.api(factory: ApiFactory, io: CoroutineDispatcher): BackendApi {
    val url = userSettingsFlow.first().backendUrl
    return factory(url, withContext(io) { deviceKey })
}

data class HistoryUiState(
    val calls: List<CallDto> = emptyList(),
    val requests: List<RequestDto> = emptyList(),
    val loading: Boolean = false,
    val endReached: Boolean = false,
    val error: String? = null
)

class CallHistoryViewModel(
    private val prefs: UserPreferences = HACallApp.userPreferences,
    private val apiFactory: ApiFactory = defaultFactory,
    private val io: CoroutineDispatcher = Dispatchers.IO
) : ViewModel() {

    private val _uiState = MutableStateFlow(HistoryUiState())
    val uiState: StateFlow<HistoryUiState> = _uiState.asStateFlow()

    init { refresh() }

    fun refresh() {
        _uiState.update { HistoryUiState() }
        loadMore()
        loadRequests()
    }

    // Best effort: a failure just leaves the Segnalazioni section empty (the calls load reports errors).
    private fun loadRequests() {
        viewModelScope.launch {
            try {
                val r = prefs.api(apiFactory, io).requests(20, 0)
                _uiState.update { it.copy(requests = r) }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
            }
        }
    }

    fun loadMore() {
        val s = _uiState.value
        if (s.loading || s.endReached) return
        _uiState.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            try {
                val page = prefs.api(apiFactory, io).calls(PAGE, s.calls.size)
                _uiState.update { it.copy(calls = it.calls + page, endReached = page.size < PAGE) }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                _uiState.update { it.copy(error = backendErrorMessage(e)) }
            } finally {
                _uiState.update { it.copy(loading = false) }
            }
        }
    }
}

data class DetailUiState(
    val detail: CallDetailDto? = null,
    val loading: Boolean = false,
    val error: String? = null
)

class CallDetailViewModel(
    private val prefs: UserPreferences = HACallApp.userPreferences,
    private val apiFactory: ApiFactory = defaultFactory,
    private val io: CoroutineDispatcher = Dispatchers.IO
) : ViewModel() {

    private val _uiState = MutableStateFlow(DetailUiState())
    val uiState: StateFlow<DetailUiState> = _uiState.asStateFlow()

    fun load(id: String) {
        _uiState.update { DetailUiState(loading = true) }
        viewModelScope.launch {
            try {
                val d = prefs.api(apiFactory, io).call(id)
                _uiState.update { DetailUiState(detail = d) }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                _uiState.update { DetailUiState(error = backendErrorMessage(e)) }
            }
        }
    }
}
