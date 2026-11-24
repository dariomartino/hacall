package com.dario.hacall.ui.personas

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Person
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.dario.hacall.data.persona.PersonaEntity
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

@Composable
fun PersonaAvatar(path: String?, size: Dp) {
    // Same path is rewritten on re-pick, so key on lastModified too.
    val bmp by produceState<Bitmap?>(null, path, path?.let { File(it).lastModified() }) {
        value = path?.let { p -> withContext(Dispatchers.IO) { BitmapFactory.decodeFile(p) } }
    }
    val m = Modifier.size(size).clip(CircleShape)
    bmp?.let { Image(it.asImageBitmap(), null, m, contentScale = ContentScale.Crop) }
        ?: Box(m.background(MaterialTheme.colorScheme.secondaryContainer), Alignment.Center) {
            Icon(Icons.Default.Person, null, Modifier.size(size / 2))
        }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PersonasScreen(
    viewModel: PersonasViewModel,
    onBack: () -> Unit,
    onEdit: (String?) -> Unit
) {
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(state.message) {
        state.message?.let { snackbar.showSnackbar(it); viewModel.clearMessage() }
    }
    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Persone", fontWeight = FontWeight.Bold) },
                navigationIcon = { IconButton(onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Indietro") } }
            )
        },
        floatingActionButton = {
            FloatingActionButton(onClick = { onEdit(null) }) { Icon(Icons.Default.Add, "Nuova persona") }
        },
        snackbarHost = { SnackbarHost(snackbar) }
    ) { padding ->
        LazyColumn(Modifier.padding(padding).padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(state.personas, key = { it.id }) { p -> PersonaRow(p) { onEdit(p.id) } }
        }
    }
}

@Composable
private fun PersonaRow(p: PersonaEntity, onClick: () -> Unit) {
    Card(Modifier.fillMaxWidth().clickable(onClick = onClick)) {
        Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            PersonaAvatar(p.imagePath, 48.dp)
            Column(Modifier.weight(1f)) {
                Text(p.name, style = MaterialTheme.typography.titleMedium)
                Text("${p.aiName} · ${p.tone}", style = MaterialTheme.typography.bodySmall)
            }
            if (p.isDefault) AssistChip(onClick = {}, label = { Text("Predefinita") })
        }
    }
}
