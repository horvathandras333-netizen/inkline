package com.h4ndr3x.inkline.input

import android.view.MotionEvent
import kotlin.math.hypot

/** One finger at a moment of a touch, in pixels. [isFinger] is false for the pen and for a palm. */
class Finger(val id: Int, val x: Float, val y: Float, val width: Float, val isFinger: Boolean = true)

/**
 * Finds the taps with two and three fingers.
 *
 * A tap is short, its fingers stay where they are and are all on the glass at the same
 * moment, and none of them is as wide as a palm. The pen must not touch the glass
 * meanwhile: the hand that holds it often does.
 */
class FingerTaps(
    private val longestMs: Long,
    private val movePx: Float,
    private val palmPx: Float,
    private val onTap: (fingers: Int) -> Unit,
) {
    private val starts = HashMap<Int, Finger>()
    private var since = 0L
    private var lifting = false
    private var spoilt = true

    fun onTouch(event: MotionEvent, penTouches: Boolean) {
        val fingers = List(event.pointerCount) { i ->
            val isFinger = event.getToolType(i) == MotionEvent.TOOL_TYPE_FINGER
            Finger(event.getPointerId(i), event.getX(i), event.getY(i), event.getTouchMajor(i), isFinger)
        }
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN -> {
                if (event.actionMasked == MotionEvent.ACTION_DOWN) begin(event.eventTime)
                down(fingers[event.actionIndex])
            }
            MotionEvent.ACTION_POINTER_UP -> up()
        }
        val cancelled = event.actionMasked == MotionEvent.ACTION_CANCEL || event.flags and MotionEvent.FLAG_CANCELED != 0
        if (penTouches || cancelled) spoil()
        look(fingers)
        if (event.actionMasked == MotionEvent.ACTION_UP) end(event.eventTime)
    }

    /** The first finger is about to touch. */
    fun begin(tMs: Long) {
        starts.clear()
        since = tMs
        lifting = false
        spoilt = false
    }

    fun down(finger: Finger) {
        if (lifting) spoil()
        starts[finger.id] = finger
    }

    /** One of several fingers is lifted. */
    fun up() {
        lifting = true
    }

    /** Where the fingers are now. */
    fun look(fingers: List<Finger>) {
        for (finger in fingers) {
            val start = starts[finger.id]
            val moved = start == null || hypot(finger.x - start.x, finger.y - start.y) > movePx
            if (moved || !finger.isFinger || finger.width > palmPx) spoil()
        }
    }

    /** Whatever happens now, this touch is no tap. */
    fun spoil() {
        spoilt = true
    }

    /** The last finger is lifted. */
    fun end(tMs: Long) {
        if (!spoilt && tMs - since <= longestMs && starts.size in TAPS) onTap(starts.size)
        spoil()
    }

    private companion object {
        val TAPS = 2..3
    }
}
