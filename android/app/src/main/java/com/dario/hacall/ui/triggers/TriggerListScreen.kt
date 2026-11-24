package com.dario.hacall.ui.triggers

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
import com.dario.hacall.data.local.entity.TriggerEntity
import com.dario.hacall.ui.theme.AlarmoAmber
import com.dario.hacall.ui.theme.CallGreen
import com.dario.hacall.ui.theme.CallRed

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TriggerListScreen(
    viewModel: TriggerViewModel = viewModel(),
    onNavigateToWizard: (String?) -> Unit
) {
    val uiState by viewModel.listUiState.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }
    var triggerToDelete by remember { mutableStateOf<TriggerEntity?>(null) }

    LaunchedEffect(uiState.feedbackMessage) {
        uiState.feedbackMessage?.let { msg ->
            snackbarHostState.showSnackbar(msg)
            viewModel.clearListFeedback()
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Regole Trigger AI", fontWeight = FontWeight.Bold) },
                actions = {
                    IconButton(onClick = { onNavigateToWizard(null) }) {
                        Icon(Icons.Default.Add, contentDescription = "Nuovo Trigger")
                    }
                }
            )
        },
        floatingActionButton = {
            FloatingActionButton(
                onClick = { onNavigateToWizard(null) },
                containerColor = MaterialTheme.colorScheme.primary
            ) {
                Icon(Icons.Default.Add, contentDescription = "Aggiungi Trigger")
            }
        },
        snackbarHost = { SnackbarHost(snackbarHostState) }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(horizontal = 16.dp)
        ) {
            // Search Bar
            OutlinedTextField(
                value = uiState.searchQuery,
                onValueChange = { viewModel.onSearchQueryChanged(it) },
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 8.dp),
                placeholder = { Text("Cerca entità, nome o prompt...") },
                leadingIcon = { Icon(Icons.Default.Search, contentDescription = null) },
                trailingIcon = {
                    if (uiState.searchQuery.isNotBlank()) {
                        IconButton(onClick = { viewModel.onSearchQueryChanged("") }) {
                            Icon(Icons.Default.Clear, contentDescription = "Pulisci")
                        }
                    }
                },
                singleLine = true,
                shape = RoundedCornerShape(12.dp)
            )

            // Priority Filter Chips
            val priorityFilters = listOf("All", "Critical", "High", "Medium", "Low")
            LazyRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.padding(bottom = 12.dp)
            ) {
                items(priorityFilters) { p ->
                    val isSelected = if (p == "All") uiState.selectedPriorityFilter == null
                    else uiState.selectedPriorityFilter.equals(p, ignoreCase = true)

                    FilterChip(
                        selected = isSelected,
                        onClick = {
                            viewModel.onPriorityFilterSelected(if (p == "All") null else p.lowercase())
                        },
                        label = { Text(p) }
                    )
                }
            }

            // Triggers List
            if (uiState.filteredTriggers.isEmpty()) {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(bottom = 64.dp),
                    contentAlignment = Alignment.Center
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(
                            imageVector = Icons.Default.NotificationsOff,
                            contentDescription = null,
                            modifier = Modifier.size(64.dp),
                            tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f)
                        )
                        Spacer(modifier = Modifier.height(16.dp))
                        Text(
                            text = if (uiState.searchQuery.isNotBlank()) "Nessun trigger corrispondente alla ricerca"
                            else "Nessun trigger configurato",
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
                    items(uiState.filteredTriggers) { trigger ->
                        TriggerCardItem(
                            trigger = trigger,
                            onToggle = { enabled -> viewModel.onToggleTrigger(trigger.id, enabled) },
                            onEdit = { onNavigateToWizard(trigger.id) },
                            onDelete = { triggerToDelete = trigger },
                            onTest = { viewModel.onTestTrigger(trigger.id) }
                        )
                    }
                    item {
                        Spacer(modifier = Modifier.height(72.dp))
                    }
                }
            }
        }

        // Delete Confirmation Dialog
        triggerToDelete?.let { trigger ->
            AlertDialog(
                onDismissRequest = { triggerToDelete = null },
                title = { Text("Eliminare Trigger?") },
                text = { Text("Vuoi davvero eliminare la regola '${trigger.name}'? L'azione non è reversibile.") },
                confirmButton = {
                    TextButton(
                        onClick = {
                            viewModel.onDeleteTrigger(trigger.id)
                            triggerToDelete = null
                        }
                    ) {
                        Text("Elimina", color = CallRed)
                    }
                },
                dismissButton = {
                    TextButton(onClick = { triggerToDelete = null }) {
                        Text("Annulla")
                    }
                }
            )
        }
    }
}

@Composable
fun TriggerCardItem(
    trigger: TriggerEntity,
    onToggle: (Boolean) -> Unit,
    onEdit: () -> Unit,
    onDelete: () -> Unit,
    onTest: () -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            // Header: Name & Switch
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = trigger.name,
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold
                    )
                    if (trigger.description.isNotBlank()) {
                        Text(
                            text = trigger.description,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                }
                Switch(
                    checked = trigger.enabled,
                    onCheckedChange = onToggle
                )
            }

            Spacer(modifier = Modifier.height(8.dp))

            // Entity badge & Condition badge
            Row(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                SuggestionChip(
                    onClick = {},
                    label = { Text(trigger.entityId, fontSize = 11.sp) },
                    icon = { Icon(Icons.Default.Dns, contentDescription = null, modifier = Modifier.size(14.dp)) }
                )

                val priorityColor = when (trigger.priority.lowercase()) {
                    "critical" -> CallRed
                    "high" -> AlarmoAmber
                    else -> MaterialTheme.colorScheme.primary
                }
                Surface(
                    color = priorityColor.copy(alpha = 0.15f),
                    shape = RoundedCornerShape(6.dp)
                ) {
                    Text(
                        text = trigger.priority.uppercase(),
                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                        style = MaterialTheme.typography.labelSmall,
                        fontWeight = FontWeight.Bold,
                        color = priorityColor
                    )
                }
            }

            Spacer(modifier = Modifier.height(4.dp))

            // Condition logic summary
            val durationText = if (trigger.forSeconds > 0) " per ${trigger.forSeconds}s" else ""
            Text(
                text = "Condizione: ${trigger.operator} '${trigger.conditionValue}'$durationText",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )

            Spacer(modifier = Modifier.height(12.dp))

            // Action Buttons Row
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.End,
                verticalAlignment = Alignment.CenterVertically
            ) {
                TextButton(onClick = onTest) {
                    Icon(Icons.Default.PlayArrow, contentDescription = null, modifier = Modifier.size(16.dp))
                    Spacer(modifier = Modifier.width(4.dp))
                    Text("Test Chiamata")
                }
                IconButton(onClick = onEdit) {
                    Icon(Icons.Default.Edit, contentDescription = "Modifica", tint = MaterialTheme.colorScheme.primary)
                }
                IconButton(onClick = onDelete) {
                    Icon(Icons.Default.Delete, contentDescription = "Elimina", tint = CallRed)
                }
            }
        }
    }
}
