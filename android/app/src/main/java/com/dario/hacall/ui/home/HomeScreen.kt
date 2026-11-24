package com.dario.hacall.ui.home

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.dario.hacall.data.local.entity.CallRecordEntity
import com.dario.hacall.ui.theme.AlarmoAmber
import com.dario.hacall.ui.theme.CallGreen
import com.dario.hacall.ui.theme.CallRed
import java.text.SimpleDateFormat
import java.util.*

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeScreen(
    viewModel: HomeViewModel = viewModel(),
    onNavigateToCall: (String) -> Unit,
    onNavigateToTriggers: () -> Unit,
    onNavigateToHistory: () -> Unit
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }

    LaunchedEffect(uiState.actionFeedbackMessage) {
        uiState.actionFeedbackMessage?.let { msg ->
            snackbarHostState.showSnackbar(msg)
            viewModel.onEvent(HomeUiEvent.ClearFeedbackMessage)
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = Icons.Default.PhoneInTalk,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.padding(end = 8.dp)
                        )
                        Text("HA Voice Call", fontWeight = FontWeight.Bold)
                    }
                },
                actions = {
                    IconButton(onClick = { viewModel.onEvent(HomeUiEvent.RefreshStatus) }) {
                        Icon(Icons.Default.Refresh, contentDescription = "Aggiorna")
                    }
                }
            )
        },
        floatingActionButton = {
            ExtendedFloatingActionButton(
                onClick = {
                    val manualCallId = UUID.randomUUID().toString()
                    onNavigateToCall(manualCallId)
                },
                icon = { Icon(Icons.Default.Phone, contentDescription = null) },
                text = { Text("Avvia Chiamata AI") },
                containerColor = CallGreen,
                contentColor = Color.White
            )
        },
        snackbarHost = { SnackbarHost(snackbarHostState) }
    ) { padding ->
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            // HA Connection & Latency Card
            item {
                HaConnectionCard(
                    isConnected = uiState.isHaConnected,
                    serverUrl = uiState.haServerUrl,
                    latencyMs = uiState.haLatencyMs,
                    onRefresh = { viewModel.onEvent(HomeUiEvent.RefreshStatus) }
                )
            }

            // Alarmo Quick Control Widget
            item {
                AlarmoWidget(
                    alarmoState = uiState.alarmoState,
                    isLoading = uiState.isAlarmoLoading,
                    onArmHome = { viewModel.onEvent(HomeUiEvent.ArmAlarmo("home")) },
                    onArmAway = { viewModel.onEvent(HomeUiEvent.ArmAlarmo("away")) },
                    onDisarm = { viewModel.onEvent(HomeUiEvent.DisarmAlarmo()) }
                )
            }

            // Quick Actions Grid (Dario's setup)
            item {
                QuickActionsCard(
                    onExecuteAction = { actionId ->
                        viewModel.onEvent(HomeUiEvent.ExecuteQuickAction(actionId))
                    }
                )
            }

            // Active Triggers Summary
            item {
                ActiveTriggersCard(
                    activeCount = uiState.activeTriggersCount,
                    onManageClick = onNavigateToTriggers
                )
            }

            // Recent Calls Header & List
            item {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "Ultime Chiamate",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold
                    )
                    TextButton(onClick = onNavigateToHistory) {
                        Text("Vedi tutte")
                    }
                }
            }

            if (uiState.recentCalls.isEmpty()) {
                item {
                    Card(
                        modifier = Modifier.fillMaxWidth(),
                        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
                    ) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(24.dp),
                            contentAlignment = Alignment.Center
                        ) {
                            Text(
                                "Nessuna chiamata recente",
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    }
                }
            } else {
                items(uiState.recentCalls) { call ->
                    RecentCallItem(call = call, onClick = onNavigateToHistory)
                }
            }

            item {
                Spacer(modifier = Modifier.height(72.dp))
            }
        }
    }
}

@Composable
fun HaConnectionCard(
    isConnected: Boolean,
    serverUrl: String,
    latencyMs: Long?,
    onRefresh: () -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = if (isConnected) MaterialTheme.colorScheme.primaryContainer
            else MaterialTheme.colorScheme.errorContainer
        )
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    modifier = Modifier
                        .size(14.dp)
                        .clip(CircleShape)
                        .background(if (isConnected) CallGreen else CallRed)
                )
                Spacer(modifier = Modifier.width(12.dp))
                Column {
                    Text(
                        text = if (isConnected) "Home Assistant Connesso" else "Disconnesso da HA",
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.Bold,
                        color = if (isConnected) MaterialTheme.colorScheme.onPrimaryContainer
                        else MaterialTheme.colorScheme.onErrorContainer
                    )
                    Text(
                        text = if (serverUrl.isNotBlank()) serverUrl else "Nessun URL impostato",
                        style = MaterialTheme.typography.bodySmall,
                        color = if (isConnected) MaterialTheme.colorScheme.onPrimaryContainer.copy(alpha = 0.8f)
                        else MaterialTheme.colorScheme.onErrorContainer.copy(alpha = 0.8f)
                    )
                }
            }
            if (latencyMs != null && isConnected) {
                SuggestionChip(
                    onClick = onRefresh,
                    label = { Text("${latencyMs}ms", fontSize = 11.sp) }
                )
            }
        }
    }
}

@Composable
fun AlarmoWidget(
    alarmoState: String,
    isLoading: Boolean,
    onArmHome: () -> Unit,
    onArmAway: () -> Unit,
    onDisarm: () -> Unit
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
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(
                        imageVector = Icons.Default.Shield,
                        contentDescription = null,
                        tint = when (alarmoState) {
                            "armed_home", "armed_away", "armed_night" -> CallGreen
                            "triggered" -> CallRed
                            else -> AlarmoAmber
                        }
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    Text(
                        "Alarmo Casa",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold
                    )
                }

                val statusBadgeColor = when (alarmoState) {
                    "armed_home", "armed_away", "armed_night" -> CallGreen
                    "triggered" -> CallRed
                    else -> MaterialTheme.colorScheme.outline
                }
                Surface(
                    color = statusBadgeColor.copy(alpha = 0.15f),
                    shape = RoundedCornerShape(16.dp)
                ) {
                    Text(
                        text = alarmoState.replace("_", " ").uppercase(),
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                        style = MaterialTheme.typography.labelSmall,
                        fontWeight = FontWeight.Bold,
                        color = statusBadgeColor
                    )
                }
            }

            Spacer(modifier = Modifier.height(12.dp))

            if (isLoading) {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            } else {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    if (alarmoState == "disarmed") {
                        Button(
                            onClick = onArmHome,
                            modifier = Modifier.weight(1f),
                            colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.secondary)
                        ) {
                            Text("Arma Notte", fontSize = 12.sp)
                        }
                        Button(
                            onClick = onArmAway,
                            modifier = Modifier.weight(1f),
                            colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.primary)
                        ) {
                            Text("Arma Fuori", fontSize = 12.sp)
                        }
                    } else {
                        OutlinedButton(
                            onClick = onDisarm,
                            modifier = Modifier.fillMaxWidth(),
                            colors = ButtonDefaults.outlinedButtonColors(contentColor = CallRed)
                        ) {
                            Icon(Icons.Default.LockOpen, contentDescription = null, modifier = Modifier.size(16.dp))
                            Spacer(modifier = Modifier.width(8.dp))
                            Text("Disinserisci Allarme")
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun QuickActionsCard(
    onExecuteAction: (String) -> Unit
) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(
                "Azioni Rapide",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold
            )
            Spacer(modifier = Modifier.height(12.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                QuickActionButton(
                    icon = Icons.Default.Air,
                    label = "Spegni Clima",
                    modifier = Modifier.weight(1f),
                    onClick = { onExecuteAction("turn_off_all_ac") }
                )
                QuickActionButton(
                    icon = Icons.Default.Window,
                    label = "Chiudi Tapparelle",
                    modifier = Modifier.weight(1f),
                    onClick = { onExecuteAction("close_all_shutters") }
                )
            }
            Spacer(modifier = Modifier.height(8.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                QuickActionButton(
                    icon = Icons.Default.WaterDrop,
                    label = "Stop Irrigazione",
                    modifier = Modifier.weight(1f),
                    onClick = { onExecuteAction("stop_irrigation") }
                )
                QuickActionButton(
                    icon = Icons.Default.Bedtime,
                    label = "Modalità Notte",
                    modifier = Modifier.weight(1f),
                    onClick = { onExecuteAction("arm_home_night") }
                )
            }
        }
    }
}

@Composable
fun QuickActionButton(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    label: String,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    FilledTonalButton(
        onClick = onClick,
        modifier = modifier,
        shape = RoundedCornerShape(8.dp),
        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 10.dp)
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center
        ) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(20.dp))
            Spacer(modifier = Modifier.height(4.dp))
            Text(label, fontSize = 11.sp, maxLines = 1)
        }
    }
}

@Composable
fun ActiveTriggersCard(
    activeCount: Int,
    onManageClick: () -> Unit
) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .clickable { onManageClick() }
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    imageVector = Icons.Default.NotificationsActive,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.primary
                )
                Spacer(modifier = Modifier.width(12.dp))
                Column {
                    Text(
                        "Trigger Domotici Attivi",
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.SemiBold
                    )
                    Text(
                        "$activeCount regole di chiamata abilitate",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
            Icon(Icons.Default.ChevronRight, contentDescription = "Gestisci")
        }
    }
}

@Composable
fun RecentCallItem(
    call: CallRecordEntity,
    onClick: () -> Unit
) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .clickable { onClick() },
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.6f))
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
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
                    modifier = Modifier.size(22.dp)
                )
                Spacer(modifier = Modifier.width(12.dp))
                Column {
                    Text(
                        text = call.triggerTitle,
                        style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.SemiBold
                    )
                    val dateStr = SimpleDateFormat("dd/MM HH:mm", Locale.getDefault()).format(Date(call.initiatedAt))
                    Text(
                        text = "$dateStr • ${call.durationSeconds}s",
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
                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                    style = MaterialTheme.typography.labelSmall,
                    color = when (call.status) {
                        "COMPLETED" -> CallGreen
                        "MISSED" -> AlarmoAmber
                        else -> CallRed
                    }
                )
            }
        }
    }
}
