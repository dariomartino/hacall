package com.dario.hacall.ui.home

import android.Manifest
import android.app.Activity
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Call
import com.dario.hacall.network.CallDto
import com.dario.hacall.ui.call.ActiveCallActivity
import com.dario.hacall.ui.theme.CallGreen
import com.dario.hacall.ui.history.formatTime
import com.dario.hacall.ui.history.statusLabel

private fun currentNeeds(ctx: Context): PermissionNeeds {
    fun granted(p: String) = ContextCompat.checkSelfPermission(ctx, p) == PackageManager.PERMISSION_GRANTED
    val sdk = Build.VERSION.SDK_INT
    return permissionNeeds(
        sdk = sdk,
        recordGranted = granted(Manifest.permission.RECORD_AUDIO),
        notificationsGranted = sdk < 33 || granted(Manifest.permission.POST_NOTIFICATIONS),
        canFullScreen = Build.VERSION.SDK_INT < 34 ||
            (ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).canUseFullScreenIntent()
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeScreen(
    viewModel: HomeViewModel = viewModel(),
    onOpenCall: (String) -> Unit,
    onNavigateToPersonas: () -> Unit,
    onNavigateToSettings: () -> Unit
) {
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val ctx = LocalContext.current
    val snackbar = remember { SnackbarHostState() }

    // Re-read permissions and backend state whenever the user comes back (e.g. from Settings).
    var needs by remember { mutableStateOf(currentNeeds(ctx)) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(lifecycle) {
        val obs = LifecycleEventObserver { _, e ->
            if (e == Lifecycle.Event.ON_RESUME) {
                needs = currentNeeds(ctx)
                viewModel.refresh()
            }
        }
        lifecycle.addObserver(obs)
        onDispose { lifecycle.removeObserver(obs) }
    }

    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        needs = currentNeeds(ctx)
    }
    var rationaleDismissed by rememberSaveable { mutableStateOf(false) }
    var askedRecord by rememberSaveable { mutableStateOf(false) }
    fun request(record: Boolean, notifications: Boolean) {
        val list = buildList {
            if (record) add(Manifest.permission.RECORD_AUDIO)
            if (notifications) add(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (record) askedRecord = true
        launcher.launch(list.toTypedArray())
    }
    val showMicRationale = (ctx as? Activity)?.let {
        ActivityCompat.shouldShowRequestPermissionRationale(it, Manifest.permission.RECORD_AUDIO)
    } ?: false
    val mic = micCard(!needs.requestRecord, rationaleDismissed, askedRecord, showMicRationale)
    val needsRuntime = needs.requestRecord || needs.requestNotifications
    if (needsRuntime && !rationaleDismissed) {
        AlertDialog(
            onDismissRequest = { rationaleDismissed = true },
            title = { Text("Permessi necessari") },
            text = {
                Text(
                    "Il microfono serve per parlare con l'assistente: senza, le chiamate terminano con errore. " +
                        "Le notifiche servono per far squillare le chiamate in arrivo."
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    rationaleDismissed = true
                    request(needs.requestRecord, needs.requestNotifications)
                }) { Text("Continua") }
            },
            dismissButton = { TextButton(onClick = { rationaleDismissed = true }) { Text("Più tardi") } }
        )
    }

    LaunchedEffect(state.message) {
        state.message?.let {
            snackbar.showSnackbar(it)
            viewModel.clearMessage()
        }
    }

    Scaffold(
        topBar = { TopAppBar(title = { Text("HA Voice Call", fontWeight = FontWeight.Bold) }) },
        snackbarHost = { SnackbarHost(snackbar) }
    ) { padding ->
        LazyColumn(
            modifier = Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            item {
                InfoCard("Stato") {
                    Text(if (state.paired) "Dispositivo associato" else "Dispositivo non associato")
                    Text(if (state.haConnected) "Home Assistant connesso" else "Home Assistant non raggiungibile")
                }
            }
            item { LastCallCard(state.lastCall, onOpenCall) }
            if (state.paired) {
                item {
                    Button(
                        onClick = { ctx.startActivity(ActiveCallActivity.outgoingCallIntent(ctx)) },
                        modifier = Modifier.fillMaxWidth().height(64.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = CallGreen)
                    ) {
                        Icon(Icons.Filled.Call, contentDescription = null)
                        Spacer(Modifier.width(8.dp))
                        Text("Chiama casa", style = MaterialTheme.typography.titleMedium)
                    }
                }
            }
            if (mic != MicCard.HIDDEN) {
                item {
                    InfoCard("Microfono non consentito") {
                        Text("Senza microfono le chiamate terminano con errore.")
                        OutlinedButton(onClick = {
                            if (mic == MicCard.OPEN_SETTINGS) {
                                ctx.startActivity(
                                    Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + ctx.packageName))
                                )
                            } else {
                                request(record = true, notifications = false)
                            }
                        }) { Text(if (mic == MicCard.OPEN_SETTINGS) "Apri impostazioni" else "Consenti microfono") }
                    }
                }
            }
            if (needs.showFullScreenCard) {
                item {
                    InfoCard("Schermata di chiamata") {
                        Text("Consenti le notifiche a schermo intero, altrimenti le chiamate non si aprono a schermo bloccato.")
                        OutlinedButton(onClick = {
                            ctx.startActivity(
                                Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:" + ctx.packageName))
                            )
                        }) { Text("Apri impostazioni") }
                    }
                }
            }
            item {
                InfoCard("Xiaomi / HyperOS") {
                    Text("Per ricevere le chiamate: abilita l'avvio automatico, imposta nessuna restrizione per la batteria e consenti le notifiche nella schermata di blocco.")
                    OutlinedButton(onClick = {
                        ctx.startActivity(
                            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + ctx.packageName))
                        )
                    }) { Text("Info app") }
                }
            }
            item {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                    OutlinedButton(onClick = onNavigateToPersonas, modifier = Modifier.weight(1f)) { Text("Persone") }
                    OutlinedButton(onClick = onNavigateToSettings, modifier = Modifier.weight(1f)) { Text("Impostazioni") }
                }
            }
        }
    }
}

@Composable
private fun InfoCard(title: String, content: @Composable ColumnScope.() -> Unit) {
    Card(modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            content()
        }
    }
}

@Composable
private fun LastCallCard(call: CallDto?, onOpen: (String) -> Unit) {
    Card(
        modifier = Modifier.fillMaxWidth().let { if (call != null) it.clickable { onOpen(call.callId) } else it },
        shape = RoundedCornerShape(12.dp)
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("Ultima chiamata", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            if (call == null) Text("Nessuna chiamata") else {
                Text(call.title.ifBlank { "Chiamata" })
                Text("${statusLabel(call.status)} - ${formatTime(call.createdAt)}", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}
