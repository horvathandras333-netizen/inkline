package com.h4ndr3x.inkline.ink

import kotlin.math.min
import kotlin.math.round

/**
 * Where the PC's target lies on the canvas, in pixels of the canvas.
 *
 * What is drawn at a point inside it appears at the same relative point on the PC.
 */
data class TargetFrame(val left: Float, val top: Float, val height: Float, val aspect: Float) {
    val width: Float get() = height * aspect
    val right: Float get() = left + width
    val bottom: Float get() = top + height

    /** A place on the canvas as a share of the target. Not clamped. */
    fun shareX(x: Float): Float = (x - left) / width
    fun shareY(y: Float): Float = (y - top) / height

    companion object {
        /**
         * The largest frame of that [aspect] in the middle of the canvas, with at least
         * the margins around it. Its corner lies on a whole pixel, so that its edge is
         * sharp and a picture of the canvas can be compared with one from the PC.
         */
        fun fit(width: Float, height: Float, aspect: Float, marginX: Float, marginY: Float): TargetFrame {
            val fitted = min(height - 2f * marginY, (width - 2f * marginX) / aspect).coerceAtLeast(1f)
            return TargetFrame(
                left = round((width - fitted * aspect) / 2f),
                top = round((height - fitted) / 2f),
                height = fitted,
                aspect = aspect,
            )
        }
    }
}
