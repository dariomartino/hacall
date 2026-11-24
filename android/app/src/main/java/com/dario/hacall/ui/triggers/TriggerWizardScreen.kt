package com.dario.hacall.ui.triggers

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
import com.dario.hacall.ui.theme.CallGreen

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TriggerWizardScreen(
    triggerId: String? = null,
    viewModel: TriggerViewModel = viewModel(),
    onNavigateBack: () -> Unit
) {
    val uiState by viewModel.wizardUiState.collectAsStateWithLifecycle()

    LaunchedEffect(triggerId) {
        viewModel.initWizard(triggerId)
    }

    LaunchedEffect(uiState.saveSuccess) {
        if (uiState.saveSuccess) {
            viewModel.resetSaveSuccess()
            onNavigateBack()
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(
                            text = if (triggerId != null) "Modifica Trigger" else "Nuovo Trigger",
                            style = MaterialTheme.typography.titleMedium,
                            fontWeight = FontWeight.Bold
                        )
                        Text(
                            text = "Passo ${uiState.currentStep} di 5: ${getStepTitle(uiState.currentStep)}",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.primary
                        )
                    }
                },
                navigationIcon = {
                    IconButton(onClick = onNavigateBack) {
                        Icon(Icons.Default.ArrowBack, contentDescription = "Indietro")
                    }
                }
            )
        },
        bottomBar = {
            Surface(
                tonalElevation = 8.dp,
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(16.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    if (uiState.currentStep > 1) {
                        OutlinedButton(onClick = { viewModel.previousStep() }) {
                            Icon(Icons.Default.ChevronLeft, contentDescription = null)
                            Spacer(modifier = Modifier.width(4.dp))
                            Text("Indietro")
                        }
                    } else {
                        Spacer(modifier = Modifier.width(1.dp))
                    }

                    if (uiState.currentStep < 5) {
                        Button(
                            onClick = { viewModel.nextStep() },
                            enabled = uiState.isStepValid
                        ) {
                            Text("Avanti")
                            Spacer(modifier = Modifier.width(4.dp))
                            Icon(Icons.Default.ChevronRight, contentDescription = null)
                        }
                    } else {
                        Button(
                            onClick = { viewModel.saveTrigger() },
                            enabled = !uiState.isSaving,
                            colors = ButtonDefaults.buttonColors(containerColor = CallGreen)
                        ) {
                            if (uiState.isSaving) {
                                CircularProgressIndicator(modifier = Modifier.size(16.dp), color = Color.White)
                            } else {
                                Icon(Icons.Default.Check, contentDescription = null)
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("Salva Trigger")
                            }
                        }
                    }
                }
            }
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(horizontal = 16.dp)
        ) {
            // Step Progress Indicator
            LinearProgressIndicator(
                progress = { uiState.currentStep / 5.0f },
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 8.dp)
            )

            // Step Content
            when (uiState.currentStep) {
                1 -> Step1EntitySelection(uiState = uiState, onEntitySelected = { viewModel.updateSelectedEntity(it) })
                2 -> Step2Condition(
                    uiState = uiState,
                    onConditionChanged = { t, op, v -> viewModel.updateCondition(t, op, v) }
                )
                3 -> Step3DurationAndPriority(
                    uiState = uiState,
                    onChanged = { sec, prio, start, end -> viewModel.updateDurationAndPriority(sec, prio, start, end) }
                )
                4 -> Step4Prompts(
                    uiState = uiState,
                    onPromptChanged = { name, desc, sys, user -> viewModel.updatePrompts(name, desc, sys, user) },
                    onInsertToken = { viewModel.insertPromptToken(it) }
                )
                5 -> Step5ActionsAndReview(
                    uiState = uiState,
                    onToggleAction = { viewModel.toggleActionSelection(it) }
                )
            }
        }
    }
}

private fun getStepTitle(step: Int): String = when (step) {
    1 -> "Entità Home Assistant"
    2 -> "Condizione & Operatore"
    3 -> "Durata & Priorità"
    4 -> "Prompt & Template AI"
    5 -> "Azioni Consentite & Revisione"
    else -> ""
}

@Composable
fun Step1EntitySelection(
    uiState: TriggerWizardUiState,
    onEntitySelected: (String) -> Unit
) {
    LazyColumn(
        verticalArrangement = Arrangement.spacedBy(16.dp),
        modifier = Modifier.fillMaxSize()
    ) {
        item {
            Text(
                "Seleziona l'entità domotica da monitorare",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Bold
            )
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                "Inserisci l'entity_id esatto di Home Assistant o seleziona una delle entità preimpostate di Dario.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }

        item {
            OutlinedTextField(
                value = uiState.selectedEntityId,
                onValueChange = onEntitySelected,
                label = { Text("Entity ID (es. climate.salotto_gree_ac)") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
                leadingIcon = { Icon(Icons.Default.Dns, contentDescription = null) }
            )
        }

        item {
            Text("Entità Comuni Dario:", style = MaterialTheme.typography.labelLarge)
        }

        items(uiState.availablePresetEntities) { entity ->
            val isSelected = uiState.selectedEntityId == entity
            Card(
                onClick = { onEntitySelected(entity) },
                colors = CardDefaults.cardColors(
                    containerColor = if (isSelected) MaterialTheme.colorScheme.primaryContainer
                    else MaterialTheme.colorScheme.surfaceVariant
                ),
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Text(entity, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
                    if (isSelected) {
                        Icon(Icons.Default.CheckCircle, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
                    }
                }
            }
        }
    }
}

@Composable
fun Step2Condition(
    uiState: TriggerWizardUiState,
    onConditionChanged: (String, String, String) -> Unit
) {
    var conditionType by remember(uiState) { mutableStateOf(uiState.conditionType) }
    var operator by remember(uiState) { mutableStateOf(uiState.operator) }
    var conditionValue by remember(uiState) { mutableStateOf(uiState.conditionValue) }

    Column(
        verticalArrangement = Arrangement.spacedBy(16.dp),
        modifier = Modifier.fillMaxSize()
    ) {
        Text(
            "Configura la condizione di trigger",
            style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.Bold
        )

        // Type selection chips
        Text("Tipo di Condizione:", style = MaterialTheme.typography.labelLarge)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("state" to "Stato", "numeric" to "Numerico", "template" to "Template").forEach { (type, label) ->
                FilterChip(
                    selected = conditionType == type,
                    onClick = {
                        conditionType = type
                        onConditionChanged(conditionType, operator, conditionValue)
                    },
                    label = { Text(label) }
                )
            }
        }

        // Operator selection
        Text("Operatore:", style = MaterialTheme.typography.labelLarge)
        val operators = if (conditionType == "numeric") {
            listOf("gt" to "> Maggiore", "lt" to "< Minore", "gte" to ">= Maggiore/Uguale", "lte" to "<= Minore/Uguale", "eq" to "= Uguale")
        } else {
            listOf("eq" to "= Uguale", "neq" to "≠ Diverso")
        }
        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(operators) { (op, label) ->
                FilterChip(
                    selected = operator == op,
                    onClick = {
                        operator = op
                        onConditionChanged(conditionType, operator, conditionValue)
                    },
                    label = { Text(label) }
                )
            }
        }

        // Target Value
        OutlinedTextField(
            value = conditionValue,
            onValueChange = {
                conditionValue = it
                onConditionChanged(conditionType, operator, conditionValue)
            },
            label = { Text("Valore di confronto (es. 'on', 'disarmed', '24.5')") },
            modifier = Modifier.fillMaxWidth(),
            singleLine = true
        )
    }
}

@Composable
fun Step3DurationAndPriority(
    uiState: TriggerWizardUiState,
    onChanged: (Int, String, String?, String?) -> Unit
) {
    var forSeconds by remember(uiState) { mutableStateOf(uiState.forSeconds) }
    var priority by remember(uiState) { mutableStateOf(uiState.priority) }

    Column(
        verticalArrangement = Arrangement.spacedBy(16.dp),
        modifier = Modifier.fillMaxSize()
    ) {
        Text(
            "Durata minima & Priorità di chiamata",
            style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.Bold
        )

        // Duration Slider & Presets
        Text("Durata minima persistenza: ${forSeconds}s (${forSeconds / 60}m)", style = MaterialTheme.typography.labelLarge)
        Slider(
            value = forSeconds.toFloat(),
            onValueChange = {
                forSeconds = it.toInt()
                onChanged(forSeconds, priority, uiState.activeHoursStart, uiState.activeHoursEnd)
            },
            valueRange = 0f..3600f,
            steps = 11
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(0 to "Istantaneo", 60 to "1 min", 300 to "5 min", 600 to "10 min", 1800 to "30 min").forEach { (sec, label) ->
                SuggestionChip(
                    onClick = {
                        forSeconds = sec
                        onChanged(forSeconds, priority, uiState.activeHoursStart, uiState.activeHoursEnd)
                    },
                    label = { Text(label, fontSize = 11.sp) }
                )
            }
        }

        Spacer(modifier = Modifier.height(8.dp))

        // Priority
        Text("Livello di Priorità Chiamata:", style = MaterialTheme.typography.labelLarge)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("critical" to "Critica", "high" to "Alta", "medium" to "Media", "low" to "Bassa").forEach { (p, label) ->
                FilterChip(
                    selected = priority == p,
                    onClick = {
                        priority = p
                        onChanged(forSeconds, priority, uiState.activeHoursStart, uiState.activeHoursEnd)
                    },
                    label = { Text(label) }
                )
            }
        }
    }
}

@Composable
fun Step4Prompts(
    uiState: TriggerWizardUiState,
    onPromptChanged: (String, String, String, String) -> Unit,
    onInsertToken: (String) -> Unit
) {
    var name by remember(uiState) { mutableStateOf(uiState.triggerName) }
    var desc by remember(uiState) { mutableStateOf(uiState.description) }
    var systemPrompt by remember(uiState) { mutableStateOf(uiState.systemPrompt) }
    var userTemplate by remember(uiState) { mutableStateOf(uiState.userPromptTemplate) }

    LazyColumn(
        verticalArrangement = Arrangement.spacedBy(16.dp),
        modifier = Modifier.fillMaxSize()
    ) {
        item {
            Text(
                "Personalizza il Prompt AI",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Bold
            )
        }

        item {
            OutlinedTextField(
                value = name,
                onValueChange = {
                    name = it
                    onPromptChanged(name, desc, systemPrompt, userTemplate)
                },
                label = { Text("Nome Trigger (es. Clima Acceso Senza Presenza)") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true
            )
        }

        item {
            OutlinedTextField(
                value = desc,
                onValueChange = {
                    desc = it
                    onPromptChanged(name, desc, systemPrompt, userTemplate)
                },
                label = { Text("Descrizione breve") },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true
            )
        }

        item {
            Text("Inserisci Variabili Dinamiche:", style = MaterialTheme.typography.labelLarge)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("{entity}", "{state}", "{duration}", "{area}").forEach { token ->
                    AssistChip(
                        onClick = {
                            userTemplate += " $token"
                            onInsertToken(token)
                        },
                        label = { Text(token, fontWeight = FontWeight.Bold) }
                    )
                }
            }
        }

        item {
            OutlinedTextField(
                value = userTemplate,
                onValueChange = {
                    userTemplate = it
                    onPromptChanged(name, desc, systemPrompt, userTemplate)
                },
                label = { Text("Template Prompt Utente") },
                modifier = Modifier.fillMaxWidth(),
                minLines = 3
            )
        }

        item {
            OutlinedTextField(
                value = systemPrompt,
                onValueChange = {
                    systemPrompt = it
                    onPromptChanged(name, desc, systemPrompt, userTemplate)
                },
                label = { Text("System Prompt AI (Istruzioni di comportamento)") },
                modifier = Modifier.fillMaxWidth(),
                minLines = 3
            )
        }
    }
}

@Composable
fun Step5ActionsAndReview(
    uiState: TriggerWizardUiState,
    onToggleAction: (String) -> Unit
) {
    LazyColumn(
        verticalArrangement = Arrangement.spacedBy(16.dp),
        modifier = Modifier.fillMaxSize()
    ) {
        item {
            Text(
                "Azioni Home Assistant Consentite",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.Bold
            )
            Text(
                "Seleziona quali azioni domotiche l'AI è autorizzata ad eseguire durante la conversazione vocale.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }

        if (uiState.availableActions.isEmpty()) {
            item {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Text(
                        "Nessuna azione censita. Potrai configurare le azioni nella schermata Azioni.",
                        modifier = Modifier.padding(16.dp),
                        style = MaterialTheme.typography.bodyMedium
                    )
                }
            }
        } else {
            items(uiState.availableActions) { action ->
                val isSelected = uiState.selectedActionIds.contains(action.id)
                Card(
                    onClick = { onToggleAction(action.id) },
                    colors = CardDefaults.cardColors(
                        containerColor = if (isSelected) MaterialTheme.colorScheme.primaryContainer
                        else MaterialTheme.colorScheme.surfaceVariant
                    ),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(action.name, fontWeight = FontWeight.Bold)
                            Text(action.service, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Checkbox(
                            checked = isSelected,
                            onCheckedChange = { onToggleAction(action.id) }
                        )
                    }
                }
            }
        }

        item {
            Spacer(modifier = Modifier.height(8.dp))
            Text("Riepilogo Trigger:", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Text("Nome: ${uiState.triggerName.ifBlank { "Nuovo Trigger" }}", fontWeight = FontWeight.SemiBold)
                    Text("Entità: ${uiState.selectedEntityId}")
                    Text("Condizione: ${uiState.operator} ${uiState.conditionValue} (${uiState.forSeconds}s)")
                    Text("Priorità: ${uiState.priority.uppercase()}")
                    Text("Azioni autorizzate: ${uiState.selectedActionIds.size}")
                }
            }
        }

        item {
            Spacer(modifier = Modifier.height(32.dp))
        }
    }
}
