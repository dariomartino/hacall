package com.dario.hacall.ui

import com.dario.hacall.data.local.dao.CallHistoryDao
import com.dario.hacall.data.local.entity.CallRecordEntity
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.network.models.ActionProposedMessage
import com.dario.hacall.network.models.TranscriptionMessage
import com.dario.hacall.service.CallState
import com.dario.hacall.ui.call.ActiveCallUiEvent
import com.dario.hacall.ui.call.ActiveCallViewModel
import com.google.common.truth.Truth.assertThat
import io.mockk.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

// Robolectric: answer/decline without a Telecom connection use the app context (fallback path).
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
@OptIn(ExperimentalCoroutinesApi::class)
class ActiveCallViewModelTest {

    private val testDispatcher = UnconfinedTestDispatcher()
    private val mockCallHistoryDao = mockk<CallHistoryDao>(relaxed = true)
    private val mockUserPreferences = mockk<UserPreferences>(relaxed = true)

    @Before
    fun setup() {
        Dispatchers.setMain(testDispatcher)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun testInitializeIncomingCallSetsRingingState() = runTest {
        val viewModel = ActiveCallViewModel(mockCallHistoryDao, mockUserPreferences)

        viewModel.initializeCall("call-123", isIncoming = true, title = "Allarme Finestra", prompt = "Finestra aperta")

        val state = viewModel.uiState.value
        assertThat(state.callId).isEqualTo("call-123")
        assertThat(state.callState).isEqualTo(CallState.RINGING)
        assertThat(state.title).isEqualTo("Allarme Finestra")
        assertThat(state.prompt).isEqualTo("Finestra aperta")
    }

    @Test
    fun testAnswerCallTransitionsToActive() = runTest {
        val viewModel = ActiveCallViewModel(mockCallHistoryDao, mockUserPreferences)
        viewModel.initializeCall("call-123", isIncoming = true)

        viewModel.onEvent(ActiveCallUiEvent.AnswerCall)

        assertThat(viewModel.uiState.value.callState).isEqualTo(CallState.ACTIVE)
        viewModel.onEvent(ActiveCallUiEvent.EndCall)
    }

    @Test
    fun testAnswerAndDeclineIgnoredUnlessRinging() = runTest {
        val viewModel = ActiveCallViewModel(mockCallHistoryDao, mockUserPreferences)
        viewModel.initializeCall("call-dbl", isIncoming = true)

        viewModel.onEvent(ActiveCallUiEvent.AnswerCall)
        viewModel.onEvent(ActiveCallUiEvent.DeclineCall)

        assertThat(viewModel.uiState.value.callState).isEqualTo(CallState.ACTIVE)
        coVerify(exactly = 0) { mockCallHistoryDao.insertCall(match { it.status == "REJECTED" }) }
        viewModel.onEvent(ActiveCallUiEvent.EndCall)
    }

    @Test
    fun testDeclineCallTransitionsToDisconnectedAndPersists() = runTest {
        val viewModel = ActiveCallViewModel(mockCallHistoryDao, mockUserPreferences)
        viewModel.initializeCall("call-123", isIncoming = true)

        viewModel.onEvent(ActiveCallUiEvent.DeclineCall)

        assertThat(viewModel.uiState.value.callState).isEqualTo(CallState.DISCONNECTED)
        coVerify { mockCallHistoryDao.insertCall(match { it.status == "REJECTED" }) }
    }

    @Test
    fun testEndCallTransitionsToDisconnectedAndPersistsCompleted() = runTest {
        val viewModel = ActiveCallViewModel(mockCallHistoryDao, mockUserPreferences)
        viewModel.initializeCall("call-123", isIncoming = false)

        viewModel.onEvent(ActiveCallUiEvent.EndCall)

        assertThat(viewModel.uiState.value.callState).isEqualTo(CallState.DISCONNECTED)
        coVerify { mockCallHistoryDao.insertCall(match { it.status == "COMPLETED" }) }
    }

    @Test
    fun testAudioControlsToggles() = runTest {
        val viewModel = ActiveCallViewModel(mockCallHistoryDao, mockUserPreferences)

        viewModel.onEvent(ActiveCallUiEvent.ToggleMute(true))
        assertThat(viewModel.uiState.value.isMuted).isTrue()

        viewModel.onEvent(ActiveCallUiEvent.ToggleMute(false))
        assertThat(viewModel.uiState.value.isMuted).isFalse()

        viewModel.onEvent(ActiveCallUiEvent.ToggleSpeakerphone(true))
        assertThat(viewModel.uiState.value.isSpeakerphoneOn).isTrue()
    }

    @Test
    fun testWaveformBarsUpdatedOnAmplitude() = runTest {
        val viewModel = ActiveCallViewModel(mockCallHistoryDao, mockUserPreferences)

        viewModel.onEvent(ActiveCallUiEvent.UpdateAmplitude(0.75f))

        val state = viewModel.uiState.value
        assertThat(state.currentRmsAmplitude).isEqualTo(0.75f)
        assertThat(state.waveformBars).hasLength(32)
        // Bars should not be all baseline when amplitude is high
        assertThat(state.waveformBars.any { it > 0.05f }).isTrue()
    }

    @Test
    fun testNaNAndInfiniteAmplitudeHandledSafely() = runTest {
        val viewModel = ActiveCallViewModel(mockCallHistoryDao, mockUserPreferences)

        viewModel.onEvent(ActiveCallUiEvent.UpdateAmplitude(Float.NaN))
        assertThat(viewModel.uiState.value.currentRmsAmplitude).isEqualTo(0.0f)
        assertThat(viewModel.uiState.value.waveformBars.all { !it.isNaN() }).isTrue()

        viewModel.onEvent(ActiveCallUiEvent.UpdateAmplitude(Float.POSITIVE_INFINITY))
        assertThat(viewModel.uiState.value.currentRmsAmplitude).isEqualTo(1.0f)
        assertThat(viewModel.uiState.value.waveformBars.all { !it.isNaN() }).isTrue()

        viewModel.onEvent(ActiveCallUiEvent.UpdateAmplitude(-5.0f))
        assertThat(viewModel.uiState.value.currentRmsAmplitude).isEqualTo(0.0f)
        assertThat(viewModel.uiState.value.waveformBars.all { !it.isNaN() }).isTrue()
    }

    @Test
    fun testStreamingTranscriptionFeed() = runTest {
        val viewModel = ActiveCallViewModel(mockCallHistoryDao, mockUserPreferences)

        // Partial user transcript
        viewModel.onEvent(
            ActiveCallUiEvent.ReceiveTranscription(
                TranscriptionMessage(sender = "user", text = "Voglio spegnere", isFinal = false)
            )
        )
        assertThat(viewModel.uiState.value.inProgressTranscript).isEqualTo("Voglio spegnere")
        assertThat(viewModel.uiState.value.transcriptions).isEmpty()

        // Final user transcript
        viewModel.onEvent(
            ActiveCallUiEvent.ReceiveTranscription(
                TranscriptionMessage(sender = "user", text = "Voglio spegnere il clima", isFinal = true)
            )
        )
        assertThat(viewModel.uiState.value.inProgressTranscript).isEmpty()
        assertThat(viewModel.uiState.value.transcriptions).hasSize(1)
        assertThat(viewModel.uiState.value.transcriptions[0].text).isEqualTo("Voglio spegnere il clima")
    }

    @Test
    fun testVerbalActionConfirmationFlow() = runTest {
        val viewModel = ActiveCallViewModel(mockCallHistoryDao, mockUserPreferences)

        val proposedAction = ActionProposedMessage(
            service = "climate.turn_off",
            targetEntity = "climate.salotto",
            description = "Spegni climatizzatore salotto"
        )

        viewModel.onEvent(ActiveCallUiEvent.ProposeAction(proposedAction))

        assertThat(viewModel.uiState.value.showActionConfirmationSheet).isTrue()
        assertThat(viewModel.uiState.value.proposedAction).isEqualTo(proposedAction)

        // Confirm action
        viewModel.onEvent(ActiveCallUiEvent.ConfirmProposedAction(approved = true))

        assertThat(viewModel.uiState.value.showActionConfirmationSheet).isFalse()
        assertThat(viewModel.uiState.value.proposedAction).isNull()
        // Assistant confirmation should be added to transcript
        assertThat(viewModel.uiState.value.transcriptions.any { it.text.contains("Eseguo l'azione") }).isTrue()
    }
}
