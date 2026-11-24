package com.dario.hacall.ui

import com.dario.hacall.data.persona.PersonaDao
import com.dario.hacall.data.persona.PersonaEntity
import com.dario.hacall.data.persona.PersonaRepository
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.data.preferences.UserSettings
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.PersonaDto
import com.dario.hacall.ui.personas.PersonasViewModel
import com.google.common.truth.Truth.assertThat
import io.mockk.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Before
import org.junit.Test
import java.io.IOException

class FakePersonaDao : PersonaDao {
    val rows = MutableStateFlow<List<PersonaEntity>>(emptyList())
    override fun observeAll() = rows
    override suspend fun getAll() = rows.value
    override suspend fun getById(id: String) = rows.value.firstOrNull { it.id == id }
    override suspend fun getDefault() = rows.value.firstOrNull { it.isDefault }
    override suspend fun count(): Int { kotlinx.coroutines.yield(); return rows.value.size }
    override suspend fun upsert(persona: PersonaEntity) {
        rows.value = rows.value.filter { it.id != persona.id } + persona
    }
    override suspend fun setOnlyDefault(id: String) {
        rows.value = rows.value.map { it.copy(isDefault = it.id == id) }
    }
    override suspend fun delete(id: String) { rows.value = rows.value.filter { it.id != id } }
}

@OptIn(ExperimentalCoroutinesApi::class)
class PersonasViewModelTest {
    private val d = UnconfinedTestDispatcher()
    private val dao = FakePersonaDao()
    private val repo = PersonaRepository(dao)
    private val prefs = mockk<UserPreferences>(relaxed = true)
    private val api = mockk<BackendApi>(relaxed = true)
    private var key: String? = "k"

    private fun vm() = PersonasViewModel(repo, prefs, { _, _ -> api }, { _, _ -> "/x.jpg" }, d)
    private fun p(id: String, name: String = id, default: Boolean = false) =
        PersonaEntity(id, name, name, "informale", isDefault = default)

    @Before fun setup() {
        Dispatchers.setMain(d)
        every { prefs.userSettingsFlow } returns flowOf(UserSettings(backendUrl = "https://x"))
        every { prefs.deviceKey } answers { key }
        coEvery { api.voiceProfiles() } returns mockk(relaxed = true)
    }
    @After fun tearDown() = Dispatchers.resetMain()

    @Test fun firstLaunchCreatesDefault() {
        val vm = vm()
        val list = vm.uiState.value.personas
        assertThat(list).hasSize(1)
        assertThat(list[0].name).isEqualTo("Casa")
        assertThat(list[0].aiName).isEqualTo("Casa")
        assertThat(list[0].tone).isEqualTo("informale")
        assertThat(list[0].isDefault).isTrue()
        assertThat(list[0].imagePath).isNull()
    }

    @Test fun settingDefaultUnsetsOthers() {
        val vm = vm()
        vm.save(p("a")); vm.save(p("b"))
        vm.setDefault("b")
        val defaults = dao.rows.value.filter { it.isDefault }
        assertThat(defaults.map { it.id }).containsExactly("b")
    }

    @Test fun saveSyncsWithoutImage() {
        val vm = vm()
        vm.save(p("a").copy(imagePath = "/img.jpg", ringtoneUri = "content://r", voiceProfile = "v"))
        val slot = slot<List<PersonaDto>>()
        coVerify { api.putPersonas(capture(slot)) }
        assertThat(slot.captured.map { it.id }).contains("a")
        assertThat(slot.captured.first { it.id == "a" }.voiceProfile).isEqualTo("v")
        assertThat(slot.captured.count { it.isDefault }).isEqualTo(1)
    }

    @Test fun syncSkippedWhenNotPaired() {
        key = null
        vm().save(p("a"))
        coVerify(exactly = 0) { api.putPersonas(any()) }
        assertThat(dao.rows.value.map { it.id }).contains("a")
    }

    @Test fun syncFailureKeepsDataAndShowsMessage() {
        coEvery { api.putPersonas(any()) } throws IOException("down")
        val vm = vm()
        vm.save(p("a"))
        assertThat(dao.rows.value.map { it.id }).contains("a")
        assertThat(vm.uiState.value.message).isEqualTo("Sincronizzazione persone non riuscita")
    }

    @Test fun unknownIdFallsBackToDefault() = runBlocking {
        val vm = vm()
        vm.save(p("a"))
        assertThat(repo.forCall("nope").name).isEqualTo("Casa")
        assertThat(repo.forCall(null).isDefault).isTrue()
        assertThat(repo.forCall("a").id).isEqualTo("a")
    }

    @Test fun forCallOnEmptyDbCreatesCasa() = runBlocking {
        assertThat(repo.forCall("x").name).isEqualTo("Casa")
    }

    @Test fun validationRejectsLongNameAndTooMany() {
        val vm = vm()
        vm.save(p("a", "x".repeat(61)))
        assertThat(dao.rows.value.map { it.id }).doesNotContain("a")
        assertThat(vm.uiState.value.message).contains("troppo lungo")
        repeat(25) { vm.save(p("n$it")) }
        assertThat(dao.rows.value.size).isEqualTo(20)
    }

    @Test fun cannotDeleteDefault() {
        val vm = vm()
        val def = vm.uiState.value.personas.first()
        vm.delete(def.id)
        assertThat(dao.rows.value).hasSize(1)
        vm.save(p("a")); vm.delete("a")
        assertThat(dao.rows.value.map { it.id }).doesNotContain("a")
    }

    @Test fun parallelForCallAndInitCreateOneDefault() = runBlocking(Dispatchers.Default) {
        val jobs = (1..30).map { async { repo.forCall(null); repo.ensureDefault() } }
        jobs.forEach { it.await() }
        assertThat(dao.rows.value).hasSize(1)
        assertThat(dao.rows.value.count { it.isDefault }).isEqualTo(1)
    }

    @Test fun forCallRepairsTwoDefaults() = runBlocking {
        dao.rows.value = listOf(p("a", default = true), p("b", default = true))
        val r = repo.forCall("nope")
        assertThat(dao.rows.value.count { it.isDefault }).isEqualTo(1)
        assertThat(dao.rows.value.first { it.isDefault }.id).isEqualTo(r.id)
    }

    @Test fun savePromotesTempImageOntoFinalFile() = runBlocking {
        val dir = java.nio.file.Files.createTempDirectory("pers").toFile()
        val tmp = java.io.File(dir, "a.tmp.jpg").apply { writeText("x") }
        repo.save(p("a").copy(imagePath = tmp.absolutePath))
        assertThat(tmp.exists()).isFalse()
        assertThat(dao.rows.value.first { it.id == "a" }.imagePath).isEqualTo(java.io.File(dir, "a.jpg").absolutePath)
        assertThat(java.io.File(dir, "a.jpg").exists()).isTrue()
    }
}
