package com.h4ndr3x.inkline

import android.util.TypedValue
import android.view.MotionEvent
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.h4ndr3x.inkline.protocol.Erase
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Redo
import com.h4ndr3x.inkline.protocol.Undo
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Two fingers undo and three redo, and nothing else that touches the glass does. */
@RunWith(AndroidJUnit4::class)
class FingerTapsTest {
    @Test
    fun twoFingersUndoAndThreeRedo() = onCanvas {
        val stroke = draw(*line(0.2f, 0.3f, 0.8f, 0.3f))!!
        draw(*line(0.5f, 0.2f, 0.5f, 0.4f, steps = 3, tool = MotionEvent.TOOL_TYPE_ERASER))
        val erase = sent<Erase>().single().actionId
        assertEquals(emptyList<Long>(), visible)

        fingers(finger(0.4f, 0.6f), finger(0.5f, 0.6f))
        assertEquals(listOf(erase), sent<Undo>().map { it.actionId })
        assertEquals("the erased stroke is back", listOf(stroke), visible)
        fingers(finger(0.4f, 0.6f), finger(0.5f, 0.6f), finger(0.6f, 0.6f))
        assertEquals(listOf(erase), sent<Redo>().map { it.actionId })
        assertEquals("it is erased again", emptyList<Long>(), visible)
        repeat(2) { fingers(finger(0.4f, 0.6f), finger(0.5f, 0.6f)) }
        assertEquals("the erase, then the stroke", listOf(erase, erase, stroke), sent<Undo>().map { it.actionId })
    }

    @Test
    fun otherTouchesAreNoTaps() = onCanvas {
        repeat(2) { draw(*line(0.2f, 0.3f, 0.8f, 0.3f)) }
        onMain { ink.undo() } // Now both an undo and a redo would do something.
        val before = messages.toList()
        val two = arrayOf(finger(0.4f, 0.6f), finger(0.5f, 0.6f))
        val three = arrayOf(*two, finger(0.6f, 0.6f))
        fun nothing(what: String) {
            instrumentation.waitForIdleSync()
            assertEquals(what, emptyList<Message>(), messages.drop(before.size))
        }

        for (fingers in listOf(two, three)) {
            fingers(*fingers, ms = Config.TAP_MS + 60)
            nothing("a long touch")
            fingers(*fingers, movedPx = 1.5f * px(Config.TAP_MOVE_DP))
            nothing("a swipe")
            fingers(*fingers.map { it.copy(touchMajor = 1.1f * px(Config.PALM_WIDTH_DP)) }.toTypedArray())
            nothing("palms")
        }
        fingers(finger(0.4f, 0.6f))
        fingers(*three, finger(0.7f, 0.6f))
        nothing("one finger and four")

        // While the pen draws, from the glass's other device as on the phone itself.
        val pen = line(0.2f, 0.8f, 0.8f, 0.8f, steps = 4)
        hand(event(MotionEvent.ACTION_DOWN, pen[0]))
        touchOf(*two, device = 9).forEach { hand(it) }
        hand(event(MotionEvent.ACTION_MOVE, pen[2]))
        // Down during the stroke and up after it.
        val late = touchOf(*two, device = 9)
        late.take(3).forEach { hand(it) }
        hand(event(MotionEvent.ACTION_UP, pen[4]))
        late.drop(3).forEach { hand(it) }
        // Down before the stroke, and up in it.
        val early = touchOf(*three, device = 9)
        early.take(4).forEach { hand(it) }
        hand(event(MotionEvent.ACTION_DOWN, pen[0]))
        early.drop(4).forEach { hand(it) }
        hand(event(MotionEvent.ACTION_UP, pen[4]))
        instrumentation.waitForIdleSync()
        assertTrue("a tap during a stroke", messages.none { it is Redo } && sent<Undo>().size == 1)
        assertEquals(3, visible.size)

        fingers(*two)
        assertEquals("and a real one still counts", 2, sent<Undo>().size)
    }

    private fun CanvasRobot.px(dp: Float) =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, dp, activity.resources.displayMetrics)

    /** Gives an event to the canvas itself: Android lets no test mix a pen and fingers. */
    private fun CanvasRobot.hand(event: MotionEvent) = onMain { activity.canvas.dispatchTouchEvent(event) }
}
