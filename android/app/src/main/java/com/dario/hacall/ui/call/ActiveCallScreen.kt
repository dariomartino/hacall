package com.dario.hacall.ui.call

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.*
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.dario.hacall.network.models.TranscriptionMessage
import com.dario.hacall.service.CallState
import com.dario.hacall.ui.theme.*

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ActiveCallScreen(
    callId: String,
    isIncoming: Boolean = false,
    title: String = "Allarme Clima Casa",
    prompt: String = "Climatizzatore acceso senza nessuno presente",
    callToken: String = "",
    personaId: String? = null,
    viewModel: ActiveCallViewModel = viewModel(),
    onCallEnded: () -> Unit
) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val listState = rememberLazyListState()

    LaunchedEffect(callId) {
        viewModel.initializeCall(callId, isIncoming, title, prompt, callToken, personaId)
    }

    // Scroll to bottom when new transcription arrives
    LaunchedEffect(uiState.transcriptions.size, uiState.inProgressTranscript) {
        val totalItems = uiState.transcriptions.size + if (uiState.inProgressTranscript.isNotBlank()) 1 else 0
        if (totalItems > 0) {
            listState.animateScrollToItem(totalItems - 1)
        }
    }

    // Trigger onCallEnded when disconnected
    LaunchedEffect(uiState.callState) {
        if (uiState.callState == CallState.DISCONNECTED) {
            onCallEnded()
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(DarkBackground)
    ) {
        when (uiState.callState) {
            CallState.RINGING -> {
                IncomingCallRingingLayout(
                    title = uiState.title,
                    prompt = uiState.prompt,
                    priority = uiState.priority,
                    onAnswer = { viewModel.onEvent(ActiveCallUiEvent.AnswerCall) },
                    onDecline = { viewModel.onEvent(ActiveCallUiEvent.DeclineCall) }
                )
            }
            CallState.ACTIVE, CallState.ON_HOLD -> {
                ActiveCallLayout(
                    uiState = uiState,
                    listState = listState,
                    onMuteToggle = { viewModel.onEvent(ActiveCallUiEvent.ToggleMute(!uiState.isMuted)) },
                    onSpeakerToggle = { viewModel.onEvent(ActiveCallUiEvent.ToggleSpeakerphone(!uiState.isSpeakerphoneOn)) },
                    onEndCall = { viewModel.onEvent(ActiveCallUiEvent.EndCall) }
                )
            }
            CallState.DISCONNECTED, CallState.IDLE, CallState.DIALING -> {
                Box(
                    modifier = Modifier.fillMaxSize(),
                    contentAlignment = Alignment.Center
                ) {
                    Text(
                        text = "Chiamata Terminata",
                        color = Color.White,
                        style = MaterialTheme.typography.titleLarge
                    )
                }
            }
        }

        // Action Confirmation Bottom Sheet
        if (uiState.showActionConfirmationSheet && uiState.proposedAction != null) {
            ModalBottomSheet(
                onDismissRequest = { viewModel.onEvent(ActiveCallUiEvent.DismissConfirmationSheet) },
                containerColor = DarkSurface
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Icon(
                        imageVector = Icons.Default.Warning,
                        contentDescription = null,
                        tint = AlarmoAmber,
                        modifier = Modifier.size(48.dp)
                    )
                    Spacer(modifier = Modifier.height(16.dp))
                    Text(
                        text = "Conferma Verbale Richiesta",
                        style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.Bold,
                        color = Color.White
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(
                        text = uiState.proposedAction?.description ?: "",
                        style = MaterialTheme.typography.bodyLarge,
                        textAlign = TextAlign.Center,
                        color = Color.White.copy(alpha = 0.85f)
                    )
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = "Servizio: ${uiState.proposedAction?.service} (${uiState.proposedAction?.targetEntity})",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.primary
                    )
                    Spacer(modifier = Modifier.height(16.dp))
                    Text(
                        text = "Pronuncia 'Sì' per confermare oppure tocca il pulsante.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = Color.Gray,
                        textAlign = TextAlign.Center
                    )
                    Spacer(modifier = Modifier.height(24.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(16.dp)
                    ) {
                        OutlinedButton(
                            onClick = { viewModel.onEvent(ActiveCallUiEvent.ConfirmProposedAction(false)) },
                            modifier = Modifier.weight(1f)
                        ) {
                            Text("Annulla", color = Color.White)
                        }
                        Button(
                            onClick = { viewModel.onEvent(ActiveCallUiEvent.ConfirmProposedAction(true)) },
                            modifier = Modifier.weight(1f),
                            colors = ButtonDefaults.buttonColors(containerColor = CallGreen)
                        ) {
                            Text("Conferma", color = Color.White)
                        }
                    }
                    Spacer(modifier = Modifier.height(16.dp))
                }
            }
        }
    }
}

@Composable
fun IncomingCallRingingLayout(
    title: String,
    prompt: String,
    priority: String,
    onAnswer: () -> Unit,
    onDecline: () -> Unit
) {
    val infiniteTransition = rememberInfiniteTransition(label = "pulse")
    val scale by infiniteTransition.animateFloat(
        initialValue = 0.95f,
        targetValue = 1.15f,
        animationSpec = infiniteRepeatable(
            animation = tween(1000, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "scale"
    )

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(32.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.SpaceBetween
    ) {
        // Header
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            modifier = Modifier.padding(top = 40.dp)
        ) {
            Surface(
                color = when (priority.lowercase()) {
                    "critical" -> CallRed
                    "high" -> AlarmoAmber
                    else -> HAPrimary
                }.copy(alpha = 0.2f),
                shape = RoundedCornerShape(16.dp)
            ) {
                Text(
                    text = "CHIAMATA IN ARRIVO • ${priority.uppercase()}",
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.Bold,
                    color = when (priority.lowercase()) {
                        "critical" -> CallRed
                        "high" -> AlarmoAmber
                        else -> HAPrimaryLight
                    }
                )
            }
            Spacer(modifier = Modifier.height(16.dp))
            Text(
                text = title,
                style = MaterialTheme.typography.headlineMedium,
                fontWeight = FontWeight.Bold,
                color = Color.White,
                textAlign = TextAlign.Center
            )
            if (prompt.isNotBlank()) {
                Spacer(modifier = Modifier.height(8.dp))
                Text(
                    text = prompt,
                    style = MaterialTheme.typography.bodyMedium,
                    color = Color.White.copy(alpha = 0.7f),
                    textAlign = TextAlign.Center
                )
            }
        }

        // Center Pulsing Avatar
        Box(
            modifier = Modifier
                .size(140.dp)
                .scale(scale)
                .clip(CircleShape)
                .background(HAPrimary.copy(alpha = 0.25f)),
            contentAlignment = Alignment.Center
        ) {
            Box(
                modifier = Modifier
                    .size(96.dp)
                    .clip(CircleShape)
                    .background(HAPrimary),
                contentAlignment = Alignment.Center
            ) {
                Icon(
                    imageVector = Icons.Default.PhoneInTalk,
                    contentDescription = null,
                    tint = Color.White,
                    modifier = Modifier.size(48.dp)
                )
            }
        }

        // Answer & Decline Buttons
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = 32.dp),
            horizontalArrangement = Arrangement.SpaceEvenly,
            verticalAlignment = Alignment.CenterVertically
        ) {
            // Decline
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                FloatingActionButton(
                    onClick = onDecline,
                    containerColor = CallRed,
                    contentColor = Color.White,
                    shape = CircleShape,
                    modifier = Modifier.size(72.dp)
                ) {
                    Icon(Icons.Default.CallEnd, contentDescription = "Rifiuta", modifier = Modifier.size(32.dp))
                }
                Spacer(modifier = Modifier.height(8.dp))
                Text("Rifiuta", color = Color.White, style = MaterialTheme.typography.bodySmall)
            }

            // Answer
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                FloatingActionButton(
                    onClick = onAnswer,
                    containerColor = CallGreen,
                    contentColor = Color.White,
                    shape = CircleShape,
                    modifier = Modifier.size(72.dp)
                ) {
                    Icon(Icons.Default.Call, contentDescription = "Rispondi", modifier = Modifier.size(32.dp))
                }
                Spacer(modifier = Modifier.height(8.dp))
                Text("Rispondi", color = Color.White, style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

@Composable
fun ActiveCallLayout(
    uiState: ActiveCallUiState,
    listState: androidx.compose.foundation.lazy.LazyListState,
    onMuteToggle: () -> Unit,
    onSpeakerToggle: () -> Unit,
    onEndCall: () -> Unit
) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp),
        verticalArrangement = Arrangement.SpaceBetween
    ) {
        // Top Header: Title, Timer, Status
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 16.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Text(
                text = uiState.title,
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold,
                color = Color.White,
                textAlign = TextAlign.Center
            )
            Spacer(modifier = Modifier.height(4.dp))
            val minutes = uiState.callDurationSeconds / 60
            val seconds = uiState.callDurationSeconds % 60
            Text(
                text = String.format("%02d:%02d", minutes, seconds),
                style = MaterialTheme.typography.headlineMedium,
                fontWeight = FontWeight.Light,
                color = HAPrimaryLight
            )
            Spacer(modifier = Modifier.height(4.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    modifier = Modifier
                        .size(8.dp)
                        .clip(CircleShape)
                        .background(CallGreen)
                )
                Spacer(modifier = Modifier.width(6.dp))
                Text(
                    text = "VoIP Attivo • AI: ${uiState.aiProvider.uppercase()}",
                    style = MaterialTheme.typography.labelSmall,
                    color = Color.White.copy(alpha = 0.7f)
                )
            }
        }

        // Center Area: Waveform Visualizer & Scrolling Transcript
        Column(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .padding(vertical = 12.dp)
        ) {
            // Waveform Canvas
            DualSineWaveformCanvas(
                bars = uiState.waveformBars,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(64.dp)
                    .padding(horizontal = 8.dp)
            )

            Spacer(modifier = Modifier.height(12.dp))

            // Transcript Feed
            LazyColumn(
                state = listState,
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                if (uiState.transcriptions.isEmpty() && uiState.inProgressTranscript.isBlank()) {
                    item {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(vertical = 32.dp),
                            contentAlignment = Alignment.Center
                        ) {
                            Text(
                                "In ascolto dell'assistente vocale...",
                                color = Color.White.copy(alpha = 0.4f),
                                fontStyle = FontStyle.Italic
                            )
                        }
                    }
                }

                items(uiState.transcriptions) { msg ->
                    TranscriptBubble(message = msg)
                }

                if (uiState.inProgressTranscript.isNotBlank()) {
                    item {
                        TranscriptBubble(
                            message = TranscriptionMessage(
                                sender = "user",
                                text = uiState.inProgressTranscript,
                                isFinal = false
                            )
                        )
                    }
                }
            }
        }

        // Call Controls Bar
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(bottom = 24.dp),
            horizontalArrangement = Arrangement.SpaceEvenly,
            verticalAlignment = Alignment.CenterVertically
        ) {
            // Mute Button
            IconButton(
                onClick = onMuteToggle,
                modifier = Modifier
                    .size(56.dp)
                    .clip(CircleShape)
                    .background(if (uiState.isMuted) Color.White else DarkSurfaceVariant)
            ) {
                Icon(
                    imageVector = if (uiState.isMuted) Icons.Default.MicOff else Icons.Default.Mic,
                    contentDescription = "Muto",
                    tint = if (uiState.isMuted) Color.Black else Color.White
                )
            }

            // End Call Button
            FloatingActionButton(
                onClick = onEndCall,
                containerColor = CallRed,
                contentColor = Color.White,
                shape = CircleShape,
                modifier = Modifier.size(72.dp)
            ) {
                Icon(
                    imageVector = Icons.Default.CallEnd,
                    contentDescription = "Termina Chiamata",
                    modifier = Modifier.size(32.dp)
                )
            }

            // Speaker Button
            IconButton(
                onClick = onSpeakerToggle,
                modifier = Modifier
                    .size(56.dp)
                    .clip(CircleShape)
                    .background(if (uiState.isSpeakerphoneOn) HAPrimary else DarkSurfaceVariant)
            ) {
                Icon(
                    imageVector = if (uiState.isSpeakerphoneOn) Icons.Default.VolumeUp else Icons.Default.VolumeDown,
                    contentDescription = "Vivavoce",
                    tint = Color.White
                )
            }
        }
    }
}

@Composable
fun DualSineWaveformCanvas(
    bars: FloatArray,
    modifier: Modifier = Modifier
) {
    Canvas(modifier = modifier) {
        val barCount = bars.size
        if (barCount == 0) return@Canvas

        val totalWidth = size.width
        val maxHeight = size.height
        val barWidth = (totalWidth / barCount) * 0.65f
        val spacing = (totalWidth / barCount) * 0.35f

        for (i in 0 until barCount) {
            val barVal = if (bars[i].isNaN() || bars[i] < 0f) 0.02f else bars[i].coerceAtMost(1.0f)
            val barHeight = (barVal * maxHeight).coerceIn(4f, maxHeight)
            val left = i * (barWidth + spacing)
            val top = (maxHeight - barHeight) / 2f

            drawRoundRect(
                color = if (i % 2 == 0) HAPrimary else HASecondary,
                topLeft = Offset(left, top),
                size = Size(barWidth, barHeight),
                cornerRadius = CornerRadius(barWidth / 2, barWidth / 2)
            )
        }
    }
}

@Composable
fun TranscriptBubble(message: TranscriptionMessage) {
    val isUser = message.sender.lowercase() == "user"

    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start
    ) {
        Box(
            modifier = Modifier
                .widthIn(max = 280.dp)
                .clip(
                    RoundedCornerShape(
                        topStart = 16.dp,
                        topEnd = 16.dp,
                        bottomStart = if (isUser) 16.dp else 2.dp,
                        bottomEnd = if (isUser) 2.dp else 16.dp
                    )
                )
                .background(if (isUser) HAPrimaryContainerDark else DarkSurfaceVariant)
                .padding(12.dp)
        ) {
            Column {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(
                        imageVector = if (isUser) Icons.Default.Person else Icons.Default.SmartToy,
                        contentDescription = null,
                        tint = if (isUser) HAPrimaryLight else HASecondaryLight,
                        modifier = Modifier.size(14.dp)
                    )
                    Spacer(modifier = Modifier.width(4.dp))
                    Text(
                        text = if (isUser) "Tu" else "Assistente HA",
                        style = MaterialTheme.typography.labelSmall,
                        color = if (isUser) HAPrimaryLight else HASecondaryLight,
                        fontWeight = FontWeight.Bold
                    )
                }
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = message.text + if (!message.isFinal) " …" else "",
                    style = MaterialTheme.typography.bodyMedium,
                    color = Color.White,
                    fontStyle = if (!message.isFinal) FontStyle.Italic else FontStyle.Normal
                )
            }
        }
    }
}
