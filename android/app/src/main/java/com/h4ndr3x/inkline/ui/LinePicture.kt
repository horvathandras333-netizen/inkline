package com.h4ndr3x.inkline.ui

import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import com.h4ndr3x.inkline.ink.CurvePoint
import com.h4ndr3x.inkline.ink.lineRuns
import com.h4ndr3x.inkline.protocol.Colour
import kotlin.math.roundToInt

/** A line ready to be painted on a target [heightPx] high. It never changes, so any thread may draw it. */
class LinePicture(points: List<CurvePoint>, private val heightPx: Float, private val colour: Colour) {
    private class Run(val path: Path, val widthPx: Float)

    private val dot = points.singleOrNull()
    private val runs = lineRuns(points, heightPx).map { run ->
        val path = Path()
        path.moveTo(points[run.first].xPx, points[run.first].yPx)
        for (i in run.first + 1..run.last) path.lineTo(points[i].xPx, points[i].yPx)
        Run(path, run.widthPx)
    }

    /** On a canvas whose origin is the target's top left. [opacity] is less than 1 for ink that fades. */
    fun draw(canvas: Canvas, paint: Paint, opacity: Float = 1f) {
        paint.color = Color.rgb(colour.red, colour.green, colour.blue)
        // Solid on a layer of its own first: a see-through line must not darken where it crosses itself.
        val alpha = (colour.alpha * opacity).roundToInt()
        val layer = alpha < 255
        if (layer) canvas.saveLayerAlpha(null, alpha)
        if (dot != null && dot.width > 0.0) {
            paint.style = Paint.Style.FILL
            canvas.drawCircle(dot.xPx, dot.yPx, (dot.width * heightPx / 2.0).toFloat(), paint)
        }
        paint.style = Paint.Style.STROKE
        for (run in runs) {
            paint.strokeWidth = run.widthPx
            canvas.drawPath(run.path, paint)
        }
        if (layer) canvas.restore()
    }

    private val CurvePoint.xPx get() = (x * heightPx).toFloat()
    private val CurvePoint.yPx get() = (y * heightPx).toFloat()

    companion object {
        fun paint() = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
        }
    }
}
