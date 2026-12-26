package com.h4ndr3x.inkline.ink

import kotlin.math.abs

/** The points from [first] to [last], painted as one path of one width. */
data class LineRun(val first: Int, val last: Int, val widthPx: Float)

/**
 * Splits a line into runs of nearly equal width, as PROTOCOL.md 7 ("Painting") says.
 *
 * The PC's twin is `draw_curve` in `pc/inkline/renderer.py`. One path for each
 * piece would make the edges visibly heavier, because the round ends overlap.
 */
fun lineRuns(points: List<CurvePoint>, heightPx: Float): List<LineRun> {
    val runs = ArrayList<LineRun>()
    var at = 0
    while (at < points.lastIndex) {
        val first = at
        val firstWidth = pieceWidth(points, at, heightPx)
        var total = 0.0
        while (at < points.lastIndex) {
            val width = pieceWidth(points, at, heightPx)
            if (abs(width - firstWidth) > WIDTH_TOLERANCE_PX) break
            total += width
            at++
        }
        // Android draws a line of width 0 one pixel wide.
        if (total > 0.0) runs += LineRun(first, at, (total / (at - first)).toFloat())
    }
    return runs
}

private fun pieceWidth(points: List<CurvePoint>, at: Int, heightPx: Float): Double =
    (points[at].width + points[at + 1].width) / 2.0 * heightPx

// Part of the protocol, not a setting: the PC paints with the same number.
private const val WIDTH_TOLERANCE_PX = 0.25
