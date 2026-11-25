package com.dario.hacall.ui

import com.dario.hacall.data.preferences.SecureStoreUnavailableException
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.data.preferences.UserSettings
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.BackendException
import com.dario.hacall.network.VoiceProfileDto
import com.dario.hacall.network.VoiceProfilesDto
import java.io.IOException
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
    private val prefs = mockk<UserPreferences>(relaxed = true)
    private val unpairedApi = mockk<BackendApi>(relaxed = true)
    private val pairedApi = mockk<BackendApi>(relaxed = true)
    private var storedKey: String? = null

    private fun vm(fcm: String? = "fcm-token") = SettingsViewModel(
        prefs,
        apiFactory = { _, key -> if (key == null) unpairedApi else pairedApi },
        fcmToken = { fcm },
        deviceName = "Test",
        io = testDispatcher
    )

    @Before
    fun setup() {
        Dispatchers.setMain(testDispatcher)
        every { prefs.userSettingsFlow } returns flowOf(UserSettings(backendUrl = "https://call.casadario.ovh"))
        every { prefs.deviceKey } answers { storedKey }
        every { prefs.deviceKey = any() } answers { storedKey = firstArg() }
        coEvery { pairedApi.voiceProfiles() } returns
            VoiceProfilesDto(listOf(VoiceProfileDto("a", "openai", "m", "v")), "a")
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun testUrlSanitizationLogic() {
        val viewModel = vm()

        assertThat(viewModel.sanitizeUrl("192.168.1.100:8123")).isEqualTo("https://192.168.1.100:8123")
        assertThat(viewModel.sanitizeUrl("192.168.1.100:8123/")).isEqualTo("https://192.168.1.100:8123")
        assertThat(viewModel.sanitizeUrl("http://192.168.1.100:8123/")).isEqualTo("http://192.168.1.100:8123")
        assertThat(viewModel.sanitizeUrl("dario.nabu.casa")).isEqualTo("https://dario.nabu.casa")
        assertThat(viewModel.sanitizeUrl("dario.nabu.casa/")).isEqualTo("https://dario.nabu.casa")
        assertThat(viewModel.sanitizeUrl("https://ha.mydomain.com:8123")).isEqualTo("https://ha.mydomain.com:8123")
        assertThat(viewModel.sanitizeUrl("https://ha.mydomain.com:8123/")).isEqualTo("https://ha.mydomain.com:8123")
        assertThat(viewModel.sanitizeUrl("call.casadario.ovh")).isEqualTo("https://call.casadario.ovh")
        assertThat(viewModel.sanitizeUrl("http://localhost:8123")).isEqualTo("http://localhost:8123")
        assertThat(viewModel.sanitizeUrl("http://localhost:8123/")).isEqualTo("http://localhost:8123")
        assertThat(viewModel.sanitizeUrl("   ")).isEqualTo("")
        assertThat(viewModel.sanitizeUrl("http://")).isEqualTo("")
        assertThat(viewModel.sanitizeUrl("https://")).isEqualTo("")
        assertThat(viewModel.sanitizeUrl("http:/")).isEqualTo("")
        assertThat(viewModel.sanitizeUrl("https:/")).isEqualTo("")
    }

    @Test
    fun malformedUrlShowsUrlNonValido() = runTest {
        coEvery { unpairedApi.pair(any(), any()) } throws IllegalArgumentException("Expected URL scheme")
        val v = vm()
        v.onEvent(SettingsUiEvent.Pair)
        assertThat(v.uiState.value.feedbackMessage).isEqualTo("URL non valido")
    }

    @Test
    fun secureStoreFailureShowsItalianMessage() = runTest {
        coEvery { unpairedApi.pair(any(), any()) } returns "key1"
        every { prefs.deviceKey = any() } throws SecureStoreUnavailableException(IllegalStateException())
        val v = vm()
        v.onEvent(SettingsUiEvent.Pair)
        assertThat(v.uiState.value.feedbackMessage).isEqualTo("Archivio sicuro non disponibile, riprova")
        assertThat(v.uiState.value.paired).isFalse()
    }

    @Test
    fun pairSuccessStoresKeyAndSendsFcmToken() = runTest {
        coEvery { unpairedApi.pair("123456", "Test") } returns "key1"
        val v = vm()
        v.onEvent(SettingsUiEvent.PairingCodeChanged("123456"))
        v.onEvent(SettingsUiEvent.Pair)
        assertThat(storedKey).isEqualTo("key1")
        assertThat(v.uiState.value.paired).isTrue()
        coVerify { pairedApi.putFcmToken("fcm-token") }
        assertThat(v.uiState.value.voiceProfiles.map { it.name }).containsExactly("a")
    }

    @Test
    fun unavailableProfileNotSelectable() = runTest {
        coEvery { pairedApi.voiceProfiles() } returns VoiceProfilesDto(
            listOf(VoiceProfileDto("a", "openai", "m", "v"), VoiceProfileDto("b", "x", "m", "v", false, "Chiave mancante")), "a")
        storedKey = "key1"
        val v = vm()
        v.onEvent(SettingsUiEvent.VoiceProfileSelected("b"))
        coVerify(exactly = 0) { prefs.updateDefaultVoiceProfile("b") }
        assertThat(v.uiState.value.defaultVoiceProfile).isNotEqualTo("b")
        v.onEvent(SettingsUiEvent.VoiceProfileSelected("a"))
        coVerify { prefs.updateDefaultVoiceProfile("a") }
    }

    @Test
    fun pairErrorsAreItalian() = runTest {
        val v = vm()
        coEvery { unpairedApi.pair(any(), any()) } throws BackendException(401, "invalid_code")
        v.onEvent(SettingsUiEvent.Pair)
        assertThat(v.uiState.value.feedbackMessage).isEqualTo("Codice errato")
        assertThat(v.uiState.value.paired).isFalse()

        coEvery { unpairedApi.pair(any(), any()) } throws BackendException(429, "too_many_attempts")
        v.onEvent(SettingsUiEvent.Pair)
        assertThat(v.uiState.value.feedbackMessage).isEqualTo("Troppi tentativi, riprova tra 10 minuti")

        coEvery { unpairedApi.pair(any(), any()) } throws IOException("down")
        v.onEvent(SettingsUiEvent.Pair)
        assertThat(v.uiState.value.feedbackMessage).isEqualTo("Backend non raggiungibile")
    }

    @Test
    fun fcmFailureDoesNotBreakPairing() = runTest {
        coEvery { unpairedApi.pair(any(), any()) } returns "key1"
        val v = vm(fcm = null)
        v.onEvent(SettingsUiEvent.Pair)
        assertThat(v.uiState.value.paired).isTrue()
        coVerify(exactly = 0) { pairedApi.putFcmToken(any()) }
    }

    @Test
    fun testCallOnlyWhenPairedAndUsesProfile() = runTest {
        val v = vm()
        v.onEvent(SettingsUiEvent.TestCall)
        coVerify(exactly = 0) { pairedApi.testCall(any(), any()) }

        storedKey = "key1"
        val v2 = vm()
        assertThat(v2.uiState.value.paired).isTrue()
        v2.onEvent(SettingsUiEvent.VoiceProfileSelected("a"))
        coVerify { prefs.updateDefaultVoiceProfile("a") }
        coEvery { pairedApi.testCall(null, "a") } returns "c1"
        v2.onEvent(SettingsUiEvent.TestCall)
        coVerify { pairedApi.testCall(null, "a") }
    }

    @Test
    fun testCallErrorsAreItalian() = runTest {
        storedKey = "key1"
        val v = vm()
        coEvery { pairedApi.testCall(any(), any()) } throws BackendException(409, "busy")
        v.onEvent(SettingsUiEvent.TestCall)
        assertThat(v.uiState.value.feedbackMessage).contains("in corso")
        coEvery { pairedApi.testCall(any(), any()) } throws BackendException(409, "no_device")
        v.onEvent(SettingsUiEvent.TestCall)
        assertThat(v.uiState.value.feedbackMessage).contains("dispositivo")
        coEvery { pairedApi.testCall(any(), any()) } throws BackendException(503, "push_unavailable")
        v.onEvent(SettingsUiEvent.TestCall)
        assertThat(v.uiState.value.feedbackMessage).contains("push")
    }
}
