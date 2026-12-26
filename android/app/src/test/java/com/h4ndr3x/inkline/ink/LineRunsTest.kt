package com.h4ndr3x.inkline.ink

import kotlin.math.abs
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class LineRunsTest {
    private fun line(vararg widthsPx: Double) =
        widthsPx.mapIndexed { i, width -> CurvePoint(i.toDouble(), 0.0, width / HEIGHT) }

    @Test
    fun anEvenLineIsOnePath() {
        assertEquals(listOf(LineRun(0, 4, 6f)), lineRuns(line(6.0, 6.0, 6.0, 6.0, 6.0), HEIGHT))
    }

    @Test
    fun aNewRunBeginsWhenTheWidthHasLeftTheFirstPiece() {
        // Pieces of 4.1, 4.3, 4.5 and 4.7. The third is 0.4 from the first, although only 0.2 from the second.
        val runs = lineRuns(line(4.0, 4.2, 4.4, 4.6, 4.8), HEIGHT)
        assertEquals(listOf(0 to 2, 2 to 4), runs.map { it.first to it.last })
        assertEquals(4.2f, runs[0].widthPx, 1e-4f)
        assertEquals(4.6f, runs[1].widthPx, 1e-4f)
    }

    @Test
    fun runsCoverEveryPieceOnce() {
        val points = line(*DoubleArray(200) { 2.0 + 10.0 * abs(it % 40 - 20) / 20.0 })
        val runs = lineRuns(points, HEIGHT)
        assertTrue(runs.size > 10)
        assertEquals(0, runs.first().first)
        assertEquals(points.lastIndex, runs.last().last)
        runs.zipWithNext { a, b -> assertEquals(a.last, b.first) }
    }

    @Test
    fun aPieceWithoutWidthIsLeftOut() {
        assertEquals(listOf(2 to 3), lineRuns(line(0.0, 0.0, 0.0, 8.0), HEIGHT).map { it.first to it.last })
        assertTrue(lineRuns(line(5.0), HEIGHT).isEmpty())
        assertTrue(lineRuns(emptyList(), HEIGHT).isEmpty())
    }

    private companion object {
        const val HEIGHT = 1000f
    }
}
