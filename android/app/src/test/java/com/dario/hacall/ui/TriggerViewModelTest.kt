package com.dario.hacall.ui

import com.dario.hacall.data.local.dao.ActionDao
import com.dario.hacall.data.local.dao.TriggerDao
import com.dario.hacall.data.local.entity.ActionEntity
import com.dario.hacall.data.local.entity.TriggerEntity
import com.dario.hacall.ui.triggers.TriggerViewModel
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
class TriggerViewModelTest {

    private val testDispatcher = UnconfinedTestDispatcher()
    private val mockTriggerDao = mockk<TriggerDao>(relaxed = true)
    private val mockActionDao = mockk<ActionDao>(relaxed = true)

    private val testTriggers = listOf(
        TriggerEntity(
            id = "t1",
            name = "Clima Acceso Fuori Casa",
            entityId = "climate.salotto_gree_ac",
            priority = "high",
            enabled = true
        ),
        TriggerEntity(
            id = "t2",
            name = "Allarme Non Inserito",
            entityId = "alarm_control_panel.alarmo_casa",
            priority = "critical",
            enabled = true
        ),
        TriggerEntity(
            id = "t3",
            name = "Irrigazione Mattina",
            entityId = "switch.giardino_irrigation",
            priority = "low",
            enabled = false
        )
    )

    private val testActions = listOf(
        ActionEntity(
            id = "a1",
            name = "Spegni Clima",
            domain = "climate",
            service = "climate.turn_off"
        )
    )

    @Before
    fun setup() {
        Dispatchers.setMain(testDispatcher)
        every { mockTriggerDao.getAllTriggers() } returns flowOf(testTriggers)
        every { mockActionDao.getAllActions() } returns flowOf(testActions)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun testSearchFiltering() = runTest {
        val viewModel = TriggerViewModel(mockTriggerDao, mockActionDao)

        assertThat(viewModel.listUiState.value.filteredTriggers).hasSize(3)

        viewModel.onSearchQueryChanged("Clima")
        assertThat(viewModel.listUiState.value.filteredTriggers).hasSize(1)
        assertThat(viewModel.listUiState.value.filteredTriggers[0].id).isEqualTo("t1")

        viewModel.onSearchQueryChanged("")
        assertThat(viewModel.listUiState.value.filteredTriggers).hasSize(3)
    }

    @Test
    fun testPriorityFiltering() = runTest {
        val viewModel = TriggerViewModel(mockTriggerDao, mockActionDao)

        viewModel.onPriorityFilterSelected("critical")
        assertThat(viewModel.listUiState.value.filteredTriggers).hasSize(1)
        assertThat(viewModel.listUiState.value.filteredTriggers[0].id).isEqualTo("t2")

        viewModel.onPriorityFilterSelected(null)
        assertThat(viewModel.listUiState.value.filteredTriggers).hasSize(3)
    }

    @Test
    fun testToggleTrigger() = runTest {
        val viewModel = TriggerViewModel(mockTriggerDao, mockActionDao)

        viewModel.onToggleTrigger("t1", false)
        advanceUntilIdle()
        coVerify { mockTriggerDao.setTriggerEnabled(eq("t1"), eq(false), any()) }
    }

    @Test
    fun testDeleteTrigger() = runTest {
        val viewModel = TriggerViewModel(mockTriggerDao, mockActionDao)

        viewModel.onDeleteTrigger("t3")
        advanceUntilIdle()
        coVerify { mockTriggerDao.deleteTriggerById("t3") }
    }

    @Test
    fun testWizardCompleteFiveStepProgressionAndSave() = runTest {
        val viewModel = TriggerViewModel(mockTriggerDao, mockActionDao)

        viewModel.initWizard()
        assertThat(viewModel.wizardUiState.value.currentStep).isEqualTo(1)

        // Step 1: Select Entity
        viewModel.updateSelectedEntity("climate.cucina_gree_ac")
        assertThat(viewModel.wizardUiState.value.isStepValid).isTrue()
        viewModel.nextStep()
        assertThat(viewModel.wizardUiState.value.currentStep).isEqualTo(2)

        // Step 2: Condition
        viewModel.updateCondition("state", "eq", "on")
        assertThat(viewModel.wizardUiState.value.isStepValid).isTrue()
        viewModel.nextStep()
        assertThat(viewModel.wizardUiState.value.currentStep).isEqualTo(3)

        // Step 3: Duration & Priority
        viewModel.updateDurationAndPriority(300, "critical", "22:00", "07:00")
        assertThat(viewModel.wizardUiState.value.isStepValid).isTrue()
        viewModel.nextStep()
        assertThat(viewModel.wizardUiState.value.currentStep).isEqualTo(4)

        // Step 4: Prompts & Tokens
        viewModel.updatePrompts("Clima Notte", "Spegni se acceso di notte", "System prompt", "User prompt template")
        viewModel.insertPromptToken("{entity}")
        assertThat(viewModel.wizardUiState.value.userPromptTemplate).contains("{entity}")
        assertThat(viewModel.wizardUiState.value.isStepValid).isTrue()
        viewModel.nextStep()
        assertThat(viewModel.wizardUiState.value.currentStep).isEqualTo(5)

        // Step 5: Allowed Actions
        viewModel.toggleActionSelection("a1")
        assertThat(viewModel.wizardUiState.value.selectedActionIds).contains("a1")

        // Save
        val slot = slot<TriggerEntity>()
        coEvery { mockTriggerDao.insertTrigger(capture(slot)) } just Runs

        viewModel.saveTrigger()

        assertThat(viewModel.wizardUiState.value.saveSuccess).isTrue()
        coVerify { mockTriggerDao.insertTrigger(any()) }
        assertThat(slot.captured.name).isEqualTo("Clima Notte")
        assertThat(slot.captured.entityId).isEqualTo("climate.cucina_gree_ac")
        assertThat(slot.captured.priority).isEqualTo("critical")
        assertThat(slot.captured.allowedActions).contains("a1")
    }
}
