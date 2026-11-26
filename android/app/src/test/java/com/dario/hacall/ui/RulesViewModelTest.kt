package com.dario.hacall.ui

import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.data.preferences.UserSettings
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.BackendException
import com.dario.hacall.network.RuleDraftDto
import com.dario.hacall.network.RuleDto
import com.dario.hacall.ui.rules.NewRuleViewModel
import com.dario.hacall.ui.rules.RulesViewModel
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

@OptIn(ExperimentalCoroutinesApi::class)
class RulesViewModelTest {
    private val d = UnconfinedTestDispatcher()
    private val prefs = mockk<UserPreferences>(relaxed = true)
    private val api = mockk<BackendApi>(relaxed = true)
    private val factory: (String, String?) -> BackendApi = { _, _ -> api }

    @Before fun setup() {
        Dispatchers.setMain(d)
        every { prefs.userSettingsFlow } returns flowOf(UserSettings(backendUrl = "https://x"))
        every { prefs.deviceKey } returns "k"
        coEvery { api.rules() } returns emptyList()
    }
    @After fun tearDown() = Dispatchers.resetMain()

    private fun draft(id: String) = RuleDraftDto(id, "Ti chiamo", "Alias", "call", "alias: x")

    @Test fun newRuleGenerateShowsPreview() {
        coEvery { api.draftRule("testo", null) } returns draft("d1")
        val vm = NewRuleViewModel(prefs, factory, d)
        vm.generate("testo")
        assertThat(vm.uiState.value.draft?.draftId).isEqualTo("d1")
        assertThat(vm.uiState.value.loading).isFalse()
        assertThat(vm.uiState.value.error).isNull()
    }

    @Test fun newRuleRefineSendsPreviousDraftId() {
        coEvery { api.draftRule("a", null) } returns draft("d1")
        coEvery { api.draftRule("b", "d1") } returns draft("d2")
        val vm = NewRuleViewModel(prefs, factory, d)
        vm.generate("a")
        vm.generate("b")
        coVerify { api.draftRule("b", "d1") }
        assertThat(vm.uiState.value.draft?.draftId).isEqualTo("d2")
    }

    @Test fun newRuleErrorShowsMessage() {
        coEvery { api.draftRule(any(), any()) } throws BackendException(422, "Entità non trovata")
        val vm = NewRuleViewModel(prefs, factory, d)
        vm.generate("x")
        assertThat(vm.uiState.value.error).isEqualTo("Entità non trovata")
        coEvery { api.draftRule(any(), any()) } throws BackendException(503, "rules_llm_unavailable")
        vm.generate("x")
        assertThat(vm.uiState.value.error).contains("google_api_key")
    }

    @Test fun newRuleCreateSignalsDone() {
        coEvery { api.draftRule("a", null) } returns draft("d1")
        coEvery { api.createRule("d1") } returns RuleDto("r1")
        val vm = NewRuleViewModel(prefs, factory, d)
        vm.generate("a")
        vm.create()
        assertThat(vm.uiState.value.created).isTrue()
    }

    @Test fun rulesToggleCallsApi() {
        coEvery { api.rules() } returns listOf(RuleDto("r1", enabled = true))
        val vm = RulesViewModel(prefs, factory, d)
        vm.toggle("r1", false)
        coVerify { api.setRuleEnabled("r1", false) }
        assertThat(vm.uiState.value.rules.first().enabled).isFalse()
    }

    @Test fun rulesDeleteRemovesRow() {
        coEvery { api.rules() } returns listOf(RuleDto("r1"), RuleDto("r2"))
        val vm = RulesViewModel(prefs, factory, d)
        vm.delete("r1")
        coVerify { api.deleteRule("r1") }
        assertThat(vm.uiState.value.rules.map { it.id }).containsExactly("r2")
    }

    @Test fun rulesErrorClearedOnNextAction() {
        coEvery { api.deleteRule("r1") } throws BackendException(502, "ha_unavailable")
        val vm = RulesViewModel(prefs, factory, d)
        vm.delete("r1")
        assertThat(vm.uiState.value.error).isNotNull()
        vm.toggle("r1", false)
        assertThat(vm.uiState.value.error).isNull()
    }
}
