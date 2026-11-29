package com.dario.hacall.ui.navigation

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.*
import androidx.navigation.navArgument
import com.dario.hacall.ui.call.ActiveCallScreen
import com.dario.hacall.ui.history.CallDetailScreen
import com.dario.hacall.ui.history.CallHistoryScreen
import com.dario.hacall.ui.home.HomeScreen
import com.dario.hacall.ui.personas.PersonaEditScreen
import com.dario.hacall.ui.personas.PersonasScreen
import com.dario.hacall.ui.personas.PersonasViewModel
import com.dario.hacall.ui.rules.NewRuleScreen
import com.dario.hacall.ui.rules.RulesScreen
import com.dario.hacall.ui.sentinel.SentinelEntitiesScreen
import com.dario.hacall.ui.settings.SettingsScreen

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
            composable(Screen.Home.route) {
                HomeScreen(
                    onOpenCall = { navController.navigate(Screen.CallDetail.createRoute(it)) },
                    onNavigateToPersonas = { navController.navigate(Screen.Personas.route) },
                    onNavigateToSettings = { navController.navigate(Screen.Settings.route) }
                )
            }

            composable(Screen.History.route) {
                CallHistoryScreen(onOpenCall = { navController.navigate(Screen.CallDetail.createRoute(it)) })
            }
            composable(
                route = Screen.CallDetail.route,
                arguments = listOf(navArgument("callId") { type = NavType.StringType })
            ) { entry ->
                CallDetailScreen(entry.arguments?.getString("callId") ?: "", onBack = { navController.popBackStack() })
            }

            composable(Screen.Rules.route) { entry ->
                val created by entry.savedStateHandle.getStateFlow("ruleCreated", false).collectAsState()
                RulesScreen(
                    justCreated = created,
                    onCreatedShown = { entry.savedStateHandle["ruleCreated"] = false },
                    onNew = { navController.navigate(Screen.NewRule.route) }
                )
            }
            composable(Screen.NewRule.route) {
                NewRuleScreen(
                    onBack = { navController.popBackStack() },
                    onCreated = {
                        navController.previousBackStackEntry?.savedStateHandle?.set("ruleCreated", true)
                        navController.popBackStack()
                    }
                )
            }

            // 5. Settings Screen
            composable(Screen.Settings.route) {
                SettingsScreen(
                    onNavigateToPersonas = { navController.navigate(Screen.Personas.route) },
                    onNavigateToSentinelEntities = { navController.navigate(Screen.SentinelEntities.route) }
                )
            }

            composable(Screen.SentinelEntities.route) {
                SentinelEntitiesScreen(onBack = { navController.popBackStack() })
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
        }
    }
}
