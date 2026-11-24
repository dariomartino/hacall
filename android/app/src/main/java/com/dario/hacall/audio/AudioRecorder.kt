package com.dario.hacall.audio

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import java.util.concurrent.atomic.AtomicBoolean

class AudioRecorder(private val context: Context? = null) {
    companion object {
        const val SAMPLE_RATE = 16000
        const val CHANNEL_CONFIG = AudioFormat.CHANNEL_IN_MONO
        const val AUDIO_FORMAT = AudioFormat.ENCODING_PCM_16BIT
        const val CHUNK_SIZE_BYTES = 1024 // 512 samples = 32ms
    }

    private var audioRecord: AudioRecord? = null
    private var aec: AcousticEchoCanceler? = null
    private var ns: NoiseSuppressor? = null
    private val isRecording = AtomicBoolean(false)
    private val isMuted = AtomicBoolean(false)

    fun setMuted(muted: Boolean) {
        isMuted.set(muted)
    }

    fun isRecording(): Boolean = isRecording.get()

    @SuppressLint("MissingPermission")
    fun startRecording(): Flow<ByteArray> = flow {
        val minBufferSize = AudioRecord.getMinBufferSize(SAMPLE_RATE, CHANNEL_CONFIG, AUDIO_FORMAT)
        val bufferSize = maxOf(minBufferSize, CHUNK_SIZE_BYTES * 2)

        audioRecord = AudioRecord(
            MediaRecorder.AudioSource.VOICE_COMMUNICATION,
            SAMPLE_RATE,
            CHANNEL_CONFIG,
            AUDIO_FORMAT,
            bufferSize
        )

        if (audioRecord?.state != AudioRecord.STATE_INITIALIZED) {
            throw IllegalStateException("AudioRecord initialization failed")
        }

        val audioSessionId = audioRecord!!.audioSessionId
        try {
            if (AcousticEchoCanceler.isAvailable()) {
                aec = AcousticEchoCanceler.create(audioSessionId)?.apply { enabled = true }
            }
        } catch (e: Exception) {
            e.printStackTrace()
        }

        try {
            if (NoiseSuppressor.isAvailable()) {
                ns = NoiseSuppressor.create(audioSessionId)?.apply { enabled = true }
            }
        } catch (e: Exception) {
            e.printStackTrace()
        }

        audioRecord!!.startRecording()
        isRecording.set(true)

        val buffer = ByteArray(CHUNK_SIZE_BYTES)
        val silentBuffer = ByteArray(CHUNK_SIZE_BYTES)

        try {
            while (isRecording.get() && currentCoroutineContext().isActive) {
                val bytesRead = audioRecord!!.read(buffer, 0, buffer.size)
                if (bytesRead > 0) {
                    if (isMuted.get()) {
                        emit(silentBuffer.copyOf(bytesRead))
                    } else {
                        emit(buffer.copyOf(bytesRead))
                    }
                } else if (bytesRead < 0) {
                    break
                }
            }
        } finally {
            stopRecordingInternal()
        }
    }.flowOn(Dispatchers.IO)

    fun stopRecording() {
        isRecording.set(false)
        stopRecordingInternal()
    }

    private fun stopRecordingInternal() {
        try {
            audioRecord?.let {
                if (it.recordingState == AudioRecord.RECORDSTATE_RECORDING) {
                    it.stop()
                }
                it.release()
            }
            aec?.release()
            ns?.release()
        } catch (e: Exception) {
            e.printStackTrace()
        } finally {
            audioRecord = null
            aec = null
            ns = null
        }
    }
}
