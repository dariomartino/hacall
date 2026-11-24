package com.dario.hacall.data.preferences

import android.content.Context
import android.content.SharedPreferences
import androidx.datastore.core.DataStore
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKeys
import androidx.datastore.preferences.core.*
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map
import java.io.IOException

val Context.userDataStore: DataStore<Preferences> by preferencesDataStore(name = "user_preferences")

data class UserSettings(
    val fcmDeviceToken: String = "",
    val backendUrl: String = DEFAULT_BACKEND_URL,
    val defaultVoiceProfile: String = ""
)

const val DEFAULT_BACKEND_URL = "https://call.casadario.ovh"

interface DeviceKeyStore {
    fun get(): String?
    fun set(value: String?)
}

class SecureStoreUnavailableException(cause: Throwable) : Exception("secure store unavailable", cause)

/**
 * Self-healing: after a backup restore the prefs file can survive without its Keystore key.
 * Any failure deletes the file and behaves as unpaired, so the user just re-pairs.
 */
class EncryptedDeviceKeyStore(
    private val create: () -> SharedPreferences,
    private val deleteFile: () -> Unit
) : DeviceKeyStore {

    constructor(context: Context) : this(
        create = {
            // security-crypto 1.0.0 (stable) only has the deprecated MasterKeys API
            @Suppress("DEPRECATION")
            val alias = MasterKeys.getOrCreate(MasterKeys.AES256_GCM_SPEC)
            EncryptedSharedPreferences.create(
                FILE, alias, context,
                EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
            )
        },
        deleteFile = { context.deleteSharedPreferences(FILE) }
    )

    private var prefs: SharedPreferences? = null

    private fun open(): SharedPreferences = prefs ?: create().also { prefs = it }

    private fun heal() {
        prefs = null
        runCatching { deleteFile() }
    }

    @Synchronized
    override fun get(): String? = try {
        open().getString(KEY, null)
    } catch (e: Exception) {
        heal()
        null
    }

    @Synchronized
    override fun set(value: String?) {
        try {
            open().edit().putString(KEY, value).apply()
        } catch (e: Exception) {
            heal()
            try {
                open().edit().putString(KEY, value).apply()
            } catch (e2: Exception) {
                heal()
                throw SecureStoreUnavailableException(e2)
            }
        }
    }

    companion object {
        const val FILE = "device_secure"
        private const val KEY = "device_key"
    }
}

class UserPreferences(
    private val context: Context,
    private val keyStore: DeviceKeyStore = EncryptedDeviceKeyStore(context)
) {
    // May touch the Keystore: call off the main thread.
    var deviceKey: String?
        get() = keyStore.get()
        set(value) { keyStore.set(value) }

    companion object {
        val KEY_FCM_TOKEN = stringPreferencesKey("fcm_device_token")
        val KEY_BACKEND_URL = stringPreferencesKey("backend_url")
        val KEY_VOICE_PROFILE = stringPreferencesKey("default_voice_profile")
    }

    val userSettingsFlow: Flow<UserSettings> = context.userDataStore.data
        .catch { exception ->
            if (exception is IOException) {
                emit(emptyPreferences())
            } else {
                throw exception
            }
        }
        .map { prefs ->
            UserSettings(
                fcmDeviceToken = prefs[KEY_FCM_TOKEN] ?: "",
                backendUrl = prefs[KEY_BACKEND_URL] ?: DEFAULT_BACKEND_URL,
                defaultVoiceProfile = prefs[KEY_VOICE_PROFILE] ?: ""
            )
        }

    suspend fun updateFcmToken(token: String) {
        context.userDataStore.edit { prefs ->
            prefs[KEY_FCM_TOKEN] = token
        }
    }

    suspend fun updateBackendUrl(url: String) {
        context.userDataStore.edit { it[KEY_BACKEND_URL] = url }
    }

    suspend fun updateDefaultVoiceProfile(name: String) {
        context.userDataStore.edit { it[KEY_VOICE_PROFILE] = name }
    }
}
