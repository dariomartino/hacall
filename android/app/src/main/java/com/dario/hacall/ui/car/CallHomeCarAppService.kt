package com.dario.hacall.ui.car

import android.content.Context
import android.content.Intent
import androidx.car.app.CarAppService
import androidx.car.app.Screen
import androidx.car.app.Session
import androidx.car.app.validation.HostValidator

internal fun carHostValidator(context: Context): HostValidator =
    HostValidator.Builder(context)
        .addAllowedHosts(androidx.car.app.R.array.hosts_allowlist_sample)
        .build()

/** Android Auto entry point: one "Chiama casa" screen. */
class CallHomeCarAppService : CarAppService() {
    // Always the allowlist: the debug APK is the one in daily use, and any app bound to this
    // service could place a real call home. The DHU connects through Android Auto, which is listed.
    override fun createHostValidator(): HostValidator = carHostValidator(applicationContext)

    override fun onCreateSession(): Session = object : Session() {
        override fun onCreateScreen(intent: Intent): Screen = CallHomeScreen(carContext)
    }
}
