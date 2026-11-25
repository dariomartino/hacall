package com.dario.hacall.ui.alert

import android.app.Activity
import android.app.AlertDialog
import android.os.Bundle
import com.dario.hacall.service.AlertActionReceiver
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/** Dialog-themed: asks for confirmation, then sends `suppress`. */
class SuppressConfirmActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val requestId = intent.getStringExtra(AlertActionReceiver.EXTRA_REQUEST_ID)
        if (requestId == null) { finish(); return }
        val app = applicationContext
        AlertDialog.Builder(this)
            .setTitle("Non segnalare più")
            .setMessage("Non vuoi più ricevere segnalazioni di questo tipo?")
            .setPositiveButton("Conferma") { _, _ ->
                CoroutineScope(Dispatchers.IO).launch { AlertActionReceiver.respond(app, requestId, "suppress") }
            }
            .setNegativeButton("Annulla", null)
            .setOnDismissListener { finish() }
            .show()
    }
}
