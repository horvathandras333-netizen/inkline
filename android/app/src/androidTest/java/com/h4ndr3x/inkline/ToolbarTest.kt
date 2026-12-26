package com.h4ndr3x.inkline

import android.graphics.Bitmap
import android.graphics.Color
import android.os.SystemClock
import android.view.MotionEvent
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.h4ndr3x.inkline.ink.Brush
import com.h4ndr3x.inkline.protocol.Clear
import com.h4ndr3x.inkline.protocol.Erase
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Redo
import com.h4ndr3x.inkline.protocol.StrokeBegin
import com.h4ndr3x.inkline.protocol.Undo
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** The toolbar without a PC, and ghost ink on the screen. `toolbar.py` tests the rest with a real one. */
@RunWith(AndroidJUnit4::class)
class ToolbarTest {
    @Test
    fun itOpensAndCloses() = onCanvas {
        keep("toolbar-closed.png", look())
        assertFalse(shows(R.string.undo))
        tap(R.string.open_toolbar)
        find(activity.getString(R.string.undo))
        keep("toolbar-open.png", look())
        assertTrue("a tap on the toolbar draws", messages.isEmpty())
        // It lies beside the drawing area of a 16:9 screen.
        assertNotNull(draw(*line(0.001f, 0.5f, 0.3f, 0.5f)))
        tap(R.string.close_toolbar)
        assertFalse(shows(R.string.undo))
    }

    @Test
    fun coloursAndSizesAreForTheNextStroke() = onCanvas {
        tap(R.string.open_toolbar)
        val colours = activity.resources.getStringArray(R.array.colours)
        val sizes = activity.resources.getStringArray(R.array.sizes)
        assertEquals(Config.COLOURS.size, colours.size)
        assertEquals(Config.MAX_WIDTHS.size, sizes.size)
        colours.forEachIndexed { i, name ->
            tap(name)
            tap(sizes[i % sizes.size])
            soon(true) { find(name).isChecked }
            assertEquals("only one is chosen", 1, colours.count { find(it).isChecked })
            draw(*line(0.2f, 0.1f + 0.15f * i, 0.8f, 0.1f + 0.15f * i))
        }
        assertEquals(Config.COLOURS, sent<StrokeBegin>().map { it.colour })
        assertEquals(List(colours.size) { Config.MAX_WIDTHS[it % 3] }, sent<StrokeBegin>().map { it.maxWidth })
        val shot = look()
        keep("toolbar-colours.png", shot)
        // The last one is as dark as the canvas, so the phone shows it lighter.
        for ((i, colour) in Config.COLOURS.map { Config.SHOWN_AS[it] ?: it }.withIndex()) {
            val seen = shot.atShare(this, 0.5f, 0.1f + 0.15f * i)
            assertEquals(colours[i], listOf(colour.red, colour.green, colour.blue), listOf(Color.red(seen), Color.green(seen), Color.blue(seen)))
        }
    }

    @Test
    fun undoRedoAndClear() = onCanvas {
        tap(R.string.open_toolbar)
        val buttons = listOf(R.string.undo, R.string.redo, R.string.clear)
        fun possible() = buttons.map { find(activity.getString(it)).isEnabled }
        soon(listOf(false, false, false), ::possible)
        val first = draw(*line(0.2f, 0.3f, 0.8f, 0.3f))!!
        val second = draw(*line(0.2f, 0.6f, 0.8f, 0.6f))!!
        soon(listOf(true, false, true), ::possible)

        draw(*line(0.5f, 0.2f, 0.5f, 0.4f, steps = 3, tool = MotionEvent.TOOL_TYPE_ERASER))
        val erase = sent<Erase>().single().actionId
        tap(R.string.undo)
        assertEquals("the erased stroke is back in its place", listOf(first, second), visible)
        soon(listOf(true, true, true), ::possible)
        tap(R.string.redo)
        assertEquals(listOf(second), visible)
        tap(R.string.clear)
        assertEquals(emptyList<Long>(), visible)
        soon(true) { possible()[0] }
        tap(R.string.undo)
        assertEquals("the clear is taken back whole", listOf(second), visible)

        val clear = sent<Clear>().single()
        assertEquals(listOf(second), clear.strokeIds)
        assertEquals(listOf(erase, clear.actionId), sent<Undo>().map { it.actionId })
        assertEquals(listOf(erase), sent<Redo>().map { it.actionId })
    }

    /** Only the PC can do these, so without one they are off. */
    @Test
    fun whatNeedsThePcWaitsForIt() = onCanvas {
        tap(R.string.open_toolbar)
        for (control in listOf(R.string.save_picture, R.string.ghost, R.string.overlay, R.string.board, R.string.hud)) {
            assertFalse(activity.getString(control), find(activity.getString(control)).isEnabled)
            tap(control)
        }
        assertNull(activity.model.link.state.value.picture)
        assertEquals(emptyList<Message>(), messages)
    }

    @Test
    fun ghostInkFadesUnderTheNextLine() = onCanvas {
        onMain { ink.brush = Brush(ghost = true, ghostSeconds = GHOST_S) }
        // The pen is lifted somewhere between these two.
        val began = SystemClock.uptimeMillis()
        draw(*line(0.2f, 0.2f, 0.8f, 0.2f))
        val drawn = SystemClock.uptimeMillis()
        onMain { ink.brush = Brush(ghostSeconds = GHOST_S) } // The PC's time counts for every ghost stroke.

        // The line that is being drawn stays whole while the canvas is painted again and again.
        val places = line(0.2f, 0.6f, 0.8f, 0.6f, steps = 60)
        inject(MotionEvent.ACTION_DOWN, places.first())
        val shares = mutableListOf<Float>()
        for ((i, part) in places.drop(1).chunked(places.size / PICTURES).withIndex()) {
            part.forEach {
                inject(MotionEvent.ACTION_MOVE, it)
                SystemClock.sleep(8)
            }
            val most = share(drawn) + LAG
            val shot = look(settleMs = 40)
            shares += shot.ghost(this)
            val least = share(began) - LAG
            assertTrue("${shares.last()} of the line in picture $i, not $least to $most", shares.last() in least..most)
            val drawnTo = part.first().x // Its end is still on its way.
            for (place in places.filter { it.x < drawnTo }) {
                assertTrue("picture $i has no ink at ${place.x} of $drawnTo", shot.greenest(place.x, place.y) > 200)
            }
            if (i == PICTURES / 2) keep("ghost-fading.png", shot)
        }
        assertEquals("it only ever gets paler", shares.sortedDescending(), shares)
        SystemClock.sleep((GHOST_S * 1000).toLong())
        assertEquals("gone, while the pen is still down", 0f, look().ghost(this), 0.01f)
        inject(MotionEvent.ACTION_UP, places.last())
        assertEquals(1, visible.size)
        keep("ghost-gone.png", look())
    }

    private fun share(liftedMs: Long) = (1 - (SystemClock.uptimeMillis() - liftedMs) / 1000f / GHOST_S).coerceAtLeast(0f)

    /** How much of the ghost line can be seen, from 0 to 1. */
    private fun Bitmap.ghost(robot: CanvasRobot): Float {
        val green = Color.green(atShare(robot, 0.5f, 0.2f))
        return (green - GROUND_GREEN) / (Config.COLOURS[0].green - GROUND_GREEN).toFloat()
    }

    private fun Bitmap.atShare(robot: CanvasRobot, x: Float, y: Float) = robot.at(x, y).let { getPixel(it.x.toInt(), it.y.toInt()) }

    private fun Bitmap.greenest(x: Float, y: Float) = (-2..2).maxOf { Color.green(getPixel(x.toInt(), y.toInt() + it)) }

    private fun CanvasRobot.tap(text: Int) = tap(activity.getString(text))

    private fun CanvasRobot.shows(text: Int): Boolean {
        SystemClock.sleep(2L * Config.MOTION_MS)
        return isShown(activity.getString(text))
    }

    private companion object {
        const val GHOST_S = 4f
        const val PICTURES = 6

        /** Two steps of the fading, and the rounding of a colour. */
        const val LAG = 0.03f
        const val GROUND_GREEN = 0x0F
    }
}
