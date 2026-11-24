package com.dario.hacall.ui

import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.data.preferences.UserSettings
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.CallDetailDto
import com.dario.hacall.network.CallDto
import com.dario.hacall.network.TranscriptLineDto
import com.dario.hacall.ui.history.CallDetailViewModel
import com.dario.hacall.ui.history.CallHistoryViewModel
import com.dario.hacall.ui.history.statusLabel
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
class CallHistoryViewModelTest {
    private val d = UnconfinedTestDispatcher()
    private val prefs = mockk<UserPreferences>(relaxed = true)
    private val api = mockk<BackendApi>(relaxed = true)

    private fun c(i: Int) = CallDto(callId = "c$i", status = "completed")
    private fun vm() = CallHistoryViewModel(prefs, { _, _ -> api }, d)

    @Before fun setup() {
        Dispatchers.setMain(d)
        every { prefs.userSettingsFlow } returns flowOf(UserSettings(backendUrl = "https://x"))
        every { prefs.deviceKey } returns "k"
    }
    @After fun tearDown() = Dispatchers.resetMain()

    @Test fun historyLoadsFromBackend() {
        coEvery { api.calls(50, 0) } returns listOf(c(1), c(2))
        val s = vm().uiState.value
        assertThat(s.calls.map { it.callId }).containsExactly("c1", "c2").inOrder()
        assertThat(s.endReached).isTrue()
    }

    @Test fun pagesWithLimit50() {
        coEvery { api.calls(50, 0) } returns (1..50).map { c(it) }
        coEvery { api.calls(50, 50) } returns listOf(c(51))
        val vm = vm()
        assertThat(vm.uiState.value.endReached).isFalse()
        vm.loadMore()
        assertThat(vm.uiState.value.calls).hasSize(51)
        assertThat(vm.uiState.value.endReached).isTrue()
    }

    @Test fun errorShowsMessageAndRetryWorks() {
        coEvery { api.calls(50, 0) } throws IOException("down")
        val vm = vm()
        assertThat(vm.uiState.value.error).isNotNull()
        coEvery { api.calls(50, 0) } returns listOf(c(1))
        vm.refresh()
        assertThat(vm.uiState.value.error).isNull()
        assertThat(vm.uiState.value.calls).hasSize(1)
    }

    @Test fun detailLoadsTranscript() {
        val detail = CallDetailDto(callId = "c1", status = "completed", transcript = listOf(TranscriptLineDto("user", "ciao")))
        coEvery { api.call("c1") } returns detail
        val vm = CallDetailViewModel(prefs, { _, _ -> api }, d)
        vm.load("c1")
        assertThat(vm.uiState.value.detail).isEqualTo(detail)
    }

    @Test fun italianStatusLabels() {
        assertThat(statusLabel("completed")).isEqualTo("Completata")
        assertThat(statusLabel("no_answer")).isEqualTo("Senza risposta")
        assertThat(statusLabel("rejected")).isEqualTo("Rifiutata")
        assertThat(statusLabel("dropped")).isEqualTo("Interrotta")
        assertThat(statusLabel("failed")).isEqualTo("Fallita")
        assertThat(statusLabel("ringing")).isEqualTo("In corso")
        assertThat(statusLabel("active")).isEqualTo("In corso")
        assertThat(statusLabel("weird")).isEqualTo("weird")
    }
}
