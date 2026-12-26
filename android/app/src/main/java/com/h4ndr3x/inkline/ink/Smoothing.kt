package com.h4ndr3x.inkline.ink

import com.h4ndr3x.inkline.protocol.Sample
import com.h4ndr3x.inkline.protocol.StrokeBegin
import kotlin.math.PI
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.pow
import kotlin.math.sqrt

/** A point of the finished line, in target heights. */
data class CurvePoint(val x: Double, val y: Double, val width: Double)

/**
 * Turns the samples of one stroke into curve points, as they arrive.
 *
 * PROTOCOL.md section 7 is the definition. The PC runs the same steps in
 * `pc/inkline/smoothing.py`, and both are tested against `fixtures/smoothing/`.
 * Lengths are in target heights: x is multiplied by the aspect ratio.
 *
 * [points] only ever grows, and what is in it never changes again, so a front
 * buffer can draw it at once. [tail] is the rest of the line up to the newest
 * sample, which the next sample may still change.
 */
class StrokeSmoother(begin: StrokeBegin, private val aspect: Double) {
    private val minWidth = begin.minWidth.toDouble()
    private val maxWidth = begin.maxWidth.toDouble()
    private val pressureCurve = begin.pressureCurve.toDouble()
    private val position = OneEuro(begin, axes = 2)
    private val pressure = OneEuro(begin, axes = 1)
    private val knots = ArrayList<CurvePoint>()
    private val final = ArrayList<CurvePoint>()
    private var last: Sample? = null
    private var finished = false

    val points: List<CurvePoint> get() = final

    fun add(samples: Iterable<Sample>) = samples.forEach(::add)

    fun add(sample: Sample) {
        val dt = last?.let { max((sample.tNs - it.tNs) * 1e-9, MIN_DT_S) } ?: MIN_DT_S
        val at = position.step(dt, sample.x * aspect, sample.y.toDouble())
        val pressed = pressure.step(dt, sample.pressure.toDouble())[0].coerceIn(0.0, 1.0)
        last = sample
        addKnot(CurvePoint(at[0], at[1], minWidth + (maxWidth - minWidth) * pressed.pow(pressureCurve)))
    }

    /** End the line at the last raw sample. Calling it again does nothing. */
    fun finish() {
        val end = last
        if (!finished && end != null) {
            addKnot(CurvePoint(end.x * aspect, end.y.toDouble(), knots.last().width))
            addOpenSegment(final)
        }
        finished = true
    }

    /** Points after [points] that may still change. Empty once finished. */
    fun tail(): List<CurvePoint> =
        if (finished) emptyList() else ArrayList<CurvePoint>().also(::addOpenSegment)

    private fun addKnot(knot: CurvePoint) {
        val newest = knots.lastOrNull()
        if (newest != null && distance(newest, knot) < MIN_STEP) {
            knots[knots.lastIndex] = newest.copy(width = max(newest.width, knot.width))
            return
        }
        knots += knot
        if (knots.size >= 3) {
            // The segment that ends at the last knot but one has all four of its
            // control knots now, so it is final.
            val first = knots.size - 3
            if (first == 0) final += knots[0]
            addSegment(first, final)
        }
    }

    private fun addOpenSegment(out: MutableList<CurvePoint>) {
        if (knots.size in 1..2) out += knots[0]
        if (knots.size >= 2) addSegment(knots.size - 2, out)
    }

    /** Centripetal Catmull-Rom from knot [index] to the next, without its start. */
    private fun addSegment(index: Int, out: MutableList<CurvePoint>) {
        val p1 = knots[index]
        val p2 = knots[index + 1]
        val p0 = knots.getOrNull(index - 1) ?: CurvePoint(2.0 * p1.x - p2.x, 2.0 * p1.y - p2.y, p1.width)
        val p3 = knots.getOrNull(index + 2) ?: CurvePoint(2.0 * p2.x - p1.x, 2.0 * p2.y - p1.y, p2.width)

        val chord = distance(p1, p2)
        val d0 = sqrt(distance(p0, p1))
        val d1 = sqrt(chord)
        val d2 = sqrt(distance(p2, p3))
        val count = ceil(chord / CURVE_STEP).coerceIn(1.0, MAX_SUBDIVISIONS).toInt()

        val x = Cubic(p0.x, p1.x, p2.x, p3.x, d0, d1, d2)
        val y = Cubic(p0.y, p1.y, p2.y, p3.y, d0, d1, d2)
        for (i in 1 until count) {
            val u = i.toDouble() / count
            out += CurvePoint(x.at(u), y.at(u), p1.width + (p2.width - p1.width) * u)
        }
        out += p2
    }

    private class Cubic(
        v0: Double, private val v1: Double, v2: Double, v3: Double,
        d0: Double, d1: Double, d2: Double,
    ) {
        private val m1 = d1 * ((v1 - v0) / d0 - (v2 - v0) / (d0 + d1) + (v2 - v1) / d1)
        private val m2 = d1 * ((v2 - v1) / d1 - (v3 - v1) / (d1 + d2) + (v3 - v2) / d2)
        private val a = 2.0 * v1 - 2.0 * v2 + m1 + m2
        private val b = -3.0 * v1 + 3.0 * v2 - 2.0 * m1 - m2

        fun at(u: Double) = ((a * u + b) * u + m1) * u + v1
    }

    /** One-euro filter for a vector whose axes share one cutoff frequency. */
    private class OneEuro(begin: StrokeBegin, axes: Int) {
        private val minCutoff = begin.minCutoffHz.toDouble()
        private val beta = begin.beta.toDouble()
        private val dCutoff = begin.dCutoffHz.toDouble()
        private val previous = DoubleArray(axes)
        private val speed = DoubleArray(axes)
        private val value = DoubleArray(axes)
        private var started = false

        /** The filtered vector. The array is reused by the next step. */
        fun step(dt: Double, vararg raw: Double): DoubleArray {
            if (!started) {
                started = true
                raw.copyInto(value)
            } else {
                val blendSpeed = alpha(dt, dCutoff)
                var squares = 0.0
                for (i in raw.indices) {
                    speed[i] += blendSpeed * ((raw[i] - previous[i]) / dt - speed[i])
                    squares += speed[i] * speed[i]
                }
                val blend = alpha(dt, minCutoff + beta * sqrt(squares))
                for (i in raw.indices) value[i] += blend * (raw[i] - value[i])
            }
            raw.copyInto(previous)
            return value
        }

        private fun alpha(dt: Double, cutoffHz: Double) = dt / (dt + 1.0 / (2.0 * PI * cutoffHz))
    }

    private companion object {
        // Part of the protocol (PROTOCOL.md 7), not settings: a different value on
        // one side would make the phone and the PC draw different lines.
        const val MIN_DT_S = 1e-4
        const val MIN_STEP = 2e-4
        const val CURVE_STEP = 2e-3
        const val MAX_SUBDIVISIONS = 32.0

        fun distance(a: CurvePoint, b: CurvePoint): Double {
            val dx = b.x - a.x
            val dy = b.y - a.y
            return sqrt(dx * dx + dy * dy)
        }
    }
}
