package com.dario.hacall.ui

import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.data.preferences.UserSettings
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.BackendException
import com.dario.hacall.network.CallDto
import com.dario.hacall.ui.home.HomeViewModel
import com.google.common.truth.Truth.assertThat
import io.mockk.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Before
import org.junit.Test
import java.io.IOException

@OptIn(ExperimentalCoroutinesApi::class)
class HomeViewModelTest {
    private val d = UnconfinedTestDispatcher()
    private val prefs = mockk<UserPreferences>(relaxed = true)
    private val api = mockk<BackendApi>(relaxed = true)
    private var key: String? = "k"
    private var usedKey: String? = "unset"

    private var fcm: suspend () -> String? = { "fcm-t" }

    private fun vm() = HomeViewModel(prefs, { _, k -> usedKey = k; api }, d, fcmToken = { fcm() })
    private val call = CallDto(callId = "c1", status = "completed", createdAt = 1700000000.0)

    @Before fun setup() {
        Dispatchers.setMain(d)
        every { prefs.userSettingsFlow } returns flowOf(UserSettings(backendUrl = "https://x", defaultVoiceProfile = "v1"))
        every { prefs.deviceKey } answers { key }
        coEvery { api.health() } returns true
        coEvery { api.calls(1, 0) } returns listOf(call)
    }
    @After fun tearDown() = Dispatchers.resetMain()

    @Test fun showsPairedState() {
        val s = vm().uiState.value
        assertThat(s.paired).isTrue()
        assertThat(s.haConnected).isTrue()
        assertThat(s.lastCall).isEqualTo(call)
    }

    @Test fun unpairedSkipsCallsAndHealthIsUnauthenticated() {
        key = null
        val s = vm().uiState.value
        assertThat(s.paired).isFalse()
        assertThat(s.lastCall).isNull()
        assertThat(s.haConnected).isTrue()
        assertThat(usedKey).isNull()
        coVerify(exactly = 0) { api.calls(any(), any()) }
    }

    @Test fun healthFailureMeansNotConnected() {
        coEvery { api.health() } throws IOException("down")
        val s = vm().uiState.value
        assertThat(s.haConnected).isFalse()
        assertThat(s.lastCall).isEqualTo(call) // independent of health
    }

    @Test fun callsFailureKeepsHomeUsable() {
        coEvery { api.calls(1, 0) } throws BackendException(401, "unauthorized")
        val s = vm().uiState.value
        assertThat(s.lastCall).isNull()
        assertThat(s.haConnected).isTrue()
    }

    @Test fun testCallUsesDefaultVoiceProfileAndReportsOk() {
        val vm = vm()
        vm.testCall()
        coVerify { api.testCall(null, "v1") }
        assertThat(vm.uiState.value.message).isEqualTo("Chiamata di prova avviata")
        assertThat(vm.uiState.value.busy).isFalse()
    }

    @Test fun testCallBusyConflictShowsMessage() {
        coEvery { api.testCall(any(), any()) } throws BackendException(409, "busy")
        val vm = vm()
        vm.testCall()
        assertThat(vm.uiState.value.message).isEqualTo("Una chiamata è già in corso")
        vm.clearMessage()
        assertThat(vm.uiState.value.message).isNull()
    }

    @Test fun refreshResendsFcmTokenWhenPaired() {
        vm()
        coVerify(exactly = 1) { api.putFcmToken("fcm-t") }
    }

    @Test fun fcmTokenFailuresAreIgnored() {
        coEvery { api.putFcmToken(any()) } throws IOException("down")
        assertThat(vm().uiState.value.lastCall).isEqualTo(call)
        fcm = { throw IllegalStateException("no firebase") }
        assertThat(vm().uiState.value.lastCall).isEqualTo(call)
    }

    @Test fun unpairedDoesNotSendFcmToken() {
        key = null
        vm()
        coVerify(exactly = 0) { api.putFcmToken(any()) }
    }

    @Test fun staleVoiceProfileClearsDefaultAndExplains() {
        coEvery { api.testCall(any(), any()) } throws BackendException(422, "unknown_voice_profile")
        val vm = vm()
        vm.testCall()
        assertThat(vm.uiState.value.message).isEqualTo("Profilo voce non più disponibile, scegline un altro")
        coVerify { prefs.updateDefaultVoiceProfile("") }
    }
}
