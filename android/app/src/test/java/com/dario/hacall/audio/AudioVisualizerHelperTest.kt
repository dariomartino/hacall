package com.dario.hacall.audio

import com.google.common.truth.Truth.assertThat
import org.junit.Test

class AudioVisualizerHelperTest {

    @Test
    fun testSilenceProducesZeroDecibels() {
        val silenceBuffer = ByteArray(1024) { 0 }
        val amplitude = AudioVisualizerHelper.calculateNormalizedAmplitude(silenceBuffer)
        assertThat(amplitude).isWithin(0.01f).of(0.0f)
    }

    @Test
    fun testMaxAmplitudeProducesNormalizedOne() {
        val maxBuffer = ByteArray(1024)
        val maxShort = Short.MAX_VALUE // 32767
        val b1 = (maxShort.toInt() and 0xFF).toByte()
        val b2 = ((maxShort.toInt() shr 8) and 0xFF).toByte()
        for (i in 0 until 1024 step 2) {
            maxBuffer[i] = b1
            maxBuffer[i + 1] = b2
        }
        val amplitude = AudioVisualizerHelper.calculateNormalizedAmplitude(maxBuffer)
        assertThat(amplitude).isWithin(0.05f).of(1.0f)
    }

    @Test
    fun testPartialEnergyProducesIntermediateValue() {
        val midBuffer = ByteArray(1024)
        val midShort: Short = 8000
        val b1 = (midShort.toInt() and 0xFF).toByte()
        val b2 = ((midShort.toInt() shr 8) and 0xFF).toByte()
        for (i in 0 until 1024 step 2) {
            midBuffer[i] = b1
            midBuffer[i + 1] = b2
        }
        val amplitude = AudioVisualizerHelper.calculateNormalizedAmplitude(midBuffer)
        assertThat(amplitude).isGreaterThan(0.1f)
        assertThat(amplitude).isLessThan(0.9f)
    }

    @Test
    fun testEmptyOrInvalidBufferReturnsZero() {
        val emptyBuffer = ByteArray(0)
        assertThat(AudioVisualizerHelper.calculateNormalizedAmplitude(emptyBuffer)).isEqualTo(0.0f)
        val singleByteBuffer = ByteArray(1) { 12 }
        assertThat(AudioVisualizerHelper.calculateNormalizedAmplitude(singleByteBuffer)).isEqualTo(0.0f)
    }

    @Test
    fun testSmoothAmplitudeFormula() {
        val smoothed = AudioVisualizerHelper.smoothAmplitude(current = 1.0f, previous = 0.0f)
        // ALPHA = 0.35f -> 0.35 * 1.0 + 0.65 * 0.0 = 0.35f
        assertThat(smoothed).isWithin(0.001f).of(0.35f)

        val smoothedDecay = AudioVisualizerHelper.smoothAmplitude(current = 0.0f, previous = 1.0f)
        // 0.35 * 0.0 + 0.65 * 1.0 = 0.65f
        assertThat(smoothedDecay).isWithin(0.001f).of(0.65f)
    }

    @Test
    fun testGenerateWaveformBars() {
        val barsIdle = AudioVisualizerHelper.generateWaveformBars(amplitude = 0.005f, barCount = 16)
        assertThat(barsIdle).hasLength(16)
        for (bar in barsIdle) {
            assertThat(bar).isWithin(0.001f).of(0.02f)
        }

        val barsActive = AudioVisualizerHelper.generateWaveformBars(amplitude = 0.8f, barCount = 32, phase = 0.5f)
        assertThat(barsActive).hasLength(32)
        for (bar in barsActive) {
            assertThat(bar).isAtLeast(0.05f)
            assertThat(bar).isAtMost(1.0f)
        }
    }

    @Test
    fun testGenerateWaveformBarsWithNanAndInfinity() {
        val barsNan = AudioVisualizerHelper.generateWaveformBars(amplitude = Float.NaN, barCount = 32)
        assertThat(barsNan).hasLength(32)
        for (bar in barsNan) {
            assertThat(bar.isNaN()).isFalse()
            assertThat(bar).isWithin(0.001f).of(0.02f)
        }

        val barsInf = AudioVisualizerHelper.generateWaveformBars(amplitude = Float.POSITIVE_INFINITY, barCount = 32)
        assertThat(barsInf).hasLength(32)
        for (bar in barsInf) {
            assertThat(bar.isNaN()).isFalse()
            assertThat(bar).isAtLeast(0.05f)
            assertThat(bar).isAtMost(1.0f)
        }

        val barsNegative = AudioVisualizerHelper.generateWaveformBars(amplitude = -10.0f, barCount = 32)
        assertThat(barsNegative).hasLength(32)
        for (bar in barsNegative) {
            assertThat(bar.isNaN()).isFalse()
            assertThat(bar).isWithin(0.001f).of(0.02f)
        }
    }

    @Test
    fun testSmoothAmplitudeWithNanAndNegative() {
        val smoothed = AudioVisualizerHelper.smoothAmplitude(current = Float.NaN, previous = Float.NaN)
        assertThat(smoothed.isNaN()).isFalse()
        assertThat(smoothed).isEqualTo(0.0f)

        val smoothedNegative = AudioVisualizerHelper.smoothAmplitude(current = -1.0f, previous = -2.0f)
        assertThat(smoothedNegative).isEqualTo(0.0f)
    }
}
