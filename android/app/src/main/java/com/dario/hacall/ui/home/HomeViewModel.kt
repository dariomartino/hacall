package com.dario.hacall.ui.home

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.CallDto
import com.dario.hacall.network.sharedHttpClient
import com.dario.hacall.service.fetchFcmToken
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

data class HomeUiState(
    val paired: Boolean = false,
    /** False also when the backend is unreachable. */
    val haConnected: Boolean = false,
    val lastCall: CallDto? = null,
    val message: String? = null
)

class HomeViewModel(
    private val prefs: UserPreferences = HACallApp.userPreferences,
    private val apiFactory: (String, String?) -> BackendApi = { url, key -> BackendApi(url, key, sharedHttpClient) },
    private val io: CoroutineDispatcher = Dispatchers.IO,
    private val fcmToken: suspend () -> String? = ::fetchFcmToken
) : ViewModel() {

    private val _uiState = MutableStateFlow(HomeUiState())
    val uiState: StateFlow<HomeUiState> = _uiState.asStateFlow()

    init { refresh() }

    fun refresh() {
        viewModelScope.launch {
            val settings = prefs.userSettingsFlow.first()
            val key = withContext(io) { prefs.deviceKey }
            _uiState.update { it.copy(paired = key != null) }
            launch {
                val ok = try {
                    apiFactory(settings.backendUrl, null).health()
                } catch (e: Exception) {
                    if (e is CancellationException) throw e
                    false
                }
                _uiState.update { it.copy(haConnected = ok) }
            }
            if (key != null) {
                // Re-send the FCM token so a rotation missed by onNewToken still reaches the backend.
                launch {
                    try {
                        fcmToken()?.let { apiFactory(settings.backendUrl, key).putFcmToken(it) }
                    } catch (e: Exception) {
                        if (e is CancellationException) throw e
                    }
                }
                try {
                    val last = apiFactory(settings.backendUrl, key).calls(1, 0).firstOrNull()
                    _uiState.update { it.copy(lastCall = last) }
                } catch (e: Exception) {
                    if (e is CancellationException) throw e
                    _uiState.update { it.copy(lastCall = null) }
                }
            }
        }
    }

    fun clearMessage() = _uiState.update { it.copy(message = null) }
}
