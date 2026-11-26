package com.dario.hacall.ui.rules

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.dario.hacall.network.RuleDto

@OptIn(ExperimentalMaterial3Api::class, ExperimentalFoundationApi::class)
@Composable
fun RulesScreen(
    viewModel: RulesViewModel = viewModel(),
    justCreated: Boolean,
    onCreatedShown: () -> Unit,
    onNew: () -> Unit
) {
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }
    var toDelete by remember { mutableStateOf<RuleDto?>(null) }

    LaunchedEffect(justCreated) {
        if (justCreated) {
            viewModel.refresh()
            onCreatedShown()
            snackbar.showSnackbar("Regola creata")
        }
    }
    LaunchedEffect(state.error) { state.error?.let { snackbar.showSnackbar(it) } }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Regole", fontWeight = FontWeight.Bold) },
                actions = { TextButton(onClick = viewModel::refresh) { Text("Aggiorna") } }
            )
        },
        floatingActionButton = {
            FloatingActionButton(onClick = onNew) { Icon(Icons.Default.Add, contentDescription = "Nuova regola") }
        },
        snackbarHost = { SnackbarHost(snackbar) }
    ) { padding ->
        Column(Modifier.fillMaxSize().padding(padding)) {
            if (state.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
            LazyColumn(
                modifier = Modifier.fillMaxSize().padding(horizontal = 16.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                if (state.rules.isEmpty() && !state.loading) item { Text("Nessuna regola", Modifier.padding(16.dp)) }
                items(state.rules, key = { it.id }) { rule ->
                    Card(
                        modifier = Modifier.fillMaxWidth().combinedClickable(
                            onClick = { viewModel.showYaml(rule.id) },
                            onLongClick = { toDelete = rule }
                        ),
                        shape = RoundedCornerShape(12.dp)
                    ) {
                        Row(Modifier.padding(16.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text(rule.alias, fontWeight = FontWeight.Bold)
                                if (rule.description.isNotBlank()) Text(rule.description, style = MaterialTheme.typography.bodySmall)
                                Text(
                                    "Ultima attivazione: " + (rule.lastTriggered?.replace('T', ' ')?.take(16) ?: "mai"),
                                    style = MaterialTheme.typography.labelSmall
                                )
                            }
                            Switch(checked = rule.enabled, onCheckedChange = { viewModel.toggle(rule.id, it) })
                            IconButton(onClick = { toDelete = rule }) {
                                Icon(Icons.Default.Delete, contentDescription = "Elimina")
                            }
                        }
                    }
                }
            }
        }
    }

    toDelete?.let { r ->
        AlertDialog(
            onDismissRequest = { toDelete = null },
            title = { Text("Elimina regola") },
            text = { Text("Eliminare \"${r.alias}\"?") },
            confirmButton = { TextButton(onClick = { viewModel.delete(r.id); toDelete = null }) { Text("Elimina") } },
            dismissButton = { TextButton(onClick = { toDelete = null }) { Text("Annulla") } }
        )
    }
    state.yaml?.let { y ->
        AlertDialog(
            onDismissRequest = viewModel::dismissYaml,
            title = { Text("YAML") },
            text = {
                SelectionContainer {
                    Text(y, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.verticalScroll(rememberScrollState()))
                }
            },
            confirmButton = { TextButton(onClick = viewModel::dismissYaml) { Text("Chiudi") } }
        )
    }
}
