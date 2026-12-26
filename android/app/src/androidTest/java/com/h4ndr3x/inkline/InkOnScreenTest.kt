package com.h4ndr3x.inkline

import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Color
import android.os.SystemClock
import android.view.MotionEvent
import android.view.View
import android.view.WindowInsets
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.h4ndr3x.inkline.ink.TargetFrame
import kotlin.math.abs
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** What is really on the phone's screen, looked at in screenshots. */
@RunWith(AndroidJUnit4::class)
class InkOnScreenTest {
    @Test
    fun theCanvasFillsTheScreenInLandscape() = onCanvas {
        onMain {
            val insets = activity.window.decorView.rootWindowInsets
            assertFalse(insets.isVisible(WindowInsets.Type.statusBars()))
            assertFalse(insets.isVisible(WindowInsets.Type.navigationBars()))
            val screen = activity.windowManager.maximumWindowMetrics.bounds
            assertEquals(screen.width() to screen.height(), activity.canvas.width to activity.canvas.height)
        }
        assertEquals(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE, activity.requestedOrientation)
        assertEquals(Configuration.ORIENTATION_LANDSCAPE, activity.resources.configuration.orientation)
    }

    @Test
    fun theOutlineHasTheShapeOfTheTarget() = onCanvas {
        for ((name, aspect) in listOf("16x9" to 16f / 9f, "21x9" to 21f / 9f, "4x3" to 4f / 3f)) {
            onMain { ink.targetAspect = aspect }
            val target = frame
            assertEquals(aspect, target.width / target.height, 1e-3f)
            val shot = look()
            keep("outline-$name.png", shot)
            val middleX = (target.left + target.right) / 2
            val middleY = (target.top + target.bottom) / 2
            val out = 2f
            assertEquals("left", IRON, shot.at(target.left - out, middleY + target.height / 4), COLOUR)
            assertEquals("right", IRON, shot.at(target.right + out, middleY + target.height / 4), COLOUR)
            assertEquals("top", IRON, shot.at(middleX, target.top - out), COLOUR)
            assertEquals("bottom", IRON, shot.at(middleX, target.bottom + out), COLOUR)
            assertEquals("inside", GROUND, shot.at(middleX, middleY), COLOUR)
        }
    }

    /** The front buffer shows the line while the pen is down, and nothing jumps when it is lifted. */
    @Test
    fun theLineIsThereBeforeThePenIsLiftedAndStaysInPlace() = onCanvas {
        val places = wave(0.15f, 0.85f, 0.5f, 0.2f)
        inject(MotionEvent.ACTION_DOWN, places.first())
        places.drop(1).forEach { inject(MotionEvent.ACTION_MOVE, it) }
        val live = look()
        val drawnTo = onMain {
            assertFalse("still being drawn", ink.visible.single().finished)
            activity.canvas.frame.let { it.left + (ink.visible.single().points.last().x * it.height).toFloat() }
        }
        inject(MotionEvent.ACTION_UP, places.last())
        val lifted = look()
        keep("stroke-live.png", live)
        keep("stroke-lifted.png", lifted)

        val target = frame
        val before = InkMask(live, target)
        val after = InkMask(lifted, target)
        assertTrue("only ${before.count} px of ink while drawing", before.count > 5_000)
        for (place in places.filter { it.x < drawnTo - 5 }) {
            assertTrue("no ink at ${place.x}, ${place.y} while drawing", before.near(place.x, place.y, 6))
        }
        // Every pixel of one has a pixel of the other within 2 px, up to where the live line ended.
        assertEquals("live ink that is gone", 0, before.withoutNeighbour(after, 2, drawnTo - 10))
        assertEquals("ink that came only afterwards", 0, after.withoutNeighbour(before, 2, drawnTo - 10))
        // Repainting may change the edges a little, not the weight of the line.
        val part = before.countUpTo(drawnTo - 10).toDouble() / after.countUpTo(drawnTo - 10)
        assertEquals("ink while drawing, compared with afterwards", 1.0, part, 0.06)
    }

    /** Fast strokes one after another, a stroke out of the target, and an eraser. */
    @Test
    fun severalStrokesStayAndErasedOnesGo() = onCanvas {
        val upper = line(0.1f, 0.2f, 0.9f, 0.2f)
        val middle = line(0.1f, 0.5f, 0.9f, 0.5f)
        val leaving = line(0.6f, 0.8f, 1.05f, 0.8f)
        draw(*upper)
        draw(*middle)
        draw(*leaving)
        inject(MotionEvent.ACTION_DOWN, at(0.1f, 0.9f))
        line(0.12f, 0.9f, 0.5f, 0.9f).forEach { inject(MotionEvent.ACTION_MOVE, it) }
        val target = frame
        fun InkMask.has(x: Float, y: Float) = near(target.left + x * target.width, target.top + y * target.height, 4)

        // The next stroke's live part must not have wiped the finished ones out.
        val first = look()
        keep("strokes-live.png", first)
        with(InkMask(first, null)) {
            assertTrue("first stroke", has(0.3f, 0.2f))
            assertTrue("second stroke", has(0.3f, 0.5f))
            assertTrue("third stroke", has(0.8f, 0.8f))
            assertTrue("live stroke", has(0.3f, 0.9f))
            assertTrue("up to the edge", near(target.right - 4, target.top + 0.8f * target.height, 4))
            assertFalse("ink outside the target", near(target.right + 40, target.top + 0.8f * target.height, 20))
        }
        // A redraw in the middle of a stroke, as when the PC changes its target, keeps the live part.
        onMain { activity.canvas.redraw() }
        inject(MotionEvent.ACTION_MOVE, at(0.6f, 0.9f))
        inject(MotionEvent.ACTION_MOVE, at(0.61f, 0.9f))
        inject(MotionEvent.ACTION_MOVE, at(0.62f, 0.9f))
        with(InkMask(look(), null)) {
            assertTrue("live stroke before the redraw", has(0.3f, 0.9f))
            assertTrue("live stroke after the redraw", has(0.55f, 0.9f))
        }
        inject(MotionEvent.ACTION_UP, at(0.62f, 0.9f))

        draw(*line(0.4f, 0.1f, 0.42f, 0.3f, steps = 3, tool = MotionEvent.TOOL_TYPE_ERASER))
        val erased = look()
        keep("strokes-erased.png", erased)
        with(InkMask(erased, null)) {
            assertFalse("the erased stroke is still there", has(0.3f, 0.2f))
            assertTrue("second stroke", has(0.3f, 0.5f))
            assertTrue("fourth stroke", has(0.3f, 0.9f))
        }
    }

    /** The screen goes off and on, or the phone is turned round. Each brings a new surface. */
    @Test
    fun inkGoesOnAfterANewSurface() = onCanvas {
        draw(*line(0.2f, 0.3f, 0.8f, 0.3f))
        onMain { activity.canvas.visibility = View.INVISIBLE }
        SystemClock.sleep(SURFACE_MS)
        onMain { activity.canvas.visibility = View.VISIBLE }
        SystemClock.sleep(SURFACE_MS)
        draw(*line(0.2f, 0.5f, 0.8f, 0.5f))
        val hidden = look()
        assertLines("after it was hidden", hidden, 0.3f, 0.5f)

        // Turned round in the middle of what the pen is doing.
        onMain {
            activity.canvas.redraw()
            activity.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_REVERSE_LANDSCAPE
            activity.canvas.redraw()
        }
        SystemClock.sleep(TURN_MS)
        draw(*line(0.2f, 0.7f, 0.8f, 0.7f))
        inject(MotionEvent.ACTION_DOWN, at(0.2f, 0.9f))
        line(0.25f, 0.9f, 0.8f, 0.9f).forEach { inject(MotionEvent.ACTION_MOVE, it) }
        val turned = look()
        keep("turned-round.png", turned)
        assertLines("after the phone was turned round", turned, 0.3f, 0.5f, 0.7f, 0.9f)
        inject(MotionEvent.ACTION_UP, at(0.8f, 0.9f))
    }

    private fun CanvasRobot.assertLines(what: String, shot: Bitmap, vararg heights: Float) {
        val mask = InkMask(shot, null)
        val target = frame
        for (y in heights) {
            assertTrue("$y $what", mask.near(target.left + target.width / 2, target.top + y * target.height, 4))
        }
    }

    private fun Bitmap.at(x: Float, y: Float) = getPixel(x.toInt(), y.toInt())

    private fun assertEquals(what: String, wanted: Int, got: Int, tolerance: Int) {
        val far = listOf(Color.red(wanted) - Color.red(got), Color.green(wanted) - Color.green(got),
            Color.blue(wanted) - Color.blue(got)).maxOf(::abs)
        assertTrue("$what: ${Integer.toHexString(got)} instead of ${Integer.toHexString(wanted)}", far <= tolerance)
    }

    /** Where bone-coloured ink is, inside [target] or everywhere, away from the controls. */
    private class InkMask(shot: Bitmap, target: TargetFrame?) {
        private val width = shot.width
        private val height = shot.height
        private val ink = BooleanArray(width * height)

        init {
            val pixels = IntArray(width * height)
            shot.getPixels(pixels, 0, width, 0, 0, width, height)
            for (i in pixels.indices) {
                val x = i % width
                val inside = target == null || x > target.left && x < target.right
                ink[i] = inside && Color.green(pixels[i]) > INK_LEVEL
            }
        }

        val count = ink.count { it }

        fun countUpTo(right: Float) = ink.indices.count { ink[it] && it % width < right }

        fun near(x: Float, y: Float, reach: Int) = near(x.toInt(), y.toInt(), reach)

        private fun near(x: Int, y: Int, reach: Int): Boolean {
            for (row in (y - reach).coerceAtLeast(0)..(y + reach).coerceAtMost(height - 1)) {
                for (column in (x - reach).coerceAtLeast(0)..(x + reach).coerceAtMost(width - 1)) {
                    if (ink[row * width + column]) return true
                }
            }
            return false
        }

        fun withoutNeighbour(other: InkMask, reach: Int, right: Float) =
            ink.indices.count { ink[it] && it % width < right && !other.near(it % width, it / width, reach) }
    }

    private companion object {
        const val SURFACE_MS = 500L
        const val TURN_MS = 1_500L
        const val GROUND = 0xFF0E0F13.toInt()
        const val IRON = 0xFF2A2D36.toInt()
        const val COLOUR = 8

        /** Halfway between the ground and bone. */
        const val INK_LEVEL = 127
    }
}
