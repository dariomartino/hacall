package com.dario.hacall.ui.settings

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.dario.hacall.ui.theme.CallGreen

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    viewModel: SettingsViewModel = viewModel()
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }
    val clipboardManager = LocalClipboardManager.current

    LaunchedEffect(uiState.feedbackMessage) {
        uiState.feedbackMessage?.let { msg ->
            snackbarHostState.showSnackbar(msg)
            viewModel.onEvent(SettingsUiEvent.ClearFeedbackMessage)
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Impostazioni", fontWeight = FontWeight.Bold) }
            )
        },
        floatingActionButton = {
            ExtendedFloatingActionButton(
                onClick = { viewModel.onEvent(SettingsUiEvent.SaveSettings) },
                icon = { Icon(Icons.Default.Save, contentDescription = null) },
                text = { Text("Salva Impostazioni") },
                containerColor = MaterialTheme.colorScheme.primary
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
            // Card 1: Home Assistant
            item {
                HomeAssistantConfigCard(
                    url = uiState.haServerUrl,
                    token = uiState.haAccessToken,
                    isTesting = uiState.isTestingHa,
                    testResult = uiState.haTestResult,
                    onUrlChange = { viewModel.onEvent(SettingsUiEvent.HaServerUrlChanged(it)) },
                    onTokenChange = { viewModel.onEvent(SettingsUiEvent.HaAccessTokenChanged(it)) },
                    onTestConnection = { viewModel.onEvent(SettingsUiEvent.TestHaConnection) }
                )
            }

            // Card 2: AI Provider
            item {
                AiProviderConfigCard(
                    selectedProvider = uiState.aiProvider,
                    geminiKey = uiState.geminiApiKey,
                    openaiKey = uiState.openaiApiKey,
                    claudeKey = uiState.claudeApiKey,
                    localUrl = uiState.localModelUrl,
                    onProviderChange = { viewModel.onEvent(SettingsUiEvent.AiProviderChanged(it)) },
                    onKeyChange = { prov, key -> viewModel.onEvent(SettingsUiEvent.ApiKeyChanged(prov, key)) }
                )
            }

            // Card 3: Audio Preferences
            item {
                AudioPreferencesCard(
                    sampleRate = uiState.audioSampleRate,
                    useLocalStt = uiState.useLocalStt,
                    useLocalTts = uiState.useLocalTts,
                    vibration = uiState.vibrationEnabled,
                    onSampleRateChange = { viewModel.onEvent(SettingsUiEvent.AudioSampleRateChanged(it)) },
                    onSttToggle = { viewModel.onEvent(SettingsUiEvent.LocalSttToggled(it)) },
                    onTtsToggle = { viewModel.onEvent(SettingsUiEvent.LocalTtsToggled(it)) },
                    onVibrationToggle = { viewModel.onEvent(SettingsUiEvent.VibrationToggled(it)) }
                )
            }

            // Card 4: FCM Push
            item {
                FcmPushConfigCard(
                    fcmToken = uiState.fcmDeviceToken,
                    onCopyToken = {
                        clipboardManager.setText(AnnotatedString(uiState.fcmDeviceToken))
                    },
                    onTestPush = { viewModel.onEvent(SettingsUiEvent.TestPushNotification) }
                )
            }

            item {
                Spacer(modifier = Modifier.height(80.dp))
            }
        }
    }
}

@Composable
fun HomeAssistantConfigCard(
    url: String,
    token: String,
    isTesting: Boolean,
    testResult: String?,
    onUrlChange: (String) -> Unit,
    onTokenChange: (String) -> Unit,
    onTestConnection: () -> Unit
) {
    var passwordVisible by remember { mutableStateOf(false) }

    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.Home, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
                Spacer(modifier = Modifier.width(8.dp))
                Text("Connessione Home Assistant", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            }
            Spacer(modifier = Modifier.height(12.dp))

            OutlinedTextField(
                value = url,
                onValueChange = onUrlChange,
                label = { Text("Server URL (http/https)") },
                placeholder = { Text("es. 192.168.1.50:8123 o *.nabu.casa") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            Spacer(modifier = Modifier.height(8.dp))

            OutlinedTextField(
                value = token,
                onValueChange = onTokenChange,
                label = { Text("Long-Lived Access Token") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
                visualTransformation = if (passwordVisible) VisualTransformation.None else PasswordVisualTransformation(),
                trailingIcon = {
                    IconButton(onClick = { passwordVisible = !passwordVisible }) {
                        Icon(
                            imageVector = if (passwordVisible) Icons.Default.Visibility else Icons.Default.VisibilityOff,
                            contentDescription = null
                        )
                    }
                }
            )

            Spacer(modifier = Modifier.height(12.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                if (testResult != null) {
                    Text(
                        text = testResult,
                        style = MaterialTheme.typography.bodySmall,
                        color = CallGreen,
                        modifier = Modifier.weight(1f)
                    )
                } else {
                    Spacer(modifier = Modifier.weight(1f))
                }

                Button(
                    onClick = onTestConnection,
                    enabled = !isTesting && url.isNotBlank()
                ) {
                    if (isTesting) {
                        CircularProgressIndicator(modifier = Modifier.size(16.dp), color = Color.White)
                    } else {
                        Icon(Icons.Default.NetworkCheck, contentDescription = null, modifier = Modifier.size(16.dp))
                        Spacer(modifier = Modifier.width(4.dp))
                        Text("Test Ping")
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AiProviderConfigCard(
    selectedProvider: String,
    geminiKey: String,
    openaiKey: String,
    claudeKey: String,
    localUrl: String,
    onProviderChange: (String) -> Unit,
    onKeyChange: (String, String) -> Unit
) {
    var expandedDropdown by remember { mutableStateOf(false) }
    val providers = listOf(
        "gemini" to "Google Gemini 1.5 Pro",
        "openai" to "OpenAI GPT-4o",
        "claude" to "Anthropic Claude 3.5",
        "local" to "Modello Locale (Ollama)",
        "mock" to "Mock Provider (Test Offline)"
    )

    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.SmartToy, contentDescription = null, tint = MaterialTheme.colorScheme.secondary)
                Spacer(modifier = Modifier.width(8.dp))
                Text("Provider AI Voce", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            }
            Spacer(modifier = Modifier.height(12.dp))

            // Dropdown Provider
            ExposedDropdownMenuBox(
                expanded = expandedDropdown,
                onExpandedChange = { expandedDropdown = !expandedDropdown }
            ) {
                OutlinedTextField(
                    value = providers.find { it.first == selectedProvider.lowercase() }?.second ?: selectedProvider,
                    onValueChange = {},
                    readOnly = true,
                    label = { Text("Provider Attivo") },
                    trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(expanded = expandedDropdown) },
                    modifier = Modifier
                        .menuAnchor()
                        .fillMaxWidth()
                )
                ExposedDropdownMenu(
                    expanded = expandedDropdown,
                    onDismissRequest = { expandedDropdown = false }
                ) {
                    providers.forEach { (id, label) ->
                        DropdownMenuItem(
                            text = { Text(label) },
                            onClick = {
                                onProviderChange(id)
                                expandedDropdown = false
                            }
                        )
                    }
                }
            }

            Spacer(modifier = Modifier.height(8.dp))

            // Dynamic fields based on provider
            when (selectedProvider.lowercase()) {
                "gemini" -> {
                    OutlinedTextField(
                        value = geminiKey,
                        onValueChange = { onKeyChange("gemini", it) },
                        label = { Text("Gemini API Key") },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation()
                    )
                }
                "openai" -> {
                    OutlinedTextField(
                        value = openaiKey,
                        onValueChange = { onKeyChange("openai", it) },
                        label = { Text("OpenAI API Key") },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation()
                    )
                }
                "claude" -> {
                    OutlinedTextField(
                        value = claudeKey,
                        onValueChange = { onKeyChange("claude", it) },
                        label = { Text("Anthropic API Key") },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation()
                    )
                }
                "local" -> {
                    OutlinedTextField(
                        value = localUrl,
                        onValueChange = { onKeyChange("local", it) },
                        label = { Text("Endpoint URL Modello Locale (es. http://192.168.1.50:11434)") },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true
                    )
                }
                "mock" -> {
                    Surface(
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Text(
                            text = "Il Mock Provider funziona in totale isolamento locale e non richiede chiavi API.",
                            modifier = Modifier.padding(12.dp),
                            style = MaterialTheme.typography.bodySmall
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun AudioPreferencesCard(
    sampleRate: Int,
    useLocalStt: Boolean,
    useLocalTts: Boolean,
    vibration: Boolean,
    onSampleRateChange: (Int) -> Unit,
    onSttToggle: (Boolean) -> Unit,
    onTtsToggle: (Boolean) -> Unit,
    onVibrationToggle: (Boolean) -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.GraphicEq, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
                Spacer(modifier = Modifier.width(8.dp))
                Text("Audio & Riconoscimento Vocale", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            }
            Spacer(modifier = Modifier.height(12.dp))

            // Sample Rate Selector
            Text("Frequenza di campionamento PCM: $sampleRate Hz", style = MaterialTheme.typography.bodyMedium)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(vertical = 4.dp)) {
                listOf(16000 to "16 kHz (Standard VoIP)", 8000 to "8 kHz", 44100 to "44.1 kHz").forEach { (rate, label) ->
                    FilterChip(
                        selected = sampleRate == rate,
                        onClick = { onSampleRateChange(rate) },
                        label = { Text(label, fontSize = 11.sp) }
                    )
                }
            }

            Spacer(modifier = Modifier.height(8.dp))

            // Toggles
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text("STT On-Device Fallback", style = MaterialTheme.typography.bodyMedium)
                    Text("Usa Google Speech Recognition se offline", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Switch(checked = useLocalStt, onCheckedChange = onSttToggle)
            }

            Spacer(modifier = Modifier.height(8.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text("TTS Locale", style = MaterialTheme.typography.bodyMedium)
                    Text("Sintesi vocale su dispositivo", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Switch(checked = useLocalTts, onCheckedChange = onTtsToggle)
            }

            Spacer(modifier = Modifier.height(8.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text("Vibrazione Chiamata in Arrivo", style = MaterialTheme.typography.bodyMedium)
                    Text("Vibra durante la suoneria", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Switch(checked = vibration, onCheckedChange = onVibrationToggle)
            }
        }
    }
}

@Composable
fun FcmPushConfigCard(
    fcmToken: String,
    onCopyToken: () -> Unit,
    onTestPush: () -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Default.Notifications, contentDescription = null, tint = MaterialTheme.colorScheme.secondary)
                Spacer(modifier = Modifier.width(8.dp))
                Text("Notifiche Push VoIP (FCM)", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            }
            Spacer(modifier = Modifier.height(12.dp))

            OutlinedTextField(
                value = if (fcmToken.isNotBlank()) fcmToken else "In attesa di registrazione token FCM...",
                onValueChange = {},
                readOnly = true,
                label = { Text("FCM Device Token") },
                modifier = Modifier.fillMaxWidth(),
                trailingIcon = {
                    if (fcmToken.isNotBlank()) {
                        IconButton(onClick = onCopyToken) {
                            Icon(Icons.Default.ContentCopy, contentDescription = "Copia Token")
                        }
                    }
                }
            )

            Spacer(modifier = Modifier.height(12.dp))

            OutlinedButton(
                onClick = onTestPush,
                modifier = Modifier.fillMaxWidth()
            ) {
                Icon(Icons.Default.RingVolume, contentDescription = null, modifier = Modifier.size(16.dp))
                Spacer(modifier = Modifier.width(6.dp))
                Text("Test Suoneria Chiamata VoIP")
            }
        }
    }
}
