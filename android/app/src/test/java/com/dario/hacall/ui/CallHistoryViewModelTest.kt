package com.dario.hacall.ui

import com.dario.hacall.data.local.dao.CallHistoryDao
import com.dario.hacall.data.local.entity.CallRecordEntity
import com.dario.hacall.ui.history.CallHistoryUiEvent
import com.dario.hacall.ui.history.CallHistoryViewModel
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
class CallHistoryViewModelTest {

    private val testDispatcher = UnconfinedTestDispatcher()
    private val mockCallHistoryDao = mockk<CallHistoryDao>(relaxed = true)

    private val testRecords = listOf(
        CallRecordEntity(
            callId = "c1",
            triggerTitle = "Clima Acceso Senza Presenza",
            durationSeconds = 64,
            status = "COMPLETED",
            aiProvider = "gemini"
        ),
        CallRecordEntity(
            callId = "c2",
            triggerTitle = "Allagamento Kumquat",
            durationSeconds = 0,
            status = "MISSED",
            aiProvider = "gemini"
        ),
        CallRecordEntity(
            callId = "c3",
            triggerTitle = "Movimento Notturno",
            durationSeconds = 15,
            status = "REJECTED",
            aiProvider = "openai"
        )
    )

    @Before
    fun setup() {
        Dispatchers.setMain(testDispatcher)
        every { mockCallHistoryDao.getAllCalls() } returns flowOf(testRecords)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun testInitialStateLoadsAllRecords() = runTest {
        val viewModel = CallHistoryViewModel(mockCallHistoryDao)

        assertThat(viewModel.uiState.value.calls).hasSize(3)
        assertThat(viewModel.uiState.value.filteredCalls).hasSize(3)
    }

    @Test
    fun testStatusFiltering() = runTest {
        val viewModel = CallHistoryViewModel(mockCallHistoryDao)

        viewModel.onEvent(CallHistoryUiEvent.StatusFilterSelected("COMPLETED"))
        assertThat(viewModel.uiState.value.filteredCalls).hasSize(1)
        assertThat(viewModel.uiState.value.filteredCalls[0].callId).isEqualTo("c1")

        viewModel.onEvent(CallHistoryUiEvent.StatusFilterSelected("MISSED"))
        assertThat(viewModel.uiState.value.filteredCalls).hasSize(1)
        assertThat(viewModel.uiState.value.filteredCalls[0].callId).isEqualTo("c2")

        viewModel.onEvent(CallHistoryUiEvent.StatusFilterSelected(null))
        assertThat(viewModel.uiState.value.filteredCalls).hasSize(3)
    }

    @Test
    fun testToggleCardExpanded() = runTest {
        val viewModel = CallHistoryViewModel(mockCallHistoryDao)

        assertThat(viewModel.uiState.value.expandedCallIds).doesNotContain("c1")

        viewModel.onEvent(CallHistoryUiEvent.ToggleCardExpanded("c1"))
        assertThat(viewModel.uiState.value.expandedCallIds).contains("c1")

        viewModel.onEvent(CallHistoryUiEvent.ToggleCardExpanded("c1"))
        assertThat(viewModel.uiState.value.expandedCallIds).doesNotContain("c1")
    }

    @Test
    fun testDeleteCallRecord() = runTest {
        val viewModel = CallHistoryViewModel(mockCallHistoryDao)

        viewModel.onEvent(CallHistoryUiEvent.DeleteCallRecord("c2"))

        coVerify { mockCallHistoryDao.deleteCall("c2") }
        assertThat(viewModel.uiState.value.feedbackMessage).contains("rimossa")
    }

    @Test
    fun testClearAllHistory() = runTest {
        val viewModel = CallHistoryViewModel(mockCallHistoryDao)

        viewModel.onEvent(CallHistoryUiEvent.ClearAllHistory)

        coVerify { mockCallHistoryDao.clearHistory() }
        assertThat(viewModel.uiState.value.expandedCallIds).isEmpty()
        assertThat(viewModel.uiState.value.feedbackMessage).contains("cancellata")
    }
}
