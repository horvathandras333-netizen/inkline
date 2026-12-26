package com.h4ndr3x.inkline

import android.os.SystemClock
import android.view.InputDevice
import android.view.MotionEvent
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.h4ndr3x.inkline.protocol.Erase
import com.h4ndr3x.inkline.protocol.Hover
import com.h4ndr3x.inkline.protocol.HoverExit
import com.h4ndr3x.inkline.protocol.Sample
import com.h4ndr3x.inkline.protocol.Samples
import com.h4ndr3x.inkline.protocol.StrokeBegin
import com.h4ndr3x.inkline.protocol.StrokeEnd
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Made-up pen, eraser and finger events on the phone, and the messages that come out. */
@RunWith(AndroidJUnit4::class)
class PenOnCanvasTest {
    @Test
    fun aStrokeKeepsPressureTiltAndPlace() = onCanvas {
        val places = Array(25) { i ->
            val along = i / 24f
            at(
                x = 0.2f + 0.5f * along,
                y = 0.7f - 0.4f * along,
                pressure = 0.1f + 0.8f * along,
                tilt = 0.2f + 0.6f * along,
                orientation = -1f + 2f * along,
            )
        }
        val id = draw(*places)

        val begin = sent<StrokeBegin>().single()
        assertEquals(id, begin.strokeId)
        val samples = sent<Samples>().flatMap { it.samples }
        assertEquals(places.size + 1, samples.size)
        val target = frame
        (places.toList() + places.last()).zip(samples).forEachIndexed { i, (place, sample) ->
            assertEquals("x of sample $i", target.shareX(place.x), sample.x, PLACE)
            assertEquals("y of sample $i", target.shareY(place.y), sample.y, PLACE)
            assertEquals("pressure of sample $i", place.pressure, sample.pressure, VALUE)
            assertEquals("tilt of sample $i", place.tilt, sample.tilt, VALUE)
            assertEquals("orientation of sample $i", place.orientation, sample.orientation, VALUE)
        }
        assertEquals(Sample.FLAG_PEN_DOWN, samples.first().flags)
        assertEquals(Sample.FLAG_PEN_UP, samples.last().flags)
        assertTrue(samples.drop(1).dropLast(1).all { it.flags == 0 })
        assertEquals(samples.map { it.tNs }.sorted(), samples.map { it.tNs })
        assertEquals(samples.size.toLong(), sent<StrokeEnd>().single().sampleCount)
    }

    @Test
    fun theEraserEndRemovesTheStrokesItTouches() = onCanvas {
        val upper = draw(*line(0.2f, 0.3f, 0.7f, 0.3f))
        val lower = draw(*line(0.2f, 0.6f, 0.7f, 0.6f))
        assertEquals(listOf(upper, lower), visible)
        val nothing = draw(*line(0.4f, 0.2f, 0.45f, 0.4f, steps = 3, tool = MotionEvent.TOOL_TYPE_ERASER))
        assertNull(nothing)
        assertEquals(listOf(lower), visible)
        assertEquals(listOf(upper), sent<Erase>().flatMap { it.strokeIds })
        assertTrue(sent<Hover>().isNotEmpty() && sent<Hover>().all { it.flags == Hover.FLAG_ERASING })
        assertEquals(2, sent<StrokeBegin>().size)
    }

    @Test
    fun theSideButtonMakesThePenAnEraser() = onCanvas {
        val side = MotionEvent.BUTTON_STYLUS_PRIMARY
        val upper = draw(*line(0.2f, 0.3f, 0.7f, 0.3f))
        val lower = draw(*line(0.2f, 0.6f, 0.7f, 0.6f))
        draw(*line(0.4f, 0.5f, 0.45f, 0.7f, steps = 3), buttons = side)
        assertEquals(listOf(upper), visible)
        assertEquals(listOf(lower), sent<Erase>().flatMap { it.strokeIds })
        assertEquals(2, sent<StrokeBegin>().size)

        // Pressed in the middle of a stroke it is noted, but the stroke stays.
        val places = line(0.3f, 0.8f, 0.6f, 0.8f, steps = 4)
        inject(MotionEvent.ACTION_DOWN, places[0])
        inject(MotionEvent.ACTION_MOVE, places[1], buttons = side)
        inject(MotionEvent.ACTION_MOVE, places[2])
        inject(MotionEvent.ACTION_UP, places[2])
        assertEquals(1, sent<Erase>().size)
        assertEquals(2, visible.size)
        val flags = sent<Samples>().flatMap { it.samples }.takeLast(4).map { it.flags }
        assertEquals(listOf(Sample.FLAG_PEN_DOWN, Sample.FLAG_SIDE_BUTTON, 0, Sample.FLAG_PEN_UP), flags)
    }

    @Test
    fun hoverIsSentUntilThePenLeaves() = onCanvas {
        inject(MotionEvent.ACTION_HOVER_ENTER, at(0.3f, 0.4f, pressure = 0f))
        inject(MotionEvent.ACTION_HOVER_MOVE, at(0.5f, 0.6f, pressure = 0f))
        inject(MotionEvent.ACTION_HOVER_MOVE, at(0.6f, 0.6f, pressure = 0f), buttons = MotionEvent.BUTTON_STYLUS_PRIMARY)
        inject(MotionEvent.ACTION_HOVER_EXIT, at(0.6f, 0.6f, pressure = 0f))
        val hovers = sent<Hover>()
        assertEquals(listOf(0.3f, 0.5f, 0.6f), hovers.map { Math.round(it.x * 1000) / 1000f })
        assertEquals(listOf(0.4f, 0.6f, 0.6f), hovers.map { Math.round(it.y * 1000) / 1000f })
        assertEquals(listOf(0, 0, Hover.FLAG_ERASING), hovers.map { it.flags })
        assertEquals(1, sent<HoverExit>().size)
        assertTrue(messages.last() is HoverExit)
        assertTrue(visible.isEmpty())
    }

    @Test
    fun fingersAndPalmsDrawNothing() = onCanvas {
        draw(*line(0.2f, 0.3f, 0.7f, 0.5f, tool = MotionEvent.TOOL_TYPE_FINGER))
        // Three fingers at once.
        val second = MotionEvent.ACTION_POINTER_DOWN or (1 shl MotionEvent.ACTION_POINTER_INDEX_SHIFT)
        val third = MotionEvent.ACTION_POINTER_DOWN or (2 shl MotionEvent.ACTION_POINTER_INDEX_SHIFT)
        val a = finger(0.3f, 0.5f)
        val b = finger(0.4f, 0.5f)
        val c = finger(0.5f, 0.5f)
        inject(MotionEvent.ACTION_DOWN, a)
        inject(second, a, b)
        inject(third, a, b, c)
        inject(MotionEvent.ACTION_MOVE, finger(0.3f, 0.6f), finger(0.4f, 0.6f), finger(0.5f, 0.6f))
        inject(MotionEvent.ACTION_POINTER_UP or (2 shl MotionEvent.ACTION_POINTER_INDEX_SHIFT), a, b, c)
        inject(MotionEvent.ACTION_POINTER_UP or (1 shl MotionEvent.ACTION_POINTER_INDEX_SHIFT), a, b)
        inject(MotionEvent.ACTION_UP, a)
        instrumentation.waitForIdleSync()
        assertTrue("a finger made $messages", messages.isEmpty())
        assertTrue(visible.isEmpty())
    }

    /** Handed to the canvas, because Android lets no test mix a palm and a pen in one injected touch. */
    @Test
    fun theCanvasIgnoresAPalmBesideThePen() = onCanvas {
        val joins = MotionEvent.ACTION_POINTER_DOWN or (1 shl MotionEvent.ACTION_POINTER_INDEX_SHIFT)
        val leaves = MotionEvent.ACTION_POINTER_UP
        val palm = finger(0.9f, 0.9f)
        val otherPalm = at(0.8f, 0.95f, tool = TOOL_TYPE_PALM)
        val pen = line(0.2f, 0.3f, 0.5f, 0.3f, steps = 4)

        // The palm lies there first, and lifts in the middle of the stroke.
        hand(event(MotionEvent.ACTION_DOWN, palm))
        hand(event(MotionEvent.ACTION_MOVE, finger(0.85f, 0.9f)))
        hand(event(joins, palm, pen[0]))
        hand(event(MotionEvent.ACTION_MOVE, otherPalm, pen[1]))
        hand(event(leaves, palm, pen[1]))
        val penOnly = ownId(1, MotionEvent.ACTION_MOVE, pen[2])
        hand(penOnly)
        hand(ownId(1, MotionEvent.ACTION_UP, pen[2]))

        // The palm comes down beside a pen that draws already, and stays.
        hand(event(MotionEvent.ACTION_DOWN, pen[0]))
        hand(event(joins, pen[0], palm))
        hand(event(MotionEvent.ACTION_MOVE, pen[3], finger(0.7f, 0.9f)))
        hand(event(leaves, pen[3], palm))
        hand(ownId(1, MotionEvent.ACTION_MOVE, finger(0.5f, 0.9f)))
        hand(ownId(1, MotionEvent.ACTION_UP, finger(0.5f, 0.9f)))

        // A finger from another device, with the same pointer ID as the pen.
        hand(event(MotionEvent.ACTION_DOWN, pen[0]))
        hand(ownId(0, MotionEvent.ACTION_DOWN, palm, device = 9))
        hand(ownId(0, MotionEvent.ACTION_MOVE, finger(0.6f, 0.9f), device = 9))
        hand(ownId(0, MotionEvent.ACTION_CANCEL, finger(0.6f, 0.9f), device = 9))
        hand(event(MotionEvent.ACTION_MOVE, pen[4]))
        hand(event(MotionEvent.ACTION_UP, pen[4]))

        assertEquals(3, visible.size)
        assertEquals(3, sent<StrokeEnd>().size)
        val samples = sent<Samples>().flatMap { it.samples }
        assertTrue("a palm got into a stroke: $samples", samples.all { it.x < 0.51f && it.y < 0.31f })
        // The palm's lift repeats the pen's place, so the count says more than 3, 3 and 3.
        val byStroke = sent<Samples>().groupBy { it.strokeId }.values.map { parts -> parts.flatMap { it.samples } }
        assertEquals(listOf(0.35f, 0.425f, 0.5f), byStroke.map { Math.round(it.last().x * 1000) / 1000f })
        assertTrue(byStroke.all { it.last().flags == Sample.FLAG_PEN_UP })
    }

    @Test
    fun everySampleOfABatchedEventCounts() = onCanvas {
        val places = line(0.2f, 0.3f, 0.6f, 0.5f, steps = 20)
        hand(event(MotionEvent.ACTION_DOWN, places[0]))
        // As Android does when the pen is faster than the app: many samples in one event.
        for (part in listOf(places.slice(1..8), places.slice(9..9), places.slice(10..20))) {
            val start = SystemClock.uptimeMillis()
            val batch = event(MotionEvent.ACTION_MOVE, part.first())
            part.drop(1).forEachIndexed { i, place ->
                val coordinates = MotionEvent.PointerCoords().apply {
                    x = place.x
                    y = place.y
                    pressure = 0.3f + i * 0.01f
                    setAxisValue(MotionEvent.AXIS_TILT, 0.5f)
                }
                batch.addBatch(start + 1 + i, arrayOf(coordinates), 0)
            }
            assertEquals(part.size - 1, batch.historySize)
            hand(batch)
        }
        hand(event(MotionEvent.ACTION_UP, places.last()))

        assertEquals(listOf(1, 8, 1, 11, 1), sent<Samples>().map { it.samples.size })
        val samples = sent<Samples>().flatMap { it.samples }
        val target = frame
        (places.toList() + places.last()).zip(samples) { place, sample ->
            assertEquals(target.shareX(place.x), sample.x, PLACE)
            assertEquals(target.shareY(place.y), sample.y, PLACE)
        }
        assertEquals(samples.map { it.tNs }.sorted(), samples.map { it.tNs })
        assertEquals(0.3f, samples[2].pressure, VALUE)
        assertEquals(0.5f, samples[2].tilt, VALUE)
        assertEquals(22L, sent<StrokeEnd>().single().sampleCount)
    }

    /** Without `requestUnbufferedDispatch` Android gathers moves until the next frame. */
    @Test
    fun movesArriveOneByOne() = onCanvas {
        inject(MotionEvent.ACTION_DOWN, at(0.2f, 0.5f))
        val count = 150
        repeat(count) { i -> injector.inject(event(MotionEvent.ACTION_MOVE, at(0.2f + i * 0.004f, 0.5f)), wait = false) }
        inject(MotionEvent.ACTION_UP, at(0.8f, 0.5f))
        val sizes = sent<Samples>().map { it.samples.size }
        assertEquals("samples got lost", count + 2, sizes.sum())
        assertTrue("gathered: $sizes", sizes.count { it > 1 } <= count / 20)
    }

    /**
     * The numbers some phones use while the side button is held (PenEventReader). Handed to the
     * canvas, because Android injects no such action. Only a real pen shows what this phone sends.
     */
    @Test
    fun theCanvasUnderstandsTheSideButtonsOwnActions() = onCanvas {
        draw(*line(0.2f, 0.3f, 0.7f, 0.3f))
        val side = MotionEvent.BUTTON_STYLUS_PRIMARY
        val places = line(0.4f, 0.2f, 0.4f, 0.4f, steps = 2)
        onMain {
            activity.dispatchTouchEvent(event(MotionEvent.ACTION_DOWN, places[0], buttons = side).withAction(211))
            activity.dispatchTouchEvent(event(MotionEvent.ACTION_MOVE, places[1], buttons = side).withAction(213))
            activity.dispatchTouchEvent(event(MotionEvent.ACTION_MOVE, places[2], buttons = side).withAction(213))
            activity.dispatchTouchEvent(event(MotionEvent.ACTION_UP, places[2], buttons = side).withAction(212))
        }
        assertTrue(visible.isEmpty())
        assertEquals(1, sent<Erase>().size)
        assertEquals(1, sent<StrokeBegin>().size)
        // And the pen draws again afterwards.
        assertTrue(draw(*line(0.2f, 0.6f, 0.7f, 0.6f)) != null)
    }

    private fun MotionEvent.withAction(number: Int) = apply { action = number }

    /** Gives an event to the canvas itself, as its window would. */
    private fun CanvasRobot.hand(event: MotionEvent) = onMain { activity.canvas.dispatchTouchEvent(event) }

    /** One pointer that isn't number 0, or that comes from another device. */
    private fun ownId(id: Int, action: Int, pointer: Pointer, device: Int = 0): MotionEvent {
        val properties = MotionEvent.PointerProperties().apply {
            this.id = id
            toolType = pointer.toolType
        }
        val coordinates = MotionEvent.PointerCoords().apply {
            x = pointer.x
            y = pointer.y
            pressure = pointer.pressure
        }
        val now = SystemClock.uptimeMillis()
        return MotionEvent.obtain(
            now, now, action, 1, arrayOf(properties), arrayOf(coordinates),
            0, 0, 1f, 1f, device, 0, InputDevice.SOURCE_TOUCHSCREEN, 0,
        )
    }

    private companion object {
        /** A share of the target. A tenth of a pixel. */
        const val PLACE = 1e-4f
        const val VALUE = 0.01f

        /** Android has this tool type, but doesn't publish its name. */
        const val TOOL_TYPE_PALM = 5
    }
}
