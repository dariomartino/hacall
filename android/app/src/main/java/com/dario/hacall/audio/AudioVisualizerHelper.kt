package com.dario.hacall.audio

import kotlin.math.cos
import kotlin.math.log10
import kotlin.math.sin
import kotlin.math.sqrt

object AudioVisualizerHelper {
    private const val MAX_AMPLITUDE = 32767.0
    private const val MIN_DB = -50.0 // Noise floor threshold
    private const val ALPHA = 0.35f // Exponential smoothing factor

    /**
     * Calculates Root Mean Square (RMS) amplitude from 16-bit PCM byte array (Little-Endian).
     */
    fun calculateRms(pcmBytes: ByteArray): Double {
        if (pcmBytes.size < 2) return 0.0
        val sampleCount = pcmBytes.size / 2
        var sumSquares = 0.0

        for (i in 0 until sampleCount) {
            val low = pcmBytes[i * 2].toInt() and 0xFF
            val high = pcmBytes[i * 2 + 1].toInt()
            val sample = (high shl 8) or low
            sumSquares += sample.toDouble() * sample.toDouble()
        }

        return sqrt(sumSquares / sampleCount)
    }

    /**
     * Converts RMS to Decibels (dB) relative to full scale.
     */
    fun rmsToDecibels(rms: Double): Double {
        if (rms <= 0.0) return MIN_DB
        val db = 20.0 * log10(rms / MAX_AMPLITUDE)
        return db.coerceIn(MIN_DB, 0.0)
    }

    /**
     * Normalizes PCM audio bytes directly to a float in range 0.0f .. 1.0f.
     */
    fun calculateNormalizedAmplitude(pcmBytes: ByteArray): Float {
        val rms = calculateRms(pcmBytes)
        if (rms.isNaN() || rms <= 0.0) return 0.0f
        val db = rmsToDecibels(rms)
        val normalized = ((db - MIN_DB) / (-MIN_DB)).toFloat()
        return if (normalized.isNaN() || normalized < 0.0f) 0.0f else normalized.coerceAtMost(1.0f)
    }

    /**
     * Smooths amplitude using exponential moving average.
     */
    fun smoothAmplitude(current: Float, previous: Float): Float {
        val safeCur = if (current.isNaN() || current < 0f) 0.0f else current.coerceAtMost(1.0f)
        val safePrev = if (previous.isNaN() || previous < 0f) 0.0f else previous.coerceAtMost(1.0f)
        return (ALPHA * safeCur + (1.0f - ALPHA) * safePrev).coerceIn(0.0f, 1.0f)
    }

    /**
     * Generates an array of visualizer bar heights (0.0 .. 1.0) with simulated dual sine frequency distribution.
     */
    fun generateWaveformBars(amplitude: Float, barCount: Int = 32, phase: Float = 0f): FloatArray {
        val bars = FloatArray(barCount)
        val safeAmp = if (amplitude.isNaN() || amplitude <= 0.01f) 0.0f else amplitude.coerceAtMost(1.0f)
        if (safeAmp <= 0.01f) {
            return bars.apply { fill(0.02f) } // Baseline idle noise
        }

        for (i in 0 until barCount) {
            val wave1 = sin(i.toDouble() / barCount * Math.PI * 2 + phase)
            val wave2 = cos(i.toDouble() / barCount * Math.PI * 4 + phase * 0.5)
            val combined = ((wave1 + wave2) / 2.0).coerceIn(0.0, 1.0).toFloat()
            bars[i] = (safeAmp * combined).coerceIn(0.05f, 1.0f)
        }
        return bars
    }
}
