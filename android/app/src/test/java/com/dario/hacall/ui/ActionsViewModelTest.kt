package com.dario.hacall.ui

import com.dario.hacall.data.local.dao.ActionDao
import com.dario.hacall.data.local.entity.ActionEntity
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.ui.actions.ActionsUiEvent
import com.dario.hacall.ui.actions.ActionsViewModel
import com.google.common.truth.Truth.assertThat
import io.mockk.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class ActionsViewModelTest {

    private val testDispatcher = UnconfinedTestDispatcher()
    private val mockActionDao = mockk<ActionDao>(relaxed = true)
    private val mockUserPreferences = mockk<UserPreferences>(relaxed = true)

    private val testActions = listOf(
        ActionEntity(
            id = "a1",
            name = "Spegni Clima Sala",
            domain = "climate",
            service = "climate.turn_off",
            targetEntities = listOf("climate.salotto_gree_ac"),
            requiresConfirmation = true
        ),
        ActionEntity(
            id = "a2",
            name = "Chiudi Tapparelle Cucina",
            domain = "cover",
            service = "cover.close_cover",
            targetEntities = listOf("cover.serranda_cucina"),
            requiresConfirmation = false
        ),
        ActionEntity(
            id = "a3",
            name = "Arma Allarme Fuori",
            domain = "alarm_control_panel",
            service = "alarm_control_panel.arm_away",
            targetEntities = listOf("alarm_control_panel.alarmo_casa"),
            requiresConfirmation = true
        )
    )

    @Before
    fun setup() {
        Dispatchers.setMain(testDispatcher)
        every { mockActionDao.getAllActions() } returns flowOf(testActions)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun testInitialStateLoadsActions() = runTest {
        val viewModel = ActionsViewModel(mockActionDao, mockUserPreferences)

        assertThat(viewModel.uiState.value.actions).hasSize(3)
        assertThat(viewModel.uiState.value.filteredActions).hasSize(3)
    }

    @Test
    fun testSearchFiltering() = runTest {
        val viewModel = ActionsViewModel(mockActionDao, mockUserPreferences)

        viewModel.onEvent(ActionsUiEvent.SearchQueryChanged("Clima"))
        assertThat(viewModel.uiState.value.filteredActions).hasSize(1)
        assertThat(viewModel.uiState.value.filteredActions[0].id).isEqualTo("a1")

        viewModel.onEvent(ActionsUiEvent.SearchQueryChanged(""))
        assertThat(viewModel.uiState.value.filteredActions).hasSize(3)
    }

    @Test
    fun testDomainFiltering() = runTest {
        val viewModel = ActionsViewModel(mockActionDao, mockUserPreferences)

        viewModel.onEvent(ActionsUiEvent.DomainFilterSelected("cover"))
        assertThat(viewModel.uiState.value.filteredActions).hasSize(1)
        assertThat(viewModel.uiState.value.filteredActions[0].id).isEqualTo("a2")

        viewModel.onEvent(ActionsUiEvent.DomainFilterSelected(null))
        assertThat(viewModel.uiState.value.filteredActions).hasSize(3)
    }

    @Test
    fun testTestFireAction() = runTest {
        val viewModel = ActionsViewModel(mockActionDao, mockUserPreferences)

        viewModel.onEvent(ActionsUiEvent.TestFireAction(testActions[0]))
        advanceUntilIdle()

        assertThat(viewModel.uiState.value.feedbackMessage).contains("eseguita con successo")
    }

    @Test
    fun testAddAction() = runTest {
        val viewModel = ActionsViewModel(mockActionDao, mockUserPreferences)

        val newAction = ActionEntity(
            id = "a4",
            name = "Accendi Luce Studio",
            domain = "light",
            service = "light.turn_on"
        )
        viewModel.onEvent(ActionsUiEvent.AddAction(newAction))

        coVerify { mockActionDao.insertAction(newAction) }
        assertThat(viewModel.uiState.value.feedbackMessage).contains("registrata")
    }

    @Test
    fun testDeleteAction() = runTest {
        val viewModel = ActionsViewModel(mockActionDao, mockUserPreferences)

        viewModel.onEvent(ActionsUiEvent.DeleteAction(testActions[1]))

        coVerify { mockActionDao.deleteAction(testActions[1]) }
        assertThat(viewModel.uiState.value.feedbackMessage).contains("rimossa")
    }
}
