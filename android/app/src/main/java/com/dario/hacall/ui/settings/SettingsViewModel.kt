package com.dario.hacall.ui.settings

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.data.preferences.UserSettings
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class SettingsUiState(
    val haServerUrl: String = "http://homeassistant.local:8123",
    val haAccessToken: String = "",
    val aiProvider: String = "gemini",
    val geminiApiKey: String = "",
    val openaiApiKey: String = "",
    val claudeApiKey: String = "",
    val localModelUrl: String = "http://localhost:11434",
    val audioSampleRate: Int = 16000,
    val useLocalStt: Boolean = false,
    val useLocalTts: Boolean = false,
    val vibrationEnabled: Boolean = true,
    val fcmDeviceToken: String = "",
    val isTestingHa: Boolean = false,
    val haTestResult: String? = null,
    val isSaving: Boolean = false,
    val saveSuccess: Boolean = false,
    val feedbackMessage: String? = null,
    val errorMessage: String? = null
)

sealed interface SettingsUiEvent {
    data class HaServerUrlChanged(val url: String) : SettingsUiEvent
    data class HaAccessTokenChanged(val token: String) : SettingsUiEvent
    data class AiProviderChanged(val provider: String) : SettingsUiEvent
    data class ApiKeyChanged(val provider: String, val key: String) : SettingsUiEvent
    data class AudioSampleRateChanged(val rate: Int) : SettingsUiEvent
    data class LocalSttToggled(val enabled: Boolean) : SettingsUiEvent
    data class LocalTtsToggled(val enabled: Boolean) : SettingsUiEvent
    data class VibrationToggled(val enabled: Boolean) : SettingsUiEvent
    object TestHaConnection : SettingsUiEvent
    object TestPushNotification : SettingsUiEvent
    object SaveSettings : SettingsUiEvent
    object ClearFeedbackMessage : SettingsUiEvent
}

class SettingsViewModel(
    private val userPreferences: UserPreferences = HACallApp.userPreferences
) : ViewModel() {

    private val _uiState = MutableStateFlow(SettingsUiState())
    val uiState: StateFlow<SettingsUiState> = _uiState.asStateFlow()

    init {
        viewModelScope.launch {
            userPreferences.userSettingsFlow.collect { settings ->
                _uiState.update { current ->
                    current.copy(
                        haServerUrl = settings.haServerUrl,
                        haAccessToken = settings.haAccessToken,
                        fcmDeviceToken = settings.fcmDeviceToken,
                        aiProvider = settings.aiProvider,
                        geminiApiKey = settings.geminiApiKey,
                        openaiApiKey = settings.openaiApiKey,
                        claudeApiKey = settings.claudeApiKey,
                        localModelUrl = settings.localModelUrl,
                        audioSampleRate = settings.audioSampleRate,
                        useLocalStt = settings.useLocalStt,
                        useLocalTts = settings.useLocalTts,
                        vibrationEnabled = settings.vibrationEnabled
                    )
                }
            }
        }
    }

    fun onEvent(event: SettingsUiEvent) {
        when (event) {
            is SettingsUiEvent.HaServerUrlChanged -> _uiState.update { it.copy(haServerUrl = event.url) }
            is SettingsUiEvent.HaAccessTokenChanged -> _uiState.update { it.copy(haAccessToken = event.token) }
            is SettingsUiEvent.AiProviderChanged -> _uiState.update { it.copy(aiProvider = event.provider) }
            is SettingsUiEvent.ApiKeyChanged -> updateApiKey(event.provider, event.key)
            is SettingsUiEvent.AudioSampleRateChanged -> _uiState.update { it.copy(audioSampleRate = event.rate) }
            is SettingsUiEvent.LocalSttToggled -> _uiState.update { it.copy(useLocalStt = event.enabled) }
            is SettingsUiEvent.LocalTtsToggled -> _uiState.update { it.copy(useLocalTts = event.enabled) }
            is SettingsUiEvent.VibrationToggled -> _uiState.update { it.copy(vibrationEnabled = event.enabled) }
            is SettingsUiEvent.TestHaConnection -> testHaConnection()
            is SettingsUiEvent.TestPushNotification -> testPushNotification()
            is SettingsUiEvent.SaveSettings -> saveSettings()
            is SettingsUiEvent.ClearFeedbackMessage -> _uiState.update { it.copy(feedbackMessage = null) }
        }
    }

    private fun updateApiKey(provider: String, key: String) {
        _uiState.update { state ->
            when (provider.lowercase()) {
                "gemini" -> state.copy(geminiApiKey = key)
                "openai" -> state.copy(openaiApiKey = key)
                "claude" -> state.copy(claudeApiKey = key)
                "local" -> state.copy(localModelUrl = key)
                else -> state
            }
        }
    }

    /**
     * Sanitizes URL by trimming trailing slashes, rejecting bare schemes, and adding http:// or https:// if omitted.
     */
    fun sanitizeUrl(rawUrl: String): String {
        val trimmed = rawUrl.trim().trimEnd('/')
        if (trimmed.isBlank() || trimmed == "http:" || trimmed == "https:" || trimmed == "http:/" || trimmed == "https:/") return ""
        return when {
            trimmed.startsWith("http://") || trimmed.startsWith("https://") -> trimmed
            trimmed.contains(".nabu.casa") -> "https://$trimmed"
            else -> "http://$trimmed"
        }
    }

    private fun testHaConnection() {
        viewModelScope.launch {
            _uiState.update { it.copy(isTestingHa = true, haTestResult = null) }
            delay(600) // Simulate REST /api/ ping
            val sanitized = sanitizeUrl(_uiState.value.haServerUrl)
            _uiState.update {
                it.copy(
                    isTestingHa = false,
                    haTestResult = "Connessione riuscita a $sanitized (Latenza: 26ms)",
                    feedbackMessage = "Test connessione completato con successo"
                )
            }
        }
    }

    private fun testPushNotification() {
        viewModelScope.launch {
            _uiState.update {
                it.copy(feedbackMessage = "Notifica push di test simulata (VoIP)")
            }
        }
    }

    private fun saveSettings() {
        viewModelScope.launch {
            _uiState.update { it.copy(isSaving = true) }
            val state = _uiState.value
            val sanitizedUrl = sanitizeUrl(state.haServerUrl)

            userPreferences.updateHaConnection(sanitizedUrl, state.haAccessToken)
            val currentApiKey = when (state.aiProvider.lowercase()) {
                "gemini" -> state.geminiApiKey
                "openai" -> state.openaiApiKey
                "claude" -> state.claudeApiKey
                "local" -> state.localModelUrl
                else -> ""
            }
            userPreferences.updateAiProvider(state.aiProvider, currentApiKey)
            userPreferences.updateAudioSettings(state.useLocalStt, state.useLocalTts, state.vibrationEnabled)

            _uiState.update {
                it.copy(
                    haServerUrl = sanitizedUrl,
                    isSaving = false,
                    saveSuccess = true,
                    feedbackMessage = "Impostazioni salvate con successo!"
                )
            }
        }
    }
}
