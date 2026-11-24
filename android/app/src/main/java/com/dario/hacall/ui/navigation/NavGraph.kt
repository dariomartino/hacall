package com.dario.hacall.ui.navigation

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.*
import androidx.navigation.navArgument
import com.dario.hacall.ui.actions.ActionsScreen
import com.dario.hacall.ui.call.ActiveCallScreen
import com.dario.hacall.ui.history.CallHistoryScreen
import com.dario.hacall.ui.home.HomeScreen
import com.dario.hacall.ui.personas.PersonaEditScreen
import com.dario.hacall.ui.personas.PersonasScreen
import com.dario.hacall.ui.personas.PersonasViewModel
import com.dario.hacall.ui.settings.SettingsScreen
import com.dario.hacall.ui.triggers.TriggerListScreen
import com.dario.hacall.ui.triggers.TriggerWizardScreen

@Composable
fun NavGraph(
    navController: NavHostController = rememberNavController()
) {
    val navBackStackEntry by navController.currentBackStackEntryAsState()
    val currentDestination = navBackStackEntry?.destination
    val currentRoute = currentDestination?.route

    val isTopLevelRoute = Screen.topLevelScreens.any { screen ->
        currentRoute == screen.route
    }

    // Shared by list and editor so the editor sees the loaded rows.
    val personasVm: PersonasViewModel = androidx.lifecycle.viewmodel.compose.viewModel()

    Scaffold(
        bottomBar = {
            AnimatedVisibility(
                visible = isTopLevelRoute,
                enter = slideInVertically(initialOffsetY = { it }),
                exit = slideOutVertically(targetOffsetY = { it })
            ) {
                NavigationBar {
                    Screen.topLevelScreens.forEach { screen ->
                        val selected = currentRoute == screen.route
                        NavigationBarItem(
                            selected = selected,
                            onClick = {
                                if (currentRoute != screen.route) {
                                    navController.navigate(screen.route) {
                                        popUpTo(navController.graph.findStartDestination().id) {
                                            saveState = true
                                        }
                                        launchSingleTop = true
                                        restoreState = true
                                    }
                                }
                            },
                            icon = {
                                screen.icon?.let { icon ->
                                    Icon(imageVector = icon, contentDescription = screen.title)
                                }
                            },
                            label = { Text(screen.title) }
                        )
                    }
                }
            }
        }
    ) { paddingValues ->
        NavHost(
            navController = navController,
            startDestination = Screen.Home.route,
            modifier = Modifier.padding(paddingValues)
        ) {
            // 1. Home Screen
            composable(Screen.Home.route) {
                HomeScreen(
                    onNavigateToCall = { callId ->
                        navController.navigate(Screen.ActiveCall.createRoute(callId, isIncoming = false))
                    },
                    onNavigateToTriggers = {
                        navController.navigate(Screen.Triggers.route)
                    },
                    onNavigateToHistory = {
                        navController.navigate(Screen.History.route)
                    }
                )
            }

            // 2. Triggers Screen
            composable(Screen.Triggers.route) {
                TriggerListScreen(
                    onNavigateToWizard = { triggerId ->
                        navController.navigate(Screen.TriggerWizard.createRoute(triggerId))
                    }
                )
            }

            // 3. Actions Screen
            composable(Screen.Actions.route) {
                ActionsScreen()
            }

            // 4. History Screen
            composable(Screen.History.route) {
                CallHistoryScreen()
            }

            // 5. Settings Screen
            composable(Screen.Settings.route) {
                SettingsScreen(onNavigateToPersonas = { navController.navigate(Screen.Personas.route) })
            }

            composable(Screen.Personas.route) {
                PersonasScreen(
                    viewModel = personasVm,
                    onBack = { navController.popBackStack() },
                    onEdit = { navController.navigate(Screen.PersonaEdit.createRoute(it)) }
                )
            }
            composable(
                route = Screen.PersonaEdit.route,
                arguments = listOf(navArgument("personaId") { type = NavType.StringType; nullable = true; defaultValue = null })
            ) { entry ->
                PersonaEditScreen(personasVm, entry.arguments?.getString("personaId")) { navController.popBackStack() }
            }

            // 6. Active Call Screen
            composable(
                route = Screen.ActiveCall.route,
                arguments = listOf(
                    navArgument("callId") {
                        type = NavType.StringType
                    },
                    navArgument("isIncoming") {
                        type = NavType.BoolType
                        defaultValue = false
                    }
                )
            ) { backStackEntry ->
                val callId = backStackEntry.arguments?.getString("callId") ?: ""
                val isIncoming = backStackEntry.arguments?.getBoolean("isIncoming") ?: false

                ActiveCallScreen(
                    callId = callId,
                    isIncoming = isIncoming,
                    onCallEnded = {
                        navController.popBackStack()
                    }
                )
            }

            // 7. Trigger Wizard Screen
            composable(
                route = Screen.TriggerWizard.route,
                arguments = listOf(
                    navArgument("triggerId") {
                        type = NavType.StringType
                        nullable = true
                        defaultValue = null
                    }
                )
            ) { backStackEntry ->
                val triggerId = backStackEntry.arguments?.getString("triggerId")

                TriggerWizardScreen(
                    triggerId = triggerId,
                    onNavigateBack = {
                        navController.popBackStack()
                    }
                )
            }
        }
    }
}
