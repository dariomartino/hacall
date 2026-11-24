package com.dario.hacall.audio

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack

/** Call playback: 24 kHz mono PCM16 stream with a small buffer for low latency. */
class AudioTrackPlayer : PcmSink {

    @Volatile private var track: AudioTrack? = null

    override fun start() {
        val channel = AudioFormat.CHANNEL_OUT_MONO
        val encoding = AudioFormat.ENCODING_PCM_16BIT
        val minBuffer = AudioTrack.getMinBufferSize(SAMPLE_RATE, channel, encoding)
        track = AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
            )
            .setAudioFormat(
                AudioFormat.Builder().setSampleRate(SAMPLE_RATE).setChannelMask(channel).setEncoding(encoding).build()
            )
            // 2x the minimum: low latency without underruns on network jitter.
            .setBufferSizeInBytes(minBuffer * 2)
            .setTransferMode(AudioTrack.MODE_STREAM)
            .setPerformanceMode(AudioTrack.PERFORMANCE_MODE_LOW_LATENCY)
            .build()
            .also { it.play() }
    }

    override fun write(pcm: ByteArray) {
        track?.write(pcm, 0, pcm.size)
    }

    /** Barge-in: drop everything buffered right now. */
    override fun clear() {
        // Races with stop() on the playback thread at hangup; a failed flush then doesn't matter.
        runCatching {
            track?.run {
                pause()
                flush()
                play()
            }
        }
    }

    override fun stop() {
        val t = track ?: return
        track = null
        runCatching { t.stop() }
        t.release()
    }

    private companion object {
        const val SAMPLE_RATE = 24_000
    }
}
