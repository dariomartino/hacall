package com.dario.hacall.ui

import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.data.preferences.UserSettings
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.BackendException
import com.dario.hacall.network.SentinelEntityDto
import com.dario.hacall.ui.sentinel.NO_AREA
import com.dario.hacall.ui.sentinel.SentinelEntitiesViewModel
import com.dario.hacall.ui.sentinel.groupByArea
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
class SentinelEntitiesViewModelTest {
    private val d = UnconfinedTestDispatcher()
    private val prefs = mockk<UserPreferences>(relaxed = true)
    private val api = mockk<BackendApi>(relaxed = true)
    private val factory: (String, String?) -> BackendApi = { _, _ -> api }

    private val door = SentinelEntityDto("binary_sensor.lavastoviglie", "Porta lavastoviglie", "Cucina", "binary_sensor", "door")
    private val window = SentinelEntityDto("binary_sensor.finestra", "Finestra", "Bagno", "binary_sensor", "window")
    private val orphan = SentinelEntityDto("binary_sensor.x", "Allarme", null, "binary_sensor")

    @Before fun setup() {
        Dispatchers.setMain(d)
        every { prefs.userSettingsFlow } returns flowOf(UserSettings(backendUrl = "https://x"))
        every { prefs.deviceKey } returns "k"
        coEvery { api.sentinelEntities() } returns listOf(door, window, orphan)
    }
    @After fun tearDown() = Dispatchers.resetMain()

    @Test fun groupsByAreaWithNoAreaLast() {
        val g = groupByArea(listOf(orphan, door, window), "")
        assertThat(g.map { it.first }).containsExactly("Bagno", "Cucina", NO_AREA).inOrder()
    }

    @Test fun searchMatchesNameEntityIdAndArea() {
        assertThat(groupByArea(listOf(door, window, orphan), "cucina").flatMap { it.second }).containsExactly(door)
        assertThat(groupByArea(listOf(door, window, orphan), "FINESTRA").flatMap { it.second }).containsExactly(window)
        assertThat(groupByArea(listOf(door, window, orphan), "binary_sensor.x").flatMap { it.second }).containsExactly(orphan)
    }

    @Test fun ignoreCallsApiAndUpdatesRow() {
        val vm = SentinelEntitiesViewModel(prefs, factory, d)
        vm.setIgnored(door.entityId, true)
        coVerify { api.setSentinelIgnored(door.entityId, true) }
        assertThat(vm.uiState.value.entities.first { it.entityId == door.entityId }.ignored).isTrue()
        assertThat(vm.uiState.value.error).isNull()
    }

    @Test fun ignoreFailureRollsBackAndReports() {
        coEvery { api.setSentinelIgnored(any(), any()) } throws BackendException(404, "unknown_entity")
        val vm = SentinelEntitiesViewModel(prefs, factory, d)
        vm.setIgnored(door.entityId, true)
        assertThat(vm.uiState.value.entities.first { it.entityId == door.entityId }.ignored).isFalse()
        assertThat(vm.uiState.value.error).isNotNull()
    }

    @Test fun loadErrorShown() {
        coEvery { api.sentinelEntities() } throws java.io.IOException()
        val vm = SentinelEntitiesViewModel(prefs, factory, d)
        assertThat(vm.uiState.value.loadError).isEqualTo("Backend non raggiungibile")
        assertThat(vm.uiState.value.loading).isFalse()
    }
}
