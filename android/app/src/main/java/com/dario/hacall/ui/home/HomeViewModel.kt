package com.dario.hacall.ui.home

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.BackendException
import com.dario.hacall.network.CallDto
import com.dario.hacall.network.backendErrorMessage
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
    val busy: Boolean = false,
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

    fun testCall() {
        if (_uiState.value.busy) return
        viewModelScope.launch {
            _uiState.update { it.copy(busy = true) }
            try {
                val settings = prefs.userSettingsFlow.first()
                val key = withContext(io) { prefs.deviceKey }
                apiFactory(settings.backendUrl, key).testCall(null, settings.defaultVoiceProfile.ifBlank { null })
                _uiState.update { it.copy(message = "Chiamata di prova avviata") }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                if (e is BackendException && e.code == 422 && e.detail == "unknown_voice_profile") {
                    prefs.updateDefaultVoiceProfile("") // stale default: fall back to the server's
                    _uiState.update { it.copy(message = "Profilo voce non più disponibile, scegline un altro") }
                } else {
                    _uiState.update { it.copy(message = backendErrorMessage(e)) }
                }
            } finally {
                _uiState.update { it.copy(busy = false) }
            }
        }
    }

    fun clearMessage() = _uiState.update { it.copy(message = null) }
}
