package com.dario.hacall.ui

import com.dario.hacall.ui.home.MicCard
import com.dario.hacall.ui.home.micCard
import com.dario.hacall.ui.home.permissionNeeds
import com.google.common.truth.Truth.assertThat
import org.junit.Test

class PermissionNeedsTest {
    @Test fun api26OnlyNeedsMicrophone() {
        val n = permissionNeeds(26, recordGranted = false, notificationsGranted = false, canFullScreen = false)
        assertThat(n.requestRecord).isTrue()
        assertThat(n.requestNotifications).isFalse()
        assertThat(n.showFullScreenCard).isFalse()
    }

    @Test fun api33AsksNotificationsButNoFullScreenCard() {
        val n = permissionNeeds(33, true, false, false)
        assertThat(n.requestRecord).isFalse()
        assertThat(n.requestNotifications).isTrue()
        assertThat(n.showFullScreenCard).isFalse()
    }

    @Test fun api34ShowsFullScreenCardOnlyWhenNotAllowed() {
        assertThat(permissionNeeds(34, true, true, false).showFullScreenCard).isTrue()
        assertThat(permissionNeeds(34, true, true, true).showFullScreenCard).isFalse()
    }

    @Test fun allGrantedNeedsNothing() {
        val n = permissionNeeds(34, true, true, true)
        assertThat(n.requestRecord || n.requestNotifications || n.showFullScreenCard).isFalse()
    }

    @Test fun micCardHiddenWhenGrantedOrDialogStillShown() {
        assertThat(micCard(recordGranted = true, rationaleDismissed = true, askedBefore = true, showRationale = false))
            .isEqualTo(MicCard.HIDDEN)
        assertThat(micCard(recordGranted = false, rationaleDismissed = false, askedBefore = false, showRationale = false))
            .isEqualTo(MicCard.HIDDEN)
    }

    @Test fun micCardRequestsAgainWhileSystemStillAsks() {
        assertThat(micCard(false, rationaleDismissed = true, askedBefore = false, showRationale = false))
            .isEqualTo(MicCard.REQUEST)
        assertThat(micCard(false, rationaleDismissed = true, askedBefore = true, showRationale = true))
            .isEqualTo(MicCard.REQUEST)
    }

    @Test fun micCardOpensSettingsWhenPermanentlyDenied() {
        assertThat(micCard(false, rationaleDismissed = true, askedBefore = true, showRationale = false))
            .isEqualTo(MicCard.OPEN_SETTINGS)
    }
}
