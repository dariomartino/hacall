package com.dario.hacall.ui

import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.data.preferences.UserSettings
import com.dario.hacall.ui.settings.SettingsUiEvent
import com.dario.hacall.ui.settings.SettingsViewModel
import com.google.common.truth.Truth.assertThat
import io.mockk.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class SettingsViewModelTest {

    private val testDispatcher = UnconfinedTestDispatcher()
    private val mockUserPreferences = mockk<UserPreferences>(relaxed = true)

    private val initialSettings = UserSettings(
        haServerUrl = "http://homeassistant.local:8123",
        haAccessToken = "initial-token",
        aiProvider = "gemini",
        geminiApiKey = "initial-gemini-key",
        audioSampleRate = 16000,
        useLocalStt = false,
        useLocalTts = false,
        vibrationEnabled = true
    )

    @Before
    fun setup() {
        Dispatchers.setMain(testDispatcher)
        every { mockUserPreferences.userSettingsFlow } returns flowOf(initialSettings)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun testUrlSanitizationLogic() {
        val viewModel = SettingsViewModel(mockUserPreferences)

        assertThat(viewModel.sanitizeUrl("192.168.1.100:8123")).isEqualTo("http://192.168.1.100:8123")
        assertThat(viewModel.sanitizeUrl("192.168.1.100:8123/")).isEqualTo("http://192.168.1.100:8123")
        assertThat(viewModel.sanitizeUrl("http://192.168.1.100:8123/")).isEqualTo("http://192.168.1.100:8123")
        assertThat(viewModel.sanitizeUrl("dario.nabu.casa")).isEqualTo("https://dario.nabu.casa")
        assertThat(viewModel.sanitizeUrl("dario.nabu.casa/")).isEqualTo("https://dario.nabu.casa")
        assertThat(viewModel.sanitizeUrl("https://ha.mydomain.com:8123")).isEqualTo("https://ha.mydomain.com:8123")
        assertThat(viewModel.sanitizeUrl("https://ha.mydomain.com:8123/")).isEqualTo("https://ha.mydomain.com:8123")
        assertThat(viewModel.sanitizeUrl("http://localhost:8123")).isEqualTo("http://localhost:8123")
        assertThat(viewModel.sanitizeUrl("http://localhost:8123/")).isEqualTo("http://localhost:8123")
        assertThat(viewModel.sanitizeUrl("   ")).isEqualTo("")
        assertThat(viewModel.sanitizeUrl("http://")).isEqualTo("")
        assertThat(viewModel.sanitizeUrl("https://")).isEqualTo("")
        assertThat(viewModel.sanitizeUrl("http:/")).isEqualTo("")
        assertThat(viewModel.sanitizeUrl("https:/")).isEqualTo("")
    }

    @Test
    fun testAiProviderAndKeyChanges() = runTest {
        val viewModel = SettingsViewModel(mockUserPreferences)

        viewModel.onEvent(SettingsUiEvent.AiProviderChanged("openai"))
        assertThat(viewModel.uiState.value.aiProvider).isEqualTo("openai")

        viewModel.onEvent(SettingsUiEvent.ApiKeyChanged("openai", "sk-proj-test1234"))
        assertThat(viewModel.uiState.value.openaiApiKey).isEqualTo("sk-proj-test1234")

        viewModel.onEvent(SettingsUiEvent.AiProviderChanged("claude"))
        viewModel.onEvent(SettingsUiEvent.ApiKeyChanged("claude", "sk-ant-test5678"))
        assertThat(viewModel.uiState.value.claudeApiKey).isEqualTo("sk-ant-test5678")
    }

    @Test
    fun testAudioPreferencesChanges() = runTest {
        val viewModel = SettingsViewModel(mockUserPreferences)

        viewModel.onEvent(SettingsUiEvent.AudioSampleRateChanged(8000))
        assertThat(viewModel.uiState.value.audioSampleRate).isEqualTo(8000)

        viewModel.onEvent(SettingsUiEvent.LocalSttToggled(true))
        assertThat(viewModel.uiState.value.useLocalStt).isTrue()

        viewModel.onEvent(SettingsUiEvent.LocalTtsToggled(true))
        assertThat(viewModel.uiState.value.useLocalTts).isTrue()

        viewModel.onEvent(SettingsUiEvent.VibrationToggled(false))
        assertThat(viewModel.uiState.value.vibrationEnabled).isFalse()
    }

    @Test
    fun testSaveSettingsPersistsSanitizedUrlAndPreferences() = runTest {
        val viewModel = SettingsViewModel(mockUserPreferences)

        viewModel.onEvent(SettingsUiEvent.HaServerUrlChanged("192.168.1.200:8123"))
        viewModel.onEvent(SettingsUiEvent.HaAccessTokenChanged("new-secret-token"))
        viewModel.onEvent(SettingsUiEvent.AiProviderChanged("openai"))
        viewModel.onEvent(SettingsUiEvent.ApiKeyChanged("openai", "sk-openai-key"))
        viewModel.onEvent(SettingsUiEvent.LocalSttToggled(true))
        viewModel.onEvent(SettingsUiEvent.LocalTtsToggled(true))
        viewModel.onEvent(SettingsUiEvent.VibrationToggled(true))

        viewModel.onEvent(SettingsUiEvent.SaveSettings)

        coVerify {
            mockUserPreferences.updateHaConnection("http://192.168.1.200:8123", "new-secret-token")
            mockUserPreferences.updateAiProvider("openai", "sk-openai-key")
            mockUserPreferences.updateAudioSettings(useLocalStt = true, useLocalTts = true, vibration = true)
        }
        assertThat(viewModel.uiState.value.saveSuccess).isTrue()
        assertThat(viewModel.uiState.value.feedbackMessage).contains("salvate")
    }
}
