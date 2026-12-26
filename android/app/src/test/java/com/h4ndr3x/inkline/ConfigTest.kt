package com.h4ndr3x.inkline

import org.junit.Assert.assertEquals
import org.junit.Test

/** The phone starts with the same line as the PC's `config.toml`. */
class ConfigTest {
    @Test
    fun defaultsAreTheSharedOnes() {
        val shared = Golden.load(Golden.file("defaults.json")).asObject()
        assertEquals(shared.numbers("max_widths").map(Double::toFloat), Config.MAX_WIDTHS)
        assertEquals(shared.float("min_width_ratio"), Config.MIN_WIDTH_RATIO)
        assertEquals(shared.float("pressure_curve"), Config.PRESSURE_CURVE)
        assertEquals(shared.float("min_cutoff_hz"), Config.MIN_CUTOFF_HZ)
        assertEquals(shared.float("beta"), Config.BETA)
        assertEquals(shared.float("d_cutoff_hz"), Config.D_CUTOFF_HZ)
    }
}
