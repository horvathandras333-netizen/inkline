package com.h4ndr3x.inkline.ink

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.Parameterized

/** The drawing area on a canvas as large as the S24 Ultra's, for the usual shapes of a target. */
@RunWith(Parameterized::class)
class TargetFrameTest(
    private val name: String,
    private val aspect: Float,
    private val width: Float,
    private val height: Float,
) {
    private val frame = TargetFrame.fit(WIDTH, HEIGHT, aspect, MARGIN, MARGIN)

    @Test
    fun isAsLargeAsTheMarginsAllow() {
        assertEquals(name, width, frame.width, 0.1f)
        assertEquals(name, height, frame.height, 0.1f)
        assertEquals(aspect, frame.width / frame.height, 1e-4f)
    }

    @Test
    fun liesInTheMiddleOnWholePixels() {
        assertEquals(WIDTH / 2, (frame.left + frame.right) / 2, 0.5f)
        assertEquals(HEIGHT / 2, (frame.top + frame.bottom) / 2, 0.5f)
        assertEquals(frame.left, frame.left.toInt().toFloat())
        assertEquals(frame.top, frame.top.toInt().toFloat())
        assertTrue(frame.left >= MARGIN - 0.5f && frame.top >= MARGIN - 0.5f)
    }

    @Test
    fun givesTheSamePlaceOnTheTarget() {
        assertEquals(0f, frame.shareX(frame.left), 0f)
        assertEquals(1f, frame.shareX(frame.right), 1e-6f)
        assertEquals(0f, frame.shareY(frame.top), 0f)
        assertEquals(1f, frame.shareY(frame.bottom), 1e-6f)
        assertEquals(0.25f, frame.shareX(frame.left + frame.width / 4), 1e-6f)
        // Outside it is not clamped.
        assertTrue(frame.shareX(frame.left - 10) < 0f)
        assertTrue(frame.shareY(frame.bottom + 10) > 1f)
    }

    companion object {
        const val WIDTH = 3120f
        const val HEIGHT = 1440f
        const val MARGIN = 28f

        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun shapes() = listOf(
            arrayOf<Any>("16 to 9", 16f / 9f, 2460.4f, 1384f),
            arrayOf<Any>("4 to 3", 4f / 3f, 1845.3f, 1384f),
            // Wider than the phone, so its sides are the limit.
            arrayOf<Any>("21 to 9", 21f / 9f, 3064f, 1313.1f),
            arrayOf<Any>("a tall window", 0.5f, 692f, 1384f),
        )
    }
}
