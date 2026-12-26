package com.dario.hacall.ui.car

import android.media.MediaDescription
import android.media.MediaMetadata
import android.media.browse.MediaBrowser.MediaItem
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.os.Build
import android.os.Bundle
import android.service.media.MediaBrowserService
import androidx.car.app.HostInfo
import com.dario.hacall.R
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel

private const val ROOT = "root"
private const val TAB = "casa"
const val CAR_CALL_HOME = "call_home"
const val CAR_HANG_UP = "hang_up"

/** The only row of the list: the id Android Auto sends back when Dario taps it, and its title. */
fun carMediaRow(view: CarCallView): Pair<String, String> =
    if (view.hangup) CAR_HANG_UP to "Riattacca" else CAR_CALL_HOME to "Chiama casa"

/**
 * The "Chiama casa" icon in the car for a sideloaded app: Android Auto's "Unknown sources" option
 * admits media apps but not Car App Library ones. No media is played: tapping the row places the call.
 */
class CallHomeMediaService : MediaBrowserService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var session: MediaSession
    private lateinit var caller: CarCaller

    // Only taps act. Android Auto sends onPlay by itself to resume the last media app when the phone
    // connects, and steering-wheel keys send play/pause: none of them may place or end a call.
    private val callback = object : MediaSession.Callback() {
        override fun onPlayFromMediaId(mediaId: String?, extras: Bundle?) = act(mediaId)
        override fun onCustomAction(action: String, extras: Bundle?) = act(action)
    }

    override fun onCreate() {
        super.onCreate()
        session = MediaSession(this, "CallHome").apply { setCallback(callback) }
        sessionToken = session.sessionToken
        caller = CarCaller(this, scope, ::refresh)
        refresh()
    }

    override fun onDestroy() {
        caller.close()
        scope.cancel()
        session.release()
        super.onDestroy()
    }

    /** Any app can bind to this service: only the car hosts may see it, as it places real calls. */
    override fun onGetRoot(clientPackageName: String, clientUid: Int, rootHints: Bundle?): BrowserRoot? =
        if (allowed(clientPackageName, clientUid)) BrowserRoot(ROOT, null) else null

    override fun onLoadChildren(parentId: String, result: Result<MutableList<MediaItem>>) {
        result.sendResult(
            when (parentId) {
                // Android Auto wants tabs, not playable rows, at the root.
                ROOT -> mutableListOf(MediaItem(describe(TAB, "Casa", null), MediaItem.FLAG_BROWSABLE))
                TAB -> {
                    val (id, title) = carMediaRow(caller.view)
                    mutableListOf(MediaItem(describe(id, title, caller.view.message), MediaItem.FLAG_PLAYABLE))
                }
                else -> mutableListOf()
            }
        )
    }

    private fun describe(id: String, title: String, subtitle: String?) =
        MediaDescription.Builder().setMediaId(id).setTitle(title).setSubtitle(subtitle).build()

    private fun allowed(packageName: String, uid: Int) =
        // The validator throws when the uid is not the package's own: that caller is refused too.
        runCatching { carHostValidator(this).isValidHost(HostInfo(packageName, uid)) }.getOrDefault(false)

    private fun act(id: String?) {
        // The session is visible to other apps too (notification listeners): check who is asking.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) return
        val from = session.currentControllerInfo
        if (!allowed(from.packageName, from.uid)) return
        when (id) {
            CAR_CALL_HOME -> caller.callHome()
            CAR_HANG_UP -> caller.hangUp()
        }
    }

    private fun refresh() {
        val view = caller.view
        val state = PlaybackState.Builder()
            .setActions(PlaybackState.ACTION_PLAY_FROM_MEDIA_ID)
            .setState(
                if (view.hangup) PlaybackState.STATE_PLAYING else PlaybackState.STATE_STOPPED,
                PlaybackState.PLAYBACK_POSITION_UNKNOWN, 0f
            )
        val (id, title) = carMediaRow(view)
        state.addCustomAction(id, title, if (view.hangup) R.drawable.ic_call_end else R.drawable.ic_call)
        session.setPlaybackState(state.build())
        session.setMetadata(
            MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, view.message)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, "Chiama casa")
                .build()
        )
        session.isActive = view.hangup
        notifyChildrenChanged(TAB)
    }
}
