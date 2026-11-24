package com.dario.hacall.data.preferences

import android.content.Context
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
    val haServerUrl: String = "http://homeassistant.local:8123",
    val haAccessToken: String = "",
    val fcmDeviceToken: String = "",
    val aiProvider: String = "gemini",
    val geminiApiKey: String = "",
    val openaiApiKey: String = "",
    val claudeApiKey: String = "",
    val localModelUrl: String = "http://localhost:11434",
    val audioSampleRate: Int = 16000,
    val useLocalStt: Boolean = false,
    val useLocalTts: Boolean = false,
    val vibrationEnabled: Boolean = true,
    val backendUrl: String = DEFAULT_BACKEND_URL,
    val defaultVoiceProfile: String = ""
)

const val DEFAULT_BACKEND_URL = "https://call.casadario.ovh"

interface DeviceKeyStore {
    var deviceKey: String?
}

class EncryptedDeviceKeyStore(context: Context) : DeviceKeyStore {
    private val prefs by lazy {
        // security-crypto 1.0.0 (stable) only has the deprecated MasterKeys API
        @Suppress("DEPRECATION")
        val alias = MasterKeys.getOrCreate(MasterKeys.AES256_GCM_SPEC)
        EncryptedSharedPreferences.create(
            "device_secure", alias, context,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }
    override var deviceKey: String?
        get() = prefs.getString("device_key", null)
        set(value) = prefs.edit().putString("device_key", value).apply()
}

class UserPreferences(
    private val context: Context,
    private val keyStore: DeviceKeyStore = EncryptedDeviceKeyStore(context)
) {
    var deviceKey: String?
        get() = keyStore.deviceKey
        set(value) { keyStore.deviceKey = value }

    companion object {
        val KEY_HA_URL = stringPreferencesKey("ha_server_url")
        val KEY_HA_TOKEN = stringPreferencesKey("ha_access_token")
        val KEY_FCM_TOKEN = stringPreferencesKey("fcm_device_token")
        val KEY_AI_PROVIDER = stringPreferencesKey("ai_provider")
        val KEY_GEMINI_KEY = stringPreferencesKey("gemini_api_key")
        val KEY_OPENAI_KEY = stringPreferencesKey("openai_api_key")
        val KEY_CLAUDE_KEY = stringPreferencesKey("claude_api_key")
        val KEY_LOCAL_URL = stringPreferencesKey("local_model_url")
        val KEY_SAMPLE_RATE = intPreferencesKey("audio_sample_rate")
        val KEY_LOCAL_STT = booleanPreferencesKey("use_local_stt")
        val KEY_LOCAL_TTS = booleanPreferencesKey("use_local_tts")
        val KEY_BACKEND_URL = stringPreferencesKey("backend_url")
        val KEY_VOICE_PROFILE = stringPreferencesKey("default_voice_profile")
        val KEY_VIBRATION = booleanPreferencesKey("vibration_enabled")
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
                haServerUrl = prefs[KEY_HA_URL] ?: "http://homeassistant.local:8123",
                haAccessToken = prefs[KEY_HA_TOKEN] ?: "",
                fcmDeviceToken = prefs[KEY_FCM_TOKEN] ?: "",
                aiProvider = prefs[KEY_AI_PROVIDER] ?: "gemini",
                geminiApiKey = prefs[KEY_GEMINI_KEY] ?: "",
                openaiApiKey = prefs[KEY_OPENAI_KEY] ?: "",
                claudeApiKey = prefs[KEY_CLAUDE_KEY] ?: "",
                localModelUrl = prefs[KEY_LOCAL_URL] ?: "http://localhost:11434",
                audioSampleRate = prefs[KEY_SAMPLE_RATE] ?: 16000,
                useLocalStt = prefs[KEY_LOCAL_STT] ?: false,
                useLocalTts = prefs[KEY_LOCAL_TTS] ?: false,
                vibrationEnabled = prefs[KEY_VIBRATION] ?: true,
                backendUrl = prefs[KEY_BACKEND_URL] ?: DEFAULT_BACKEND_URL,
                defaultVoiceProfile = prefs[KEY_VOICE_PROFILE] ?: ""
            )
        }

    suspend fun updateHaConnection(url: String, token: String) {
        context.userDataStore.edit { prefs ->
            prefs[KEY_HA_URL] = url
            prefs[KEY_HA_TOKEN] = token
        }
    }

    suspend fun updateFcmToken(token: String) {
        context.userDataStore.edit { prefs ->
            prefs[KEY_FCM_TOKEN] = token
        }
    }

    suspend fun updateAiProvider(provider: String, apiKey: String) {
        context.userDataStore.edit { prefs ->
            prefs[KEY_AI_PROVIDER] = provider
            when (provider.lowercase()) {
                "gemini" -> prefs[KEY_GEMINI_KEY] = apiKey
                "openai" -> prefs[KEY_OPENAI_KEY] = apiKey
                "claude" -> prefs[KEY_CLAUDE_KEY] = apiKey
                "local" -> prefs[KEY_LOCAL_URL] = apiKey
            }
        }
    }

    suspend fun updateAudioSettings(useLocalStt: Boolean, useLocalTts: Boolean, vibration: Boolean) {
        context.userDataStore.edit { prefs ->
            prefs[KEY_LOCAL_STT] = useLocalStt
            prefs[KEY_LOCAL_TTS] = useLocalTts
            prefs[KEY_VIBRATION] = vibration
        }
    }

    suspend fun updateBackendUrl(url: String) {
        context.userDataStore.edit { it[KEY_BACKEND_URL] = url }
    }

    suspend fun updateDefaultVoiceProfile(name: String) {
        context.userDataStore.edit { it[KEY_VOICE_PROFILE] = name }
    }
}
