package com.dario.hacall.ui.call

import android.media.AudioManager
import android.media.ToneGenerator
import android.util.Log

/** The "tuu… tuu…" heard while an outgoing call is placed. */
interface Ringback {
    fun ring(ms: Int)
    fun stop()
}

/** Ringback on the voice-call stream; silent if the device has no tone generator to give. */
class ToneRingback : Ringback {
    private var tone: ToneGenerator? = try {
        ToneGenerator(AudioManager.STREAM_VOICE_CALL, 80)
    } catch (e: RuntimeException) {
        Log.w("Ringback", "no tone generator", e)
        null
    }

    override fun ring(ms: Int) {
        tone?.startTone(ToneGenerator.TONE_SUP_RINGTONE, ms)
    }

    override fun stop() {
        tone?.run { stopTone(); release() }
        tone = null
    }
}
