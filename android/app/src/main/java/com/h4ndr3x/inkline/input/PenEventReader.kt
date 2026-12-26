package com.h4ndr3x.inkline.input

import android.view.MotionEvent

/**
 * Finds the pen in Android's events. Fingers and palms are left out here, so they
 * can never draw.
 *
 * A palm can come first or join in the middle of a stroke, as another pointer of
 * the same events. The pen is therefore known by its device and pointer ID, never
 * by its place in the event.
 */
class PenEventReader {
    private class Pen(val device: Int, val pointer: Int)

    private var touching: Pen? = null

    /** The pen is on the glass. */
    val isTouching get() = touching != null

    /** What the pen did in this event, or null if it is about something else. */
    fun read(event: MotionEvent): PenEvent? = when (event.actionMasked) {
        MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN -> {
            val index = event.actionIndex
            // A second pen while one is touching is ignored, unless a whole new touch begins.
            val taken = touching != null && event.actionMasked == MotionEvent.ACTION_POINTER_DOWN
            if (taken || !event.isPen(index)) {
                null
            } else {
                touching = Pen(event.deviceId, event.getPointerId(index))
                event.toPenEvent(PenAction.DOWN, index)
            }
        }
        MotionEvent.ACTION_MOVE -> indexOfPen(event)?.let { event.toPenEvent(PenAction.MOVE, it) }
        MotionEvent.ACTION_UP, MotionEvent.ACTION_POINTER_UP ->
            indexOfPen(event)?.takeIf { it == event.actionIndex }?.let {
                touching = null
                val cancelled = event.flags and MotionEvent.FLAG_CANCELED != 0
                event.toPenEvent(if (cancelled) PenAction.CANCEL else PenAction.UP, it)
            }
        MotionEvent.ACTION_CANCEL -> indexOfPen(event)?.let {
            touching = null
            event.toPenEvent(PenAction.CANCEL, it)
        }
        MotionEvent.ACTION_HOVER_ENTER, MotionEvent.ACTION_HOVER_MOVE ->
            if (event.isPen(0)) event.toPenEvent(PenAction.HOVER, 0) else null
        MotionEvent.ACTION_HOVER_EXIT ->
            if (event.isPen(0)) event.toPenEvent(PenAction.HOVER_EXIT, 0) else null
        else -> null
    }

    private fun indexOfPen(event: MotionEvent): Int? = touching
        ?.takeIf { it.device == event.deviceId }
        ?.let { event.findPointerIndex(it.pointer) }
        ?.takeIf { it >= 0 && event.isPen(it) }

    private fun MotionEvent.isPen(index: Int) = when (getToolType(index)) {
        MotionEvent.TOOL_TYPE_STYLUS, MotionEvent.TOOL_TYPE_ERASER -> true
        else -> false
    }

    /** With every sample that Android put together in this event, the oldest first. */
    private fun MotionEvent.toPenEvent(action: PenAction, index: Int) = PenEvent(
        action = action,
        tNs = eventTimeNanos,
        points = if (action == PenAction.CANCEL) emptyList() else List(historySize + 1) { point(index, it) },
        eraserEnd = getToolType(index) == MotionEvent.TOOL_TYPE_ERASER,
        sideButton = buttonState and MotionEvent.BUTTON_STYLUS_PRIMARY != 0,
    )

    private fun MotionEvent.point(index: Int, at: Int): PenPoint {
        val old = at < historySize
        fun axis(axis: Int) = if (old) getHistoricalAxisValue(axis, index, at) else getAxisValue(axis, index)
        return PenPoint(
            tNs = if (old) getHistoricalEventTimeNanos(at) else eventTimeNanos,
            x = axis(MotionEvent.AXIS_X),
            y = axis(MotionEvent.AXIS_Y),
            pressure = axis(MotionEvent.AXIS_PRESSURE),
            tilt = axis(MotionEvent.AXIS_TILT),
            orientation = axis(MotionEvent.AXIS_ORIENTATION),
        )
    }

    companion object {
        /**
         * Some phones report a pen whose side button is held with action numbers of
         * their own, which Android's views don't know. Chrome turns them back too.
         */
        private val SIDE_BUTTON_ACTIONS = mapOf(
            211 to MotionEvent.ACTION_DOWN,
            212 to MotionEvent.ACTION_UP,
            213 to MotionEvent.ACTION_MOVE,
            214 to MotionEvent.ACTION_CANCEL,
        )

        /** Gives [event] its standard action. For everything else it changes nothing. */
        fun standardise(event: MotionEvent) {
            SIDE_BUTTON_ACTIONS[event.action]?.let { event.action = it }
        }
    }
}
