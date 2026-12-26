package com.h4ndr3x.inkline.ui

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Rect
import android.util.TypedValue
import android.view.InputDevice
import android.view.MotionEvent
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.WindowInsets
import androidx.graphics.lowlatency.CanvasFrontBufferedRenderer
import androidx.graphics.surface.SurfaceControlCompat
import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.R
import com.h4ndr3x.inkline.ink.CurvePoint
import com.h4ndr3x.inkline.ink.InkController
import com.h4ndr3x.inkline.ink.InkDisplay
import com.h4ndr3x.inkline.ink.StrokeCurve
import com.h4ndr3x.inkline.ink.TargetFrame
import com.h4ndr3x.inkline.input.FingerTaps
import com.h4ndr3x.inkline.input.PenEventReader
import kotlin.math.max

/**
 * The canvas: takes in the pen and shows the phone's own ink and the target's outline.
 *
 * The end of the line that is being drawn goes straight to the front buffer, which
 * is on the screen already, so nothing waits for the next frame. Only the part of
 * the line that can't change any more goes there. When the pen is lifted the whole
 * drawing is painted again behind it, and takes its place.
 */
@SuppressLint("ViewConstructor") // Never made from a layout file.
class InkView(context: Context, private val ink: InkController) : SurfaceView(context), InkDisplay {
    private val reader = PenEventReader()
    private val taps = FingerTaps(Config.TAP_MS, Config.TAP_MOVE_DP.dp, Config.PALM_WIDTH_DP.dp) { fingers ->
        if (fingers == 2) ink.undo() else ink.redo()
    }

    /**
     * There only while there is a surface, and a new one for each. The library counts
     * the drawings it was asked for and is still busy with. One asked for without a
     * surface, or on a surface that is replaced meanwhile, is never done. From then on
     * it would show nothing new.
     */
    private var renderer: CanvasFrontBufferedRenderer<LivePart>? = null
    private var cutout = Rect()

    /** Where the target lies on this view. */
    var frame = TargetFrame(0f, 0f, 1f, 1f)
        private set

    /** Pictures of finished lines. They fit [frame] only. */
    private val pictures = HashMap<Long, LinePicture>()

    /** How many points of the live line are on the screen. */
    private var livePoints = 0

    /** Ghost ink gets paler without anybody drawing. */
    private val fade = Runnable { redraw() }

    @Volatile
    private var scene = Scene(frame, emptyList())

    private class Scene(val frame: TargetFrame, val lines: List<Line>, val livePoints: Int = 0)
    private class Line(val picture: LinePicture, val opacity: Float)
    private class LivePart(val frame: TargetFrame, val line: LinePicture)

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        // Hover and touch arrive at once instead of once a frame.
        requestUnbufferedDispatch(InputDevice.SOURCE_CLASS_POINTER)
        holder.addCallback(onSurface)
        ink.display = this
    }

    override fun onDetachedFromWindow() {
        if (ink.display === this) ink.display = null
        removeCallbacks(fade)
        holder.removeCallback(onSurface)
        stopRendering()
        super.onDetachedFromWindow()
    }

    override fun onLayout(changed: Boolean, left: Int, top: Int, right: Int, bottom: Int) {
        super.onLayout(changed, left, top, right, bottom)
        // The pen may draw right up to the edges without Android taking it for a swipe.
        systemGestureExclusionRects = listOf(Rect(0, 0, right - left, bottom - top))
        redraw()
    }

    override fun onApplyWindowInsets(insets: WindowInsets): WindowInsets {
        val hole = insets.getInsets(WindowInsets.Type.displayCutout())
        cutout = Rect(hole.left, hole.top, hole.right, hole.bottom)
        redraw()
        return super.onApplyWindowInsets(insets)
    }

    // Always taken, also from a finger: the pen can join a touch that a palm began.
    @SuppressLint("ClickableViewAccessibility") // There is nothing to click.
    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (event.actionMasked == MotionEvent.ACTION_DOWN) requestUnbufferedDispatch(event)
        val penBefore = reader.isTouching
        onPen(event)
        taps.onTouch(event, penTouches = penBefore || reader.isTouching)
        return true
    }

    override fun onHoverEvent(event: MotionEvent): Boolean {
        onPen(event)
        return true
    }

    private fun onPen(event: MotionEvent) {
        reader.read(event)?.let { ink.onPen(it, frame) }
    }

    override fun extend(curve: StrokeCurve) {
        val points = curve.points
        if (points.size < 2 || points.size == livePoints) return
        // Begins at the last point that is there, so that the line has no gap.
        val part = points.subList(max(0, livePoints - 1), points.size).toList()
        livePoints = points.size
        renderer?.renderFrontBufferedLayer(LivePart(frame, picture(part, curve)))
    }

    override fun redraw() {
        updateScene()
        renderer?.commit()
        removeCallbacks(fade)
        if (ink.isFading) postDelayed(fade, Config.GHOST_STEP_MS)
    }

    /**
     * [painted] has taken the place of the front buffer. What the pen has added in the
     * meantime went with it, so it is painted again. This matters while ghost ink fades
     * under a line that is being drawn.
     */
    private fun catchUp(painted: Scene) {
        val live = ink.visible.lastOrNull { !it.finished } ?: return
        if (painted !== scene || live.points.size == painted.livePoints) return
        livePoints = painted.livePoints
        extend(live)
    }

    private fun startRendering() {
        stopRendering()
        updateScene()
        renderer = CanvasFrontBufferedRenderer(this, Painter()) // Paints the scene at once.
    }

    private fun stopRendering() {
        renderer?.release(true)
        renderer = null
    }

    private fun updateScene() {
        val fitted = fit()
        if (fitted != frame) pictures.clear()
        frame = fitted
        livePoints = 0
        ink.dropFaded()
        val lines = ink.visible.map { curve ->
            if (curve.finished) {
                Line(pictures.getOrPut(curve.begin.strokeId) { picture(curve.points, curve) }, ink.opacity(curve))
            } else {
                livePoints = curve.points.size
                Line(picture(curve.points.toList(), curve), 1f)
            }
        }
        if (pictures.size > lines.size) pictures.keys.retainAll(ink.visible.map { it.begin.strokeId }.toSet())
        scene = Scene(frame, lines, livePoints)
    }

    private fun picture(points: List<CurvePoint>, curve: StrokeCurve): LinePicture {
        val colour = curve.begin.colour
        return LinePicture(points, frame.height, Config.SHOWN_AS[colour] ?: colour)
    }

    private fun fit(): TargetFrame {
        val margin = Config.CANVAS_MARGIN_DP.dp
        return TargetFrame.fit(
            width.toFloat(),
            height.toFloat(),
            ink.targetAspect,
            // The same on both sides: the frame stays put when the phone is turned round.
            marginX = max(margin, max(cutout.left, cutout.right).toFloat()),
            marginY = max(margin, max(cutout.top, cutout.bottom).toFloat()),
        )
    }

    private val onSurface = object : SurfaceHolder.Callback {
        override fun surfaceCreated(holder: SurfaceHolder) = Unit

        /** Always follows a new surface. Later it also comes when the phone is turned round. */
        override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
            if (renderer == null) {
                startRendering()
            } else {
                // Not now: Android waits for the old one to say that it has painted.
                post { if (renderer != null) startRendering() }
            }
        }

        override fun surfaceDestroyed(holder: SurfaceHolder) = stopRendering()
    }

    /** Runs on the renderer's own thread. */
    private inner class Painter : CanvasFrontBufferedRenderer.Callback<LivePart> {
        private val paint = LinePicture.paint()
        private val outlineWidth = Config.OUTLINE_WIDTH_DP.dp
        private val outline = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = outlineWidth
            color = context.getColor(R.color.iron)
        }
        private val ground = context.getColor(R.color.ink)

        @Volatile
        private var painted: Scene? = null

        override fun onDrawFrontBufferedLayer(canvas: Canvas, bufferWidth: Int, bufferHeight: Int, param: LivePart) =
            canvas.inside(param.frame) { param.line.draw(canvas, paint) }

        override fun onDrawMultiBufferedLayer(
            canvas: Canvas,
            bufferWidth: Int,
            bufferHeight: Int,
            params: Collection<LivePart>,
        ) {
            val now = scene
            canvas.drawColor(ground)
            with(now.frame) {
                val out = outlineWidth / 2f
                canvas.drawRect(left - out, top - out, right + out, bottom + out, outline)
            }
            painted = now
            canvas.inside(now.frame) { now.lines.forEach { it.picture.draw(canvas, paint, it.opacity) } }
        }

        override fun onMultiBufferedLayerRenderComplete(
            frontBufferedLayerSurfaceControl: SurfaceControlCompat,
            multiBufferedLayerSurfaceControl: SurfaceControlCompat,
            transaction: SurfaceControlCompat.Transaction,
        ) {
            val done = painted ?: return
            post { catchUp(done) }
        }

        private inline fun Canvas.inside(frame: TargetFrame, draw: () -> Unit) {
            val saved = save()
            clipRect(frame.left, frame.top, frame.right, frame.bottom)
            translate(frame.left, frame.top)
            draw()
            restoreToCount(saved)
        }
    }

    private val Float.dp: Float
        get() = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, this, resources.displayMetrics)
}
