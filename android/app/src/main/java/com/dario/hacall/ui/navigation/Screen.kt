package com.dario.hacall.ui.navigation

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Bolt
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.NotificationsActive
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

    object Triggers : Screen(
        route = "triggers",
        title = "Trigger",
        icon = Icons.Default.NotificationsActive,
        isTopLevel = true
    )

    object Actions : Screen(
        route = "actions",
        title = "Azioni",
        icon = Icons.Default.Bolt,
        isTopLevel = true
    )

    object History : Screen(
        route = "history",
        title = "Storico",
        icon = Icons.Default.History,
        isTopLevel = true
    )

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

    object TriggerWizard : Screen(
        route = "trigger_wizard?triggerId={triggerId}",
        title = "Wizard Trigger",
        isTopLevel = false
    ) {
        fun createRoute(triggerId: String? = null): String {
            return if (!triggerId.isNullOrEmpty()) {
                "trigger_wizard?triggerId=$triggerId"
            } else {
                "trigger_wizard"
            }
        }
    }

    object Personas : Screen(route = "personas", title = "Persone")

    object PersonaEdit : Screen(route = "persona_edit?personaId={personaId}", title = "Persona") {
        fun createRoute(id: String?) = if (id.isNullOrEmpty()) "persona_edit" else "persona_edit?personaId=$id"
    }

    companion object {
        val topLevelScreens = listOf(Home, Triggers, Actions, History, Settings)
    }
}
