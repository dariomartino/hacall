package com.dario.hacall.ui.actions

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
import com.dario.hacall.data.local.entity.ActionEntity
import com.dario.hacall.ui.theme.AlarmoAmber
import com.dario.hacall.ui.theme.CallGreen
import com.dario.hacall.ui.theme.CallRed
import java.util.UUID

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ActionsScreen(
    viewModel: ActionsViewModel = viewModel()
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }
    var showAddActionDialog by remember { mutableStateOf(false) }

    LaunchedEffect(uiState.feedbackMessage) {
        uiState.feedbackMessage?.let { msg ->
            snackbarHostState.showSnackbar(msg)
            viewModel.onEvent(ActionsUiEvent.ClearFeedbackMessage)
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Catalogo Azioni HA", fontWeight = FontWeight.Bold) },
                actions = {
                    IconButton(onClick = { showAddActionDialog = true }) {
                        Icon(Icons.Default.Add, contentDescription = "Nuova Azione")
                    }
                }
            )
        },
        floatingActionButton = {
            FloatingActionButton(
                onClick = { showAddActionDialog = true },
                containerColor = MaterialTheme.colorScheme.secondary
            ) {
                Icon(Icons.Default.Add, contentDescription = "Nuova Azione")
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
                onValueChange = { viewModel.onEvent(ActionsUiEvent.SearchQueryChanged(it)) },
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 8.dp),
                placeholder = { Text("Cerca per nome, servizio o entità...") },
                leadingIcon = { Icon(Icons.Default.Search, contentDescription = null) },
                trailingIcon = {
                    if (uiState.searchQuery.isNotBlank()) {
                        IconButton(onClick = { viewModel.onEvent(ActionsUiEvent.SearchQueryChanged("")) }) {
                            Icon(Icons.Default.Clear, contentDescription = "Pulisci")
                        }
                    }
                },
                singleLine = true,
                shape = RoundedCornerShape(12.dp)
            )

            // Domain filter chips
            val domains = listOf("Tutti", "climate", "alarm_control_panel", "cover", "switch", "light", "notify")
            LazyRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.padding(bottom = 12.dp)
            ) {
                items(domains) { dom ->
                    val isSelected = if (dom == "Tutti") uiState.selectedDomainFilter == null
                    else uiState.selectedDomainFilter.equals(dom, ignoreCase = true)

                    FilterChip(
                        selected = isSelected,
                        onClick = {
                            viewModel.onEvent(
                                ActionsUiEvent.DomainFilterSelected(if (dom == "Tutti") null else dom)
                            )
                        },
                        label = { Text(dom) }
                    )
                }
            }

            // Actions List
            if (uiState.filteredActions.isEmpty()) {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(bottom = 64.dp),
                    contentAlignment = Alignment.Center
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(
                            imageVector = Icons.Default.Bolt,
                            contentDescription = null,
                            modifier = Modifier.size(64.dp),
                            tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f)
                        )
                        Spacer(modifier = Modifier.height(16.dp))
                        Text(
                            text = if (uiState.searchQuery.isNotBlank()) "Nessuna azione trovata"
                            else "Nessuna azione disponibile. Creane una con il tasto +",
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
                    items(uiState.filteredActions) { action ->
                        ActionCardItem(
                            action = action,
                            isFiring = uiState.firingActionId == action.id,
                            onTestFire = { viewModel.onEvent(ActionsUiEvent.TestFireAction(action)) },
                            onDelete = { viewModel.onEvent(ActionsUiEvent.DeleteAction(action)) }
                        )
                    }
                    item {
                        Spacer(modifier = Modifier.height(72.dp))
                    }
                }
            }
        }

        // Add Custom Action Dialog
        if (showAddActionDialog) {
            AddActionDialog(
                onDismiss = { showAddActionDialog = false },
                onAddAction = { action ->
                    viewModel.onEvent(ActionsUiEvent.AddAction(action))
                    showAddActionDialog = false
                }
            )
        }
    }
}

@Composable
fun ActionCardItem(
    action: ActionEntity,
    isFiring: Boolean,
    onTestFire: () -> Unit,
    onDelete: () -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = action.name,
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.Bold
                )
                Surface(
                    color = MaterialTheme.colorScheme.secondaryContainer,
                    shape = RoundedCornerShape(6.dp)
                ) {
                    Text(
                        text = action.domain.uppercase(),
                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSecondaryContainer,
                        fontWeight = FontWeight.Bold
                    )
                }
            }

            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = "Servizio: ${action.service}",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.primary,
                fontWeight = FontWeight.SemiBold
            )

            if (action.targetEntities.isNotEmpty()) {
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = "Target: ${action.targetEntities.joinToString(", ")}",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }

            Spacer(modifier = Modifier.height(8.dp))

            // Confirmation required badge
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    imageVector = if (action.requiresConfirmation) Icons.Default.Security else Icons.Default.FlashOn,
                    contentDescription = null,
                    modifier = Modifier.size(14.dp),
                    tint = if (action.requiresConfirmation) AlarmoAmber else CallGreen
                )
                Spacer(modifier = Modifier.width(4.dp))
                Text(
                    text = if (action.requiresConfirmation) "Richiede Conferma Verbale" else "Esecuzione Diretta Senza Conferma",
                    style = MaterialTheme.typography.labelSmall,
                    color = if (action.requiresConfirmation) AlarmoAmber else CallGreen
                )
            }

            Spacer(modifier = Modifier.height(12.dp))

            // Action Buttons
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.End,
                verticalAlignment = Alignment.CenterVertically
            ) {
                IconButton(onClick = onDelete) {
                    Icon(Icons.Default.Delete, contentDescription = "Elimina", tint = CallRed)
                }
                Spacer(modifier = Modifier.width(8.dp))
                Button(
                    onClick = onTestFire,
                    enabled = !isFiring,
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.primary)
                ) {
                    if (isFiring) {
                        CircularProgressIndicator(modifier = Modifier.size(16.dp), color = Color.White)
                    } else {
                        Icon(Icons.Default.PlayArrow, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(modifier = Modifier.width(4.dp))
                        Text("Test Esegui")
                    }
                }
            }
        }
    }
}

@Composable
fun AddActionDialog(
    onDismiss: () -> Unit,
    onAddAction: (ActionEntity) -> Unit
) {
    var name by remember { mutableStateOf("") }
    var domain by remember { mutableStateOf("climate") }
    var service by remember { mutableStateOf("climate.turn_off") }
    var targetEntity by remember { mutableStateOf("") }
    var requiresConfirmation by remember { mutableStateOf(true) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Nuova Azione Home Assistant") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    label = { Text("Nome Azione (es. Spegni Clima Cucina)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                OutlinedTextField(
                    value = domain,
                    onValueChange = { domain = it },
                    label = { Text("Dominio (es. climate, cover, switch)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                OutlinedTextField(
                    value = service,
                    onValueChange = { service = it },
                    label = { Text("Servizio (es. climate.turn_off)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                OutlinedTextField(
                    value = targetEntity,
                    onValueChange = { targetEntity = it },
                    label = { Text("Target Entity (es. climate.cucina_gree_ac)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Checkbox(
                        checked = requiresConfirmation,
                        onCheckedChange = { requiresConfirmation = it }
                    )
                    Text("Richiede conferma verbale durante la chiamata", style = MaterialTheme.typography.bodySmall)
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    if (name.isNotBlank() && service.isNotBlank()) {
                        val newAction = ActionEntity(
                            id = UUID.randomUUID().toString(),
                            name = name,
                            domain = domain,
                            service = service,
                            targetEntities = if (targetEntity.isNotBlank()) listOf(targetEntity) else emptyList(),
                            requiresConfirmation = requiresConfirmation
                        )
                        onAddAction(newAction)
                    }
                },
                enabled = name.isNotBlank() && service.isNotBlank()
            ) {
                Text("Aggiungi")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Annulla")
            }
        }
    )
}
