package com.dario.hacall.ui.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.Context
import android.widget.RemoteViews
import com.dario.hacall.R
import com.dario.hacall.ui.call.ActiveCallActivity

/** Home-screen "Chiama casa": one tap opens the call screen and calls home (pairing is checked there). */
class CallHomeWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        val tap = PendingIntent.getActivity(
            context, 0, ActiveCallActivity.outgoingCallIntent(context),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val views = RemoteViews(context.packageName, R.layout.widget_call_home).apply {
            setOnClickPendingIntent(R.id.widget_call_home, tap)
        }
        manager.updateAppWidget(ids, views)
    }
}
