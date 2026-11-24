package com.dario.hacall.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import com.dario.hacall.data.preferences.EncryptedDeviceKeyStore
import com.dario.hacall.data.preferences.SecureStoreUnavailableException
import com.google.common.truth.Truth.assertThat
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class DeviceKeyStoreTest {
    private val plain = ApplicationProvider.getApplicationContext<Context>()
        .getSharedPreferences("plain_test", Context.MODE_PRIVATE)

    @Test
    fun brokenKeystoreHealsAndReturnsNull() {
        var deleted = 0
        var calls = 0
        val store = EncryptedDeviceKeyStore(
            create = { if (calls++ == 0) throw IllegalStateException("keystore key lost") else plain },
            deleteFile = { deleted++ }
        )
        assertThat(store.get()).isNull()
        assertThat(deleted).isEqualTo(1)
        store.set("k")
        assertThat(store.get()).isEqualTo("k")
    }

    @Test
    fun setHealsWhenCreateFailsOnce() {
        var calls = 0
        var deleted = 0
        val store = EncryptedDeviceKeyStore(
            create = { if (calls++ == 0) throw IllegalStateException("x") else plain },
            deleteFile = { deleted++ }
        )
        store.set("k2")
        assertThat(deleted).isEqualTo(1)
        assertThat(store.get()).isEqualTo("k2")
    }

    @Test
    fun persistentFailureThrowsMappedExceptionNotCrash() {
        var deleted = 0
        val store = EncryptedDeviceKeyStore(
            create = { throw IllegalStateException("always") },
            deleteFile = { deleted++ }
        )
        assertThat(store.get()).isNull()
        val e = runCatching { store.set("k") }.exceptionOrNull()
        assertThat(e).isInstanceOf(SecureStoreUnavailableException::class.java)
        assertThat(deleted).isAtLeast(2)
    }
}
