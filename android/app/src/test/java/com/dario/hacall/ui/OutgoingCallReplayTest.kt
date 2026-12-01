package com.dario.hacall.ui

import android.content.Intent
import android.os.Bundle
import androidx.test.core.app.ApplicationProvider
import com.dario.hacall.ui.call.ActiveCallActivity
import com.google.common.truth.Truth.assertThat
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

/** A replayed "Chiama casa" intent (Recents, restore after process death) must not place a second call. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class OutgoingCallReplayTest {

    private fun outgoing() = ActiveCallActivity.outgoingCallIntent(ApplicationProvider.getApplicationContext())

    private fun assertSentHome(activity: ActiveCallActivity) {
        assertThat(activity.isFinishing).isTrue()
        assertThat(shadowOf(activity).nextStartedActivity.component?.className).isEqualTo(MainActivity::class.java.name)
    }

    @Test
    fun launchedFromRecentsGoesHome() {
        val intent = outgoing().addFlags(Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY)
        assertSentHome(Robolectric.buildActivity(ActiveCallActivity::class.java, intent).create().get())
    }

    @Test
    fun restoredAfterProcessDeathGoesHome() {
        assertSentHome(Robolectric.buildActivity(ActiveCallActivity::class.java, outgoing()).create(Bundle()).get())
    }
}
