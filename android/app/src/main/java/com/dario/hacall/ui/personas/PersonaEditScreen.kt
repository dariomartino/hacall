package com.dario.hacall.ui.personas

import android.app.Activity
import android.content.Intent
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.dario.hacall.data.persona.MAX_NAME_LEN
import com.dario.hacall.data.persona.PersonaEntity
import com.dario.hacall.data.persona.TEMP_IMAGE_SUFFIX
import com.dario.hacall.network.VoiceProfileDto
import java.util.UUID

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PersonaEditScreen(viewModel: PersonasViewModel, personaId: String?, onBack: () -> Unit) {
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val existing = state.personas.firstOrNull { it.id == personaId }
    // Wait for the row to load when editing; new personas get a fresh id.
    if (personaId != null && existing == null) return
    val newId = remember { UUID.randomUUID().toString() }
    var draft by remember(existing?.id) {
        mutableStateOf(existing ?: PersonaEntity(newId, "", "", "informale"))
    }
    var defaultToggled by remember(existing?.id) { mutableStateOf(false) }
    // Discard an unsaved temp photo when leaving (cancel, or new persona never saved).
    val latest by rememberUpdatedState(draft)
    DisposableEffect(Unit) {
        onDispose { latest.imagePath?.takeIf { it.endsWith(TEMP_IMAGE_SUFFIX) }?.let { java.io.File(it).delete() } }
    }
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(state.message) {
        state.message?.let { snackbar.showSnackbar(it); viewModel.clearMessage() }
    }

    val photo = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) viewModel.saveImage(uri.toString(), draft.id) { path -> draft = draft.copy(imagePath = path) }
    }
    val ringtone = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        if (r.resultCode == Activity.RESULT_OK) {
            val uri: Uri? = if (Build.VERSION.SDK_INT >= 33) {
                r.data?.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI, Uri::class.java)
            } else {
                @Suppress("DEPRECATION") r.data?.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI)
            }
            draft = draft.copy(ringtoneUri = uri?.toString()) // null = silent/none: caller falls back to the system default
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(if (existing == null) "Nuova persona" else "Modifica persona", fontWeight = FontWeight.Bold) },
                navigationIcon = { IconButton(onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Indietro") } }
            )
        },
        snackbarHost = { SnackbarHost(snackbar) }
    ) { padding ->
        Column(
            Modifier.padding(padding).padding(16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                PersonaAvatar(draft.imagePath, 96.dp)
                OutlinedButton(onClick = {
                    photo.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                }) { Text("Scegli foto") }
            }
            OutlinedTextField(draft.name, { draft = draft.copy(name = it.take(MAX_NAME_LEN)) },
                label = { Text("Nome") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(draft.aiName, { draft = draft.copy(aiName = it.take(MAX_NAME_LEN)) },
                label = { Text("Nome dell'AI") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("informale", "formale").forEach { t ->
                    FilterChip(draft.tone == t, { draft = draft.copy(tone = t) }, label = { Text(t.replaceFirstChar { it.uppercase() }) })
                }
            }
            VoiceDropdown(draft.voiceProfile, state.voiceProfiles) { draft = draft.copy(voiceProfile = it) }
            OutlinedButton(onClick = {
                val i = Intent(RingtoneManager.ACTION_RINGTONE_PICKER).apply {
                    putExtra(RingtoneManager.EXTRA_RINGTONE_TYPE, RingtoneManager.TYPE_RINGTONE)
                    putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_DEFAULT, true)
                    putExtra(RingtoneManager.EXTRA_RINGTONE_EXISTING_URI, draft.ringtoneUri?.let(Uri::parse))
                }
                ringtone.launch(i)
            }, modifier = Modifier.fillMaxWidth()) {
                Text(if (draft.ringtoneUri == null) "Suoneria: predefinita di sistema" else "Suoneria: personalizzata")
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Vibrazione", Modifier.weight(1f))
                Switch(draft.vibrate, { draft = draft.copy(vibrate = it) })
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Persona predefinita", Modifier.weight(1f))
                Switch(draft.isDefault, { draft = draft.copy(isDefault = it); defaultToggled = true }, enabled = existing?.isDefault != true)
            }
            Button(onClick = { viewModel.save(draft.copy(isDefault = defaultToggled && draft.isDefault)) { onBack() } }, modifier = Modifier.fillMaxWidth()) { Text("Salva") }
            if (existing != null && !existing.isDefault) {
                OutlinedButton(onClick = { viewModel.delete(existing.id); onBack() }, modifier = Modifier.fillMaxWidth()) {
                    Text("Elimina")
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun VoiceDropdown(selected: String?, options: List<VoiceProfileDto>, onSelect: (String?) -> Unit) {
    var open by remember { mutableStateOf(false) }
    ExposedDropdownMenuBox(open, { open = !open }) {
        OutlinedTextField(
            value = selected ?: "Predefinito", onValueChange = {}, readOnly = true,
            label = { Text("Voce") },
            trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(open) },
            modifier = Modifier.menuAnchor().fillMaxWidth()
        )
        ExposedDropdownMenu(open, { open = false }) {
            DropdownMenuItem(text = { Text("Predefinito") }, onClick = { onSelect(null); open = false })
            options.forEach { p ->
                DropdownMenuItem(
                    enabled = p.available,
                    text = { Text(if (p.available) p.name else "${p.name} (${p.error ?: "non disponibile"})") },
                    onClick = { onSelect(p.name); open = false }
                )
            }
        }
    }
    options.firstOrNull { it.name == selected && !it.available }?.let {
        Text("Profilo non disponibile: ${it.error ?: "non disponibile"}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
    }
}
