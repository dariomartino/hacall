package com.dario.hacall.ui.history

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import java.text.DateFormat
import java.util.Date

/** Epoch seconds to the device's local date and time. */
fun formatTime(epochSeconds: Double): String =
    DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT).format(Date((epochSeconds * 1000).toLong()))

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CallHistoryScreen(
    viewModel: CallHistoryViewModel = viewModel(),
    onOpenCall: (String) -> Unit
) {
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    Scaffold(topBar = { TopAppBar(title = { Text("Storico", fontWeight = FontWeight.Bold) }) }) { padding ->
        LazyColumn(
            modifier = Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            if (state.requests.isNotEmpty()) {
                item { Text("Segnalazioni", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold) }
                items(state.requests, key = { "req-" + it.id }) { r ->
                    Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text(r.title.ifBlank { "Segnalazione" }, fontWeight = FontWeight.Bold)
                            Text(
                                listOf(r.level, r.status, r.outcome).filter { !it.isNullOrBlank() }.joinToString(" - "),
                                style = MaterialTheme.typography.bodySmall
                            )
                        }
                    }
                }
                item { Text("Chiamate", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold) }
            }
            items(state.calls, key = { it.callId }) { call ->
                Card(
                    modifier = Modifier.fillMaxWidth().clickable { onOpenCall(call.callId) },
                    shape = RoundedCornerShape(12.dp)
                ) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(call.title.ifBlank { "Chiamata" }, fontWeight = FontWeight.Bold)
                        Text(
                            "${statusLabel(call.status)} - ${formatTime(call.createdAt)}",
                            style = MaterialTheme.typography.bodySmall
                        )
                    }
                }
            }
            item {
                when {
                    state.loading -> Box(Modifier.fillMaxWidth().padding(16.dp), Alignment.Center) { CircularProgressIndicator() }
                    state.error != null -> Column(Modifier.fillMaxWidth().padding(16.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(state.error!!)
                        TextButton(onClick = viewModel::loadMore) { Text("Riprova") }
                    }
                    state.calls.isEmpty() -> Text("Nessuna chiamata", Modifier.padding(16.dp))
                    !state.endReached -> TextButton(onClick = viewModel::loadMore, modifier = Modifier.fillMaxWidth()) { Text("Carica altre") }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CallDetailScreen(
    callId: String,
    viewModel: CallDetailViewModel = viewModel(),
    onBack: () -> Unit
) {
    LaunchedEffect(callId) { viewModel.load(callId) }
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Dettaglio chiamata") },
                navigationIcon = {
                    IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Indietro") }
                }
            )
        }
    ) { padding ->
        val d = state.detail
        when {
            state.loading -> Box(Modifier.fillMaxSize().padding(padding), Alignment.Center) { CircularProgressIndicator() }
            d == null -> Column(Modifier.fillMaxSize().padding(padding).padding(16.dp)) {
                Text(state.error ?: "")
                TextButton(onClick = { viewModel.load(callId) }) { Text("Riprova") }
            }
            else -> LazyColumn(
                modifier = Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                item {
                    Text(d.title.ifBlank { "Chiamata" }, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Text("${statusLabel(d.status)} - ${formatTime(d.createdAt)}", style = MaterialTheme.typography.bodySmall)
                }
                if (d.actions.isNotEmpty()) {
                    item { Text("Azioni", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold) }
                    items(d.actions) { a ->
                        Text("${a.service}${a.entityId?.let { " ($it)" } ?: ""}: ${a.status} ${a.message}".trim())
                    }
                }
                item { Text("Trascrizione", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold) }
                if (d.transcript.isEmpty()) item { Text("Nessuna trascrizione") }
                items(d.transcript) { line ->
                    Text(
                        (if (line.role == "user") "Tu: " else "Assistente: ") + line.text,
                        color = if (line.role == "user") MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
                    )
                }
            }
        }
    }
}
