package com.dario.hacall

import android.app.Application
import com.dario.hacall.data.local.AppDatabase
import com.dario.hacall.data.persona.PersonaRepository
import com.dario.hacall.data.preferences.UserPreferences
import com.dario.hacall.service.CallNotificationManager
import com.dario.hacall.service.CarTelecom
import com.dario.hacall.service.HACallConnectionService

class HACallApp : Application() {

    companion object {
        lateinit var instance: HACallApp
            private set
        lateinit var database: AppDatabase
            private set
        lateinit var userPreferences: UserPreferences
            private set
        lateinit var personaRepository: PersonaRepository
            private set
    }

    override fun onCreate() {
        super.onCreate()
        instance = this
        database = AppDatabase.getInstance(this)
        userPreferences = UserPreferences(this)
        personaRepository = PersonaRepository(database.personaDao())

        CallNotificationManager.getInstance(this).createNotificationChannels()
        try {
            HACallConnectionService.registerPhoneAccount(this)
        } catch (e: Exception) {
            e.printStackTrace()
        }
        CarTelecom.init(this)
    }
}
