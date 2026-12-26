package com.dario.hacall.ui.car

import android.app.Application
import android.os.Looper
import com.google.common.truth.Truth.assertThat
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], application = Application::class)
class CallHomeMediaServiceTest {

    @Test
    fun rowCallsWhenIdleAndHangsUpDuringACall() {
        assertThat(carMediaRow(CarCallView("x", hangup = false)).first).isEqualTo(CAR_CALL_HOME)
        assertThat(carMediaRow(CarCallView("x", hangup = true)).first).isEqualTo(CAR_HANG_UP)
    }

    @Test
    fun startsAndStopsWithoutCrashing() {
        // A coroutine's crash reaches only the thread's handler: the test must look for it.
        val crashes = mutableListOf<Throwable>()
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { _, e -> crashes += e }
        try {
            val controller = Robolectric.buildService(CallHomeMediaService::class.java).create()
            shadowOf(Looper.getMainLooper()).idle()
            controller.destroy()
        } finally {
            Thread.setDefaultUncaughtExceptionHandler(previous)
        }
        assertThat(crashes).isEmpty()
    }

    @Test
    fun unknownAppsGetNoRoot() {
        val controller = Robolectric.buildService(CallHomeMediaService::class.java).create()
        val service = controller.get()
        assertThat(service.onGetRoot("com.evil.app", 12345, null)).isNull()
        assertThat(service.onGetRoot("com.google.android.projection.gearhead", 12345, null)).isNull() // name alone is not enough
        controller.destroy()
    }

    @Test
    fun autoplayAndMediaKeysDoNothing() {
        // Android Auto calls onPlay on its own when the phone connects: only the two tap callbacks may exist.
        val overridden = Class.forName("com.dario.hacall.ui.car.CallHomeMediaService\$callback\$1")
            .declaredMethods.map { it.name }.filter { it.startsWith("on") }.toSet()
        assertThat(overridden).containsExactly("onPlayFromMediaId", "onCustomAction")
    }
}
