package com.dario.hacall.ui.personas

import android.net.Uri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.persona.PersonaEntity
import com.dario.hacall.data.persona.PersonaRepository
import com.dario.hacall.data.persona.PersonaValidationException
import com.dario.hacall.data.persona.TEMP_IMAGE_SUFFIX
import com.dario.hacall.data.persona.savePersonaImage
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.network.BackendApi
import com.dario.hacall.network.VoiceProfileDto
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import java.io.File

data class PersonasUiState(
    val personas: List<PersonaEntity> = emptyList(),
    val voiceProfiles: List<VoiceProfileDto> = emptyList(),
    val message: String? = null
)

private val sharedClient by lazy { OkHttpClient() }

class PersonasViewModel(
    private val repo: PersonaRepository = HACallApp.personaRepository,
    private val prefs: UserPreferences = HACallApp.userPreferences,
    private val apiFactory: (String, String?) -> BackendApi = { url, key -> BackendApi(url, key, sharedClient) },
    /** (content uri, persona id) -> saved file path. */
    private val imageSaver: suspend (String, String) -> String = { uri, id ->
        val ctx = HACallApp.instance
        val f = File(File(ctx.filesDir, "personas"), "$id$TEMP_IMAGE_SUFFIX")
        savePersonaImage(ctx, Uri.parse(uri), f)
        f.absolutePath
    },
    private val io: CoroutineDispatcher = Dispatchers.IO
) : ViewModel() {

    private val _uiState = MutableStateFlow(PersonasUiState())
    val uiState: StateFlow<PersonasUiState> = _uiState.asStateFlow()

    init {
        viewModelScope.launch { repo.ensureDefault() }
        viewModelScope.launch { repo.observeAll().collect { l -> _uiState.update { it.copy(personas = l) } } }
        viewModelScope.launch {
            try {
                val key = withContext(io) { prefs.deviceKey } ?: return@launch
                val url = prefs.userSettingsFlow.first().backendUrl
                val profiles = apiFactory(url, key).voiceProfiles().profiles
                _uiState.update { it.copy(voiceProfiles = profiles) }
            } catch (e: Exception) {
                if (e is CancellationException) throw e // profiles are optional: editor falls back to "Predefinito"
            }
        }
    }

    fun clearMessage() = _uiState.update { it.copy(message = null) }

    /** Saves, then syncs; [onSaved] runs once the local save succeeded. */
    fun save(p: PersonaEntity, onSaved: () -> Unit = {}) = launchGuarded {
        repo.save(p)
        onSaved()
        sync()
    }

    fun setDefault(id: String) = launchGuarded {
        _uiState.value.personas.firstOrNull { it.id == id }?.let { repo.save(it.copy(isDefault = true)) }
        sync()
    }

    fun delete(id: String) = launchGuarded {
        repo.delete(id)
        sync()
    }

    fun saveImage(uri: String, id: String, onSaved: (String) -> Unit) = launchGuarded {
        onSaved(imageSaver(uri, id))
    }

    private fun launchGuarded(block: suspend () -> Unit) {
        viewModelScope.launch {
            try {
                block()
            } catch (e: PersonaValidationException) {
                _uiState.update { it.copy(message = e.message) }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                _uiState.update { it.copy(message = "Operazione non riuscita") }
            }
        }
    }

    private suspend fun sync() {
        try {
            val key = withContext(io) { prefs.deviceKey } ?: return
            val url = prefs.userSettingsFlow.first().backendUrl
            apiFactory(url, key).putPersonas(repo.toDtos())
        } catch (e: Exception) {
            if (e is CancellationException) throw e
            _uiState.update { it.copy(message = "Sincronizzazione persone non riuscita") }
        }
    }
}
