package com.dario.hacall.ui.settings

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    viewModel: SettingsViewModel = viewModel(),
    onNavigateToPersonas: () -> Unit = {},
    onNavigateToSentinelEntities: () -> Unit = {}
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }

    LaunchedEffect(uiState.feedbackMessage) {
        uiState.feedbackMessage?.let { msg ->
            snackbarHostState.showSnackbar(msg)
            viewModel.onEvent(SettingsUiEvent.ClearFeedbackMessage)
        }
    }

    Scaffold(
        topBar = { TopAppBar(title = { Text("Impostazioni", fontWeight = FontWeight.Bold) }) },
        snackbarHost = { SnackbarHost(snackbarHostState) }
    ) { padding ->
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            item { BackendCard(uiState, viewModel::onEvent) }
            item {
                OutlinedButton(onClick = onNavigateToPersonas, modifier = Modifier.fillMaxWidth()) { Text("Persone chiamante") }
            }
            if (uiState.paired) {
                item {
                    OutlinedButton(onClick = onNavigateToSentinelEntities, modifier = Modifier.fillMaxWidth()) {
                        Text("Sentinel: entità ignorate")
                    }
                }
                item { VoiceCard(uiState, viewModel::onEvent) }
            }
        }
    }
}

@Composable
private fun BackendCard(state: SettingsUiState, onEvent: (SettingsUiEvent) -> Unit) {
    Card(modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Backend", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            OutlinedTextField(
                value = state.backendUrl,
                onValueChange = { onEvent(SettingsUiEvent.BackendUrlChanged(it)) },
                label = { Text("URL del backend") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = state.pairingCode,
                onValueChange = { onEvent(SettingsUiEvent.PairingCodeChanged(it)) },
                label = { Text("Codice di associazione") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            Button(
                onClick = { onEvent(SettingsUiEvent.Pair) },
                enabled = !state.isBusy && state.pairingCode.isNotBlank(),
                modifier = Modifier.fillMaxWidth()
            ) { Text(if (state.paired) "Associa di nuovo" else "Associa") }
            if (state.paired) {
                Text("Dispositivo associato", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun VoiceCard(state: SettingsUiState, onEvent: (SettingsUiEvent) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Card(modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Voce", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            ExposedDropdownMenuBox(expanded = expanded, onExpandedChange = { expanded = !expanded }) {
                OutlinedTextField(
                    value = state.defaultVoiceProfile,
                    onValueChange = {},
                    readOnly = true,
                    label = { Text("Profilo voce") },
                    trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(expanded = expanded) },
                    modifier = Modifier.menuAnchor().fillMaxWidth()
                )
                ExposedDropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                    state.voiceProfiles.forEach { profile ->
                        val name = profile.name
                        DropdownMenuItem(
                            enabled = profile.available,
                            text = { Text(if (profile.available) name else "$name (${profile.error ?: "non disponibile"})") },
                            onClick = {
                                onEvent(SettingsUiEvent.VoiceProfileSelected(name))
                                expanded = false
                            }
                        )
                    }
                }
            }
            state.voiceProfiles.firstOrNull { it.name == state.defaultVoiceProfile && !it.available }?.let {
                Text(
                    "Profilo non disponibile: ${it.error ?: "non disponibile"}",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error
                )
            }
            OutlinedButton(
                onClick = { onEvent(SettingsUiEvent.TestCall) },
                enabled = !state.isBusy,
                modifier = Modifier.fillMaxWidth()
            ) { Text("Chiamata di prova") }
        }
    }
}
