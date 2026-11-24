package com.dario.hacall.ui.history

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.dario.hacall.data.local.entity.CallRecordEntity
import com.dario.hacall.network.models.TranscriptionMessage
import com.dario.hacall.ui.call.TranscriptBubble
import com.dario.hacall.ui.theme.AlarmoAmber
import com.dario.hacall.ui.theme.CallGreen
import com.dario.hacall.ui.theme.CallRed
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.json.Json
import java.text.SimpleDateFormat
import java.util.*

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CallHistoryScreen(
    viewModel: CallHistoryViewModel = viewModel()
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }
    var showClearHistoryDialog by remember { mutableStateOf(false) }

    LaunchedEffect(uiState.feedbackMessage) {
        uiState.feedbackMessage?.let { msg ->
            snackbarHostState.showSnackbar(msg)
            viewModel.onEvent(CallHistoryUiEvent.ClearFeedbackMessage)
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Storico Chiamate", fontWeight = FontWeight.Bold) },
                actions = {
                    if (uiState.calls.isNotEmpty()) {
                        IconButton(onClick = { showClearHistoryDialog = true }) {
                            Icon(Icons.Default.DeleteSweep, contentDescription = "Cancella Tutto")
                        }
                    }
                }
            )
        },
        snackbarHost = { SnackbarHost(snackbarHostState) }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(horizontal = 16.dp)
        ) {
            // Status Filter Chips
            val statusFilters = listOf(
                "Tutte" to null,
                "Completate" to "COMPLETED",
                "Perse" to "MISSED",
                "Rifiutate" to "REJECTED",
                "Fallite" to "FAILED"
            )

            LazyRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.padding(vertical = 12.dp)
            ) {
                items(statusFilters) { (label, status) ->
                    val isSelected = uiState.statusFilter == status
                    FilterChip(
                        selected = isSelected,
                        onClick = { viewModel.onEvent(CallHistoryUiEvent.StatusFilterSelected(status)) },
                        label = { Text(label) }
                    )
                }
            }

            // History List
            if (uiState.filteredCalls.isEmpty()) {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(bottom = 64.dp),
                    contentAlignment = Alignment.Center
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(
                            imageVector = Icons.Default.HistoryToggleOff,
                            contentDescription = null,
                            modifier = Modifier.size(64.dp),
                            tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f)
                        )
                        Spacer(modifier = Modifier.height(16.dp))
                        Text(
                            text = "Nessuna chiamata nello storico",
                            style = MaterialTheme.typography.bodyLarge,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }
            } else {
                LazyColumn(
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                    modifier = Modifier.fillMaxSize()
                ) {
                    items(uiState.filteredCalls) { call ->
                        val isExpanded = uiState.expandedCallIds.contains(call.callId)
                        CallHistoryCardItem(
                            call = call,
                            isExpanded = isExpanded,
                            onToggleExpand = { viewModel.onEvent(CallHistoryUiEvent.ToggleCardExpanded(call.callId)) },
                            onDelete = { viewModel.onEvent(CallHistoryUiEvent.DeleteCallRecord(call.callId)) }
                        )
                    }
                    item {
                        Spacer(modifier = Modifier.height(72.dp))
                    }
                }
            }
        }

        // Clear All Dialog
        if (showClearHistoryDialog) {
            AlertDialog(
                onDismissRequest = { showClearHistoryDialog = false },
                title = { Text("Cancellare tutto lo storico?") },
                text = { Text("Questa operazione eliminerà definitivamente tutte le registrazioni delle chiamate passate.") },
                confirmButton = {
                    TextButton(
                        onClick = {
                            viewModel.onEvent(CallHistoryUiEvent.ClearAllHistory)
                            showClearHistoryDialog = false
                        }
                    ) {
                        Text("Cancella Tutto", color = CallRed)
                    }
                },
                dismissButton = {
                    TextButton(onClick = { showClearHistoryDialog = false }) {
                        Text("Annulla")
                    }
                }
            )
        }
    }
}

@Composable
fun CallHistoryCardItem(
    call: CallRecordEntity,
    isExpanded: Boolean,
    onToggleExpand: () -> Unit,
    onDelete: () -> Unit
) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .clickable { onToggleExpand() },
        shape = RoundedCornerShape(12.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            // Header Row
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(
                        imageVector = when (call.status) {
                            "COMPLETED" -> Icons.Default.CallMade
                            "MISSED" -> Icons.Default.CallMissed
                            "REJECTED" -> Icons.Default.CallEnd
                            else -> Icons.Default.Phone
                        },
                        contentDescription = null,
                        tint = when (call.status) {
                            "COMPLETED" -> CallGreen
                            "MISSED" -> AlarmoAmber
                            else -> CallRed
                        },
                        modifier = Modifier.size(24.dp)
                    )
                    Spacer(modifier = Modifier.width(12.dp))
                    Column {
                        Text(
                            text = call.triggerTitle,
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.Bold
                        )
                        val dateFormatted = SimpleDateFormat("dd MMMM yyyy, HH:mm", Locale.getDefault()).format(Date(call.initiatedAt))
                        Text(
                            text = dateFormatted,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }

                Surface(
                    color = when (call.status) {
                        "COMPLETED" -> CallGreen.copy(alpha = 0.2f)
                        "MISSED" -> AlarmoAmber.copy(alpha = 0.2f)
                        else -> CallRed.copy(alpha = 0.2f)
                    },
                    shape = RoundedCornerShape(8.dp)
                ) {
                    Text(
                        text = call.status,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                        style = MaterialTheme.typography.labelSmall,
                        fontWeight = FontWeight.Bold,
                        color = when (call.status) {
                            "COMPLETED" -> CallGreen
                            "MISSED" -> AlarmoAmber
                            else -> CallRed
                        }
                    )
                }
            }

            Spacer(modifier = Modifier.height(8.dp))

            // Duration & AI provider
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                val minutes = call.durationSeconds / 60
                val seconds = call.durationSeconds % 60
                val durationFormatted = String.format("%02dm %02ds", minutes, seconds)
                Text(
                    text = "Durata: $durationFormatted • Provider: ${call.aiProvider.uppercase()}",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )

                IconButton(onClick = onDelete, modifier = Modifier.size(28.dp)) {
                    Icon(
                        Icons.Default.DeleteOutline,
                        contentDescription = "Elimina",
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.size(18.dp)
                    )
                }
            }

            // Expandable full transcript
            AnimatedVisibility(visible = isExpanded) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = 12.dp)
                ) {
                    Divider(modifier = Modifier.padding(vertical = 8.dp))
                    Text(
                        text = "Trascrizione Conversazione:",
                        style = MaterialTheme.typography.labelLarge,
                        fontWeight = FontWeight.Bold
                    )
                    Spacer(modifier = Modifier.height(8.dp))

                    val transcripts = remember(call.transcriptJson) {
                        try {
                            Json.decodeFromString<List<TranscriptionMessage>>(call.transcriptJson)
                        } catch (e: Exception) {
                            emptyList()
                        }
                    }

                    if (transcripts.isEmpty()) {
                        Text(
                            text = "Nessuna trascrizione registrata per questa chiamata.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    } else {
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            transcripts.forEach { msg ->
                                TranscriptBubble(message = msg)
                            }
                        }
                    }
                }
            }
        }
    }
}
