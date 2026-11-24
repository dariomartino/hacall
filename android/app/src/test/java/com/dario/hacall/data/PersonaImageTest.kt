package com.dario.hacall.data

import com.dario.hacall.data.persona.SquareRect
import com.dario.hacall.data.persona.computeCenterCropRect
import com.dario.hacall.data.persona.computeSampleSize
import com.google.common.truth.Truth.assertThat
import org.junit.Test

class PersonaImageTest {
    @Test fun landscapeCropsSidesEvenly() =
        assertThat(computeCenterCropRect(400, 200)).isEqualTo(SquareRect(100, 0, 200))

    @Test fun portraitCropsTopAndBottom() =
        assertThat(computeCenterCropRect(200, 401)).isEqualTo(SquareRect(0, 100, 200))

    @Test fun squareIsUnchanged() =
        assertThat(computeCenterCropRect(300, 300)).isEqualTo(SquareRect(0, 0, 300))

    @Test fun sampleSizeKeepsShortSideAtLeast512() {
        assertThat(computeSampleSize(4000, 3000)).isEqualTo(4)
        assertThat(computeSampleSize(600, 800)).isEqualTo(1)
    }
}
