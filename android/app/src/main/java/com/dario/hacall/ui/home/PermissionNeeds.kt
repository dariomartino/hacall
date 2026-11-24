package com.dario.hacall.ui.home

data class PermissionNeeds(
    val requestRecord: Boolean,
    val requestNotifications: Boolean,
    val showFullScreenCard: Boolean
)

/** Pure decision: what Home must still ask for, given the SDK level and current grants. */
fun permissionNeeds(sdk: Int, recordGranted: Boolean, notificationsGranted: Boolean, canFullScreen: Boolean) =
    PermissionNeeds(
        requestRecord = !recordGranted,
        requestNotifications = sdk >= 33 && !notificationsGranted,
        showFullScreenCard = sdk >= 34 && !canFullScreen
    )
