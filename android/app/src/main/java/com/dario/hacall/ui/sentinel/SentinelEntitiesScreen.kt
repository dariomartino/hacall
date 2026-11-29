package com.dario.hacall.ui.sentinel

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SentinelEntitiesScreen(
    viewModel: SentinelEntitiesViewModel = viewModel(),
    onBack: () -> Unit
) {
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }
    val groups = remember(state.entities, state.query) { groupByArea(state.entities, state.query) }

    LaunchedEffect(state.error) { state.error?.let { snackbar.showSnackbar(it) } }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Entità ignorate", fontWeight = FontWeight.Bold) },
                navigationIcon = {
                    IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Indietro") }
                },
                actions = { TextButton(onClick = viewModel::refresh) { Text("Aggiorna") } }
            )
        },
        snackbarHost = { SnackbarHost(snackbar) }
    ) { padding ->
        Column(Modifier.fillMaxSize().padding(padding)) {
            if (state.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
            LazyColumn(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
                item {
                    Text(
                        "Le entità spuntate non fanno più partire avvisi del Sentinel (ad esempio la porta della lavastoviglie).",
                        style = MaterialTheme.typography.bodyMedium,
                        modifier = Modifier.padding(vertical = 8.dp)
                    )
                    OutlinedTextField(
                        value = state.query,
                        onValueChange = viewModel::setQuery,
                        label = { Text("Cerca") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp)
                    )
                }
                state.loadError?.let { err ->
                    item {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(err, color = MaterialTheme.colorScheme.error)
                            OutlinedButton(onClick = viewModel::refresh) { Text("Riprova") }
                        }
                    }
                }
                if (groups.isEmpty() && !state.loading && state.loadError == null) {
                    item { Text("Nessuna entità", Modifier.padding(16.dp)) }
                }
                groups.forEach { (area, list) ->
                    item(key = "area:$area") {
                        Text(
                            area,
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.Bold,
                            color = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.padding(top = 16.dp, bottom = 4.dp)
                        )
                    }
                    items(list, key = { it.entityId }) { e ->
                        Row(
                            Modifier.fillMaxWidth()
                                .toggleable(value = e.ignored, role = Role.Checkbox) { viewModel.setIgnored(e.entityId, it) }
                                .padding(vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text(e.name.ifBlank { e.entityId })
                                Text(e.entityId, style = MaterialTheme.typography.labelSmall)
                            }
                            Text("ignora", style = MaterialTheme.typography.labelMedium)
                            Checkbox(checked = e.ignored, onCheckedChange = null)
                        }
                    }
                }
            }
        }
    }
}
