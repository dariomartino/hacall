package com.dario.hacall.ui

import com.dario.hacall.data.local.dao.CallHistoryDao
import com.dario.hacall.data.local.dao.TriggerDao
import com.dario.hacall.data.local.entity.CallRecordEntity
import com.dario.hacall.data.local.entity.TriggerEntity
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.data.preferences.UserSettings
import com.dario.hacall.ui.home.HomeUiEvent
import com.dario.hacall.ui.home.HomeViewModel
import com.google.common.truth.Truth.assertThat
import io.mockk.every
import io.mockk.mockk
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
class HomeViewModelTest {

    private val testDispatcher = UnconfinedTestDispatcher()
    private val mockTriggerDao = mockk<TriggerDao>(relaxed = true)
    private val mockCallHistoryDao = mockk<CallHistoryDao>(relaxed = true)
    private val mockUserPreferences = mockk<UserPreferences>(relaxed = true)

    private val testTriggers = listOf(
        TriggerEntity(
            id = "t1",
            name = "Clima Acceso",
            entityId = "climate.ac_salotto",
            enabled = true
        ),
        TriggerEntity(
            id = "t2",
            name = "Allarme Garage",
            entityId = "alarm_control_panel.alarmo_garage",
            enabled = false
        )
    )

    private val testCalls = listOf(
        CallRecordEntity(
            callId = "c1",
            triggerTitle = "Clima Spento",
            durationSeconds = 45,
            status = "COMPLETED"
        ),
        CallRecordEntity(
            callId = "c2",
            triggerTitle = "Allagamento Kumquat",
            durationSeconds = 12,
            status = "MISSED"
        )
    )

    private val testSettings = UserSettings(
        haServerUrl = "http://192.168.1.50:8123"
    )

    @Before
    fun setup() {
        Dispatchers.setMain(testDispatcher)
        every { mockTriggerDao.getAllTriggers() } returns flowOf(testTriggers)
        every { mockCallHistoryDao.getAllCalls() } returns flowOf(testCalls)
        every { mockUserPreferences.userSettingsFlow } returns flowOf(testSettings)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun testInitialStateReflectsDependencies() = runTest {
        val viewModel = HomeViewModel(mockTriggerDao, mockCallHistoryDao, mockUserPreferences)
        val state = viewModel.uiState.value

        assertThat(state.isHaConnected).isTrue()
        assertThat(state.haServerUrl).isEqualTo("http://192.168.1.50:8123")
        assertThat(state.activeTriggersCount).isEqualTo(1) // 1 enabled out of 2
        assertThat(state.recentCalls).hasSize(2)
        assertThat(state.alarmoState).isEqualTo("disarmed")
    }

    @Test
    fun testArmAlarmoHomeAndAway() = runTest {
        val viewModel = HomeViewModel(mockTriggerDao, mockCallHistoryDao, mockUserPreferences)

        viewModel.onEvent(HomeUiEvent.ArmAlarmo("home"))
        assertThat(viewModel.uiState.value.alarmoState).isEqualTo("armed_home")
        assertThat(viewModel.uiState.value.actionFeedbackMessage).contains("armed_home")

        viewModel.onEvent(HomeUiEvent.ArmAlarmo("away"))
        assertThat(viewModel.uiState.value.alarmoState).isEqualTo("armed_away")
    }

    @Test
    fun testDisarmAlarmo() = runTest {
        val viewModel = HomeViewModel(mockTriggerDao, mockCallHistoryDao, mockUserPreferences)
        viewModel.onEvent(HomeUiEvent.ArmAlarmo("away"))

        viewModel.onEvent(HomeUiEvent.DisarmAlarmo())
        assertThat(viewModel.uiState.value.alarmoState).isEqualTo("disarmed")
        assertThat(viewModel.uiState.value.actionFeedbackMessage).contains("disinserito")
    }

    @Test
    fun testExecuteQuickAction() = runTest {
        val viewModel = HomeViewModel(mockTriggerDao, mockCallHistoryDao, mockUserPreferences)

        viewModel.onEvent(HomeUiEvent.ExecuteQuickAction("turn_off_all_ac"))
        assertThat(viewModel.uiState.value.actionFeedbackMessage).contains("Gree spenti")

        viewModel.onEvent(HomeUiEvent.ExecuteQuickAction("close_all_shutters"))
        assertThat(viewModel.uiState.value.actionFeedbackMessage).contains("16 serrande")
    }

    @Test
    fun testRefreshStatus() = runTest {
        val viewModel = HomeViewModel(mockTriggerDao, mockCallHistoryDao, mockUserPreferences)

        viewModel.onEvent(HomeUiEvent.RefreshStatus)
        assertThat(viewModel.uiState.value.isHaConnected).isTrue()
        assertThat(viewModel.uiState.value.haLatencyMs).isNotNull()
    }
}
