package com.dario.hacall.audio

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.isActive

/** Microphone capture for calls: 16 kHz mono PCM16 in 20 ms frames, with AEC/NS when the device has them. */
class AudioRecorder : PcmSource {

    // RECORD_AUDIO is checked before the call service starts.
    @SuppressLint("MissingPermission")
    override fun frames(): Flow<ByteArray> = flow {
        val channel = AudioFormat.CHANNEL_IN_MONO
        val encoding = AudioFormat.ENCODING_PCM_16BIT
        val minBuffer = AudioRecord.getMinBufferSize(SAMPLE_RATE, channel, encoding)
        val record = AudioRecord(
            MediaRecorder.AudioSource.VOICE_COMMUNICATION, SAMPLE_RATE, channel, encoding,
            maxOf(minBuffer, UPLINK_FRAME_BYTES * 4)
        )
        if (record.state != AudioRecord.STATE_INITIALIZED) {
            record.release()
            error("AudioRecord init failed")
        }
        val session = record.audioSessionId
        val aec = runCatching {
            if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(session)?.apply { enabled = true } else null
        }.getOrNull()
        val ns = runCatching {
            if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(session)?.apply { enabled = true } else null
        }.getOrNull()
        try {
            record.startRecording()
            val buf = ByteArray(UPLINK_FRAME_BYTES)
            while (currentCoroutineContext().isActive) {
                val n = record.read(buf, 0, buf.size)
                if (n < 0) error("AudioRecord read failed: $n")
                if (n > 0) emit(buf.copyOf(n))
            }
        } finally {
            runCatching { record.stop() }
            record.release()
            aec?.release()
            ns?.release()
        }
    }.flowOn(Dispatchers.IO)

    private companion object {
        const val SAMPLE_RATE = 16_000
    }
}
