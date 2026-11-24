package com.dario.hacall.ui.settings

import android.os.Build
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.preferences.DEFAULT_BACKEND_URL
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.BackendException
import com.dario.hacall.service.fetchFcmToken
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import java.io.IOException

data class SettingsUiState(
    val backendUrl: String = DEFAULT_BACKEND_URL,
    val pairingCode: String = "",
    val paired: Boolean = false,
    val voiceProfiles: List<String> = emptyList(),
    val defaultVoiceProfile: String = "",
    val isBusy: Boolean = false,
    val feedbackMessage: String? = null
)

sealed interface SettingsUiEvent {
    data class BackendUrlChanged(val url: String) : SettingsUiEvent
    data class PairingCodeChanged(val code: String) : SettingsUiEvent
    data class VoiceProfileSelected(val name: String) : SettingsUiEvent
    object Pair : SettingsUiEvent
    object TestCall : SettingsUiEvent
    object ClearFeedbackMessage : SettingsUiEvent
}

private val sharedClient by lazy { OkHttpClient() }

class SettingsViewModel(
    private val userPreferences: UserPreferences = HACallApp.userPreferences,
    private val apiFactory: (String, String?) -> BackendApi = { url, key -> BackendApi(url, key, sharedClient) },
    private val fcmToken: suspend () -> String? = ::fetchFcmToken,
    private val deviceName: String = Build.MODEL ?: "Android"
) : ViewModel() {

    private val _uiState = MutableStateFlow(SettingsUiState(paired = userPreferences.deviceKey != null))
    val uiState: StateFlow<SettingsUiState> = _uiState.asStateFlow()

    init {
        viewModelScope.launch {
            userPreferences.userSettingsFlow.collect { s ->
                _uiState.update {
                    it.copy(backendUrl = s.backendUrl, defaultVoiceProfile = s.defaultVoiceProfile)
                }
            }
        }
        if (_uiState.value.paired) loadVoiceProfiles()
    }

    fun onEvent(event: SettingsUiEvent) {
        when (event) {
            is SettingsUiEvent.BackendUrlChanged -> _uiState.update { it.copy(backendUrl = event.url) }
            is SettingsUiEvent.PairingCodeChanged -> _uiState.update { it.copy(pairingCode = event.code) }
            is SettingsUiEvent.VoiceProfileSelected -> {
                _uiState.update { it.copy(defaultVoiceProfile = event.name) }
                viewModelScope.launch { userPreferences.updateDefaultVoiceProfile(event.name) }
            }
            is SettingsUiEvent.Pair -> pair()
            is SettingsUiEvent.TestCall -> testCall()
            is SettingsUiEvent.ClearFeedbackMessage -> _uiState.update { it.copy(feedbackMessage = null) }
        }
    }

    /** Trims trailing slashes, rejects bare schemes, adds http:// (https:// for nabu.casa) when omitted. */
    fun sanitizeUrl(rawUrl: String): String {
        val trimmed = rawUrl.trim().trimEnd('/')
        if (trimmed.isBlank() || trimmed == "http:" || trimmed == "https:") return ""
        return when {
            trimmed.startsWith("http://") || trimmed.startsWith("https://") -> trimmed
            trimmed.contains(".nabu.casa") -> "https://$trimmed"
            else -> "http://$trimmed"
        }
    }

    private fun errorMessage(e: Throwable, pairing: Boolean): String = when {
        e is IOException -> "Backend non raggiungibile"
        e is BackendException && pairing && e.code == 401 -> "Codice errato"
        e is BackendException && e.code == 429 -> "Troppi tentativi, riprova tra 10 minuti"
        e is BackendException && e.code == 401 -> "Dispositivo non autorizzato, associa di nuovo"
        e is BackendException && e.code == 409 && e.detail == "busy" -> "Un'altra chiamata è già in corso"
        e is BackendException && e.code == 409 && e.detail == "no_device" -> "Nessun dispositivo registrato per le notifiche"
        e is BackendException && e.code == 503 -> "Notifiche push non disponibili sul server"
        e is BackendException -> "Errore del backend (${e.code})"
        else -> "Errore imprevisto"
    }

    private fun pair() {
        val state = _uiState.value
        val url = sanitizeUrl(state.backendUrl)
        if (url.isEmpty()) {
            _uiState.update { it.copy(feedbackMessage = "URL non valido") }
            return
        }
        viewModelScope.launch {
            _uiState.update { it.copy(isBusy = true) }
            try {
                val key = apiFactory(url, null).pair(state.pairingCode.trim(), deviceName)
                userPreferences.deviceKey = key
                userPreferences.updateBackendUrl(url)
                _uiState.update {
                    it.copy(paired = true, backendUrl = url, pairingCode = "", feedbackMessage = "Dispositivo associato")
                }
                // Pairing already succeeded: a missing/failed FCM token must not undo it.
                runCatching { fcmToken()?.let { apiFactory(url, key).putFcmToken(it) } }
                loadVoiceProfiles()
            } catch (e: Exception) {
                _uiState.update { it.copy(feedbackMessage = errorMessage(e, pairing = true)) }
            } finally {
                _uiState.update { it.copy(isBusy = false) }
            }
        }
    }

    private fun loadVoiceProfiles() {
        viewModelScope.launch {
            try {
                val p = apiFactory(sanitizeUrl(_uiState.value.backendUrl), userPreferences.deviceKey).voiceProfiles()
                _uiState.update {
                    it.copy(
                        voiceProfiles = p.profiles.map { v -> v.name },
                        defaultVoiceProfile = it.defaultVoiceProfile.ifBlank { p.default }
                    )
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(feedbackMessage = errorMessage(e, pairing = false)) }
            }
        }
    }

    private fun testCall() {
        val state = _uiState.value
        if (!state.paired) return
        viewModelScope.launch {
            _uiState.update { it.copy(isBusy = true) }
            try {
                val profile = state.defaultVoiceProfile.ifBlank { null }
                apiFactory(sanitizeUrl(state.backendUrl), userPreferences.deviceKey).testCall(null, profile)
                _uiState.update { it.copy(feedbackMessage = "Chiamata di prova avviata") }
            } catch (e: Exception) {
                _uiState.update { it.copy(feedbackMessage = errorMessage(e, pairing = false)) }
            } finally {
                _uiState.update { it.copy(isBusy = false) }
            }
        }
    }
}
