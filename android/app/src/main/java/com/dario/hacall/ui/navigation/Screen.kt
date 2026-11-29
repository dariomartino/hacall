package com.dario.hacall.ui.navigation

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Phone
import androidx.compose.material.icons.filled.Settings
import androidx.compose.ui.graphics.vector.ImageVector

sealed class Screen(
    val route: String,
    val title: String,
    val icon: ImageVector? = null,
    val isTopLevel: Boolean = false
) {
    object Home : Screen(
        route = "home",
        title = "Home",
        icon = Icons.Default.Home,
        isTopLevel = true
    )

    object History : Screen(
        route = "history",
        title = "Storico",
        icon = Icons.Default.History,
        isTopLevel = true
    )

    object Rules : Screen(
        route = "rules",
        title = "Regole",
        icon = Icons.AutoMirrored.Filled.List,
        isTopLevel = true
    )

    object NewRule : Screen(route = "new_rule", title = "Nuova regola")

    object Settings : Screen(
        route = "settings",
        title = "Impostazioni",
        icon = Icons.Default.Settings,
        isTopLevel = true
    )

    object ActiveCall : Screen(
        route = "active_call/{callId}?isIncoming={isIncoming}",
        title = "Chiamata",
        icon = Icons.Default.Phone,
        isTopLevel = false
    ) {
        fun createRoute(callId: String, isIncoming: Boolean = false): String {
            return "active_call/$callId?isIncoming=$isIncoming"
        }
    }

    object CallDetail : Screen(route = "history/{callId}", title = "Dettaglio") {
        fun createRoute(callId: String) = "history/$callId"
    }

    object Personas : Screen(route = "personas", title = "Persone")

    object SentinelEntities : Screen(route = "sentinel_entities", title = "Entità ignorate")

    object PersonaEdit : Screen(route = "persona_edit?personaId={personaId}", title = "Persona") {
        fun createRoute(id: String?) = if (id.isNullOrEmpty()) "persona_edit" else "persona_edit?personaId=$id"
    }

    companion object {
        val topLevelScreens = listOf(Home, History, Rules, Settings)
    }
}
