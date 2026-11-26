package com.dario.hacall.ui.rules

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun NewRuleScreen(
    viewModel: NewRuleViewModel = viewModel(),
    onBack: () -> Unit,
    onCreated: () -> Unit
) {
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    var text by remember { mutableStateOf("") }
    var showYaml by remember { mutableStateOf(false) }
    LaunchedEffect(state.created) { if (state.created) onCreated() }
    // After each draft the field holds only the next change, sent with the previous draft id.
    LaunchedEffect(state.draft?.draftId) { if (state.draft != null) text = "" }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Nuova regola") },
                navigationIcon = {
                    IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Indietro") }
                }
            )
        }
    ) { padding ->
        Column(
            Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            OutlinedTextField(
                value = text,
                onValueChange = { if (it.length <= 500) text = it },
                label = { Text(if (state.draft == null) "Descrivi la regola" else "Descrivi la modifica") },
                minLines = 3,
                modifier = Modifier.fillMaxWidth()
            )
            if (state.draft == null) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ruleExamples.forEach { ex ->
                        SuggestionChip(onClick = { text = ex }, label = { Text(ex) })
                    }
                }
            }
            Button(
                onClick = { viewModel.generate(text) },
                enabled = text.isNotBlank() && !state.loading,
                modifier = Modifier.fillMaxWidth()
            ) { Text(if (state.draft == null) "Genera" else "Modifica") }

            if (state.loading) {
                LinearProgressIndicator(Modifier.fillMaxWidth())
                Text("Sto preparando la regola…",
                    style = MaterialTheme.typography.bodySmall)
            }
            state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }

            state.draft?.let { d ->
                Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(d.alias, fontWeight = FontWeight.Bold)
                        AssistChip(onClick = {}, label = { Text(d.level) })
                        Text(d.summary)
                        if (d.actions.isNotEmpty()) {
                            Text("Azioni possibili", fontWeight = FontWeight.SemiBold)
                            d.actions.forEach { a ->
                                Text("• ${a.service} → ${a.entityId}" + if (a.autoOk) " (eseguibile con Gestisci tu)" else "",
                                    style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        TextButton(onClick = { showYaml = !showYaml }) { Text(if (showYaml) "Nascondi YAML" else "Mostra YAML") }
                        if (showYaml) Text(d.yaml, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
                    }
                }
                Button(onClick = viewModel::create, enabled = !state.loading, modifier = Modifier.fillMaxWidth()) {
                    Text("Crea regola")
                }
            }
            Spacer(Modifier.height(16.dp))
        }
    }
}
