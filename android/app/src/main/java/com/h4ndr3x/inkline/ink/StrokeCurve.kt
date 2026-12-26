package com.h4ndr3x.inkline.ink

import com.h4ndr3x.inkline.protocol.Sample
import com.h4ndr3x.inkline.protocol.StrokeBegin
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/** A place on the target, in target heights. */
data class Place(val x: Double, val y: Double)

/** The line of one stroke, smoothed as its samples arrive, and what an eraser hits of it. */
class StrokeCurve(val begin: StrokeBegin, aspect: Float) {
    private val smoother = StrokeSmoother(begin, aspect.toDouble())
    private var bounded = 0
    private var left = Double.POSITIVE_INFINITY
    private var top = Double.POSITIVE_INFINITY
    private var right = Double.NEGATIVE_INFINITY
    private var bottom = Double.NEGATIVE_INFINITY

    var finished = false
        private set

    /** Only ever grows, and what is in it stays as it is. */
    val points: List<CurvePoint> get() = smoother.points

    fun add(samples: List<Sample>) = smoother.add(samples)

    fun finish() {
        smoother.finish()
        finished = true
    }

    /** Whether an eraser that moves from [from] to [to] comes within [radius] of the line's edge. */
    fun isTouched(from: Place, to: Place, radius: Double): Boolean {
        measure()
        val reach = radius + begin.maxWidth / 2.0
        if (max(from.x, to.x) < left - reach || min(from.x, to.x) > right + reach) return false
        if (max(from.y, to.y) < top - reach || min(from.y, to.y) > bottom + reach) return false
        if (points.size == 1) {
            val dot = points[0]
            return distance(dot.x, dot.y, from, to) <= radius + dot.width / 2.0
        }
        return (0 until points.lastIndex).any { i ->
            val a = points[i]
            val b = points[i + 1]
            distance(Place(a.x, a.y), Place(b.x, b.y), from, to) <= radius + max(a.width, b.width) / 2.0
        }
    }

    private fun measure() {
        while (bounded < points.size) {
            val point = points[bounded++]
            left = min(left, point.x)
            right = max(right, point.x)
            top = min(top, point.y)
            bottom = max(bottom, point.y)
        }
    }

    private companion object {
        /** Between two pieces of line. */
        fun distance(a: Place, b: Place, c: Place, d: Place): Double {
            if (side(a, b, c) * side(a, b, d) < 0 && side(c, d, a) * side(c, d, b) < 0) return 0.0
            return min(
                min(distance(a.x, a.y, c, d), distance(b.x, b.y, c, d)),
                min(distance(c.x, c.y, a, b), distance(d.x, d.y, a, b)),
            )
        }

        /** Between a point and the piece of line from [a] to [b]. */
        fun distance(x: Double, y: Double, a: Place, b: Place): Double {
            val dx = b.x - a.x
            val dy = b.y - a.y
            val length = dx * dx + dy * dy
            val along = if (length == 0.0) 0.0 else (((x - a.x) * dx + (y - a.y) * dy) / length).coerceIn(0.0, 1.0)
            val offX = x - (a.x + along * dx)
            val offY = y - (a.y + along * dy)
            return sqrt(offX * offX + offY * offY)
        }

        /** Above 0 on one side of the line through [a] and [b], below 0 on the other. */
        fun side(a: Place, b: Place, p: Place) = (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x)
    }
}
