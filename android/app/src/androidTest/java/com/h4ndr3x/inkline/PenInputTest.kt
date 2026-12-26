package com.h4ndr3x.inkline

import android.os.SystemClock
import android.view.MotionEvent
import android.view.Window
import android.view.WindowInsets
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** The app starts on the phone, and made-up pen events reach it with their values. */
@RunWith(AndroidJUnit4::class)
class PenInputTest {
    @Test
    fun penEventsReachTheApp() {
        launchInkline().use { scenario ->
            val seen = mutableListOf<Seen>()
            lateinit var activity: MainActivity
            scenario.onActivity {
                activity = it
                it.window.callback = Recorder(it.window.callback, seen)
            }
            val injector = SafeInjector(activity)
            val bounds = activity.windowManager.currentWindowMetrics.bounds
            val x = bounds.exactCenterX()
            val y = bounds.exactCenterY()
            val down = SystemClock.uptimeMillis()
            fun pen(action: Int, dx: Float, pressure: Float, tool: Int, buttons: Int = 0) = motionEvent(
                action,
                Pointer(x + dx, y, pressure, tilt = 0.4f, orientation = 0.8f, toolType = tool),
                downTime = down,
                buttonState = buttons,
            )

            val stylus = MotionEvent.TOOL_TYPE_STYLUS
            val eraser = MotionEvent.TOOL_TYPE_ERASER
            val side = MotionEvent.BUTTON_STYLUS_PRIMARY
            injector.inject(pen(MotionEvent.ACTION_HOVER_ENTER, 0f, 0f, stylus))
            injector.inject(pen(MotionEvent.ACTION_HOVER_MOVE, 5f, 0f, stylus))
            injector.inject(pen(MotionEvent.ACTION_HOVER_EXIT, 5f, 0f, stylus))
            injector.inject(pen(MotionEvent.ACTION_DOWN, 10f, 0.25f, stylus))
            injector.inject(pen(MotionEvent.ACTION_MOVE, 40f, 0.75f, stylus, side))
            injector.inject(pen(MotionEvent.ACTION_UP, 60f, 0f, stylus))
            injector.inject(pen(MotionEvent.ACTION_DOWN, 0f, 0.5f, eraser))
            injector.inject(pen(MotionEvent.ACTION_UP, 0f, 0f, eraser))
            InstrumentationRegistry.getInstrumentation().waitForIdleSync()

            val touches = seen.filter { it.action in TOUCHES }
            assertEquals(
                listOf(MotionEvent.ACTION_DOWN, MotionEvent.ACTION_MOVE, MotionEvent.ACTION_UP) +
                    listOf(MotionEvent.ACTION_DOWN, MotionEvent.ACTION_UP),
                touches.map { it.action },
            )
            assertEquals(listOf(stylus, stylus, stylus, eraser, eraser), touches.map { it.toolType })
            assertEquals(0.25f, touches[0].pressure, 0.01f)
            assertEquals(0.75f, touches[1].pressure, 0.01f)
            assertEquals(side, touches[1].buttons)
            assertEquals(30f, touches[1].x - touches[0].x, 1f)
            assertEquals(0.4f, touches[1].tilt, 0.01f)
            assertTrue("no hover event arrived", seen.any { it.action == MotionEvent.ACTION_HOVER_MOVE })
            scenario.onActivity { assertTrue("the activity was made again", it === activity) }
        }
    }

    @Test
    fun nothingIsInjectedWithoutTheFocus() {
        lateinit var activity: MainActivity
        launchInkline().use { scenario -> scenario.onActivity { activity = it } }
        val injector = SafeInjector(activity)
        val now = SystemClock.uptimeMillis()
        val event = motionEvent(MotionEvent.ACTION_HOVER_MOVE, Pointer(10f, 10f), downTime = now)
        assertThrows(AssertionError::class.java) { injector.inject(event) }
    }

    @Test
    fun aTouchOnAnotherWindowIsRefused() {
        launchInkline().use { scenario ->
            lateinit var activity: MainActivity
            scenario.onActivity {
                activity = it
                it.window.insetsController!!.show(WindowInsets.Type.statusBars())
            }
            SystemClock.sleep(BARS_SHOWN_MS)
            val injector = SafeInjector(activity)
            val down = SystemClock.uptimeMillis()
            // The status bar lies above Inkline and never takes the focus. A tap on it does nothing.
            val place = Pointer(activity.windowManager.currentWindowMetrics.bounds.exactCenterX(), 2f)
            assertThrows(AssertionError::class.java) {
                injector.inject(motionEvent(MotionEvent.ACTION_DOWN, place, downTime = down))
                injector.inject(motionEvent(MotionEvent.ACTION_UP, place, downTime = down))
            }
        }
    }

    private class Seen(event: MotionEvent) {
        val action = event.actionMasked
        val toolType = event.getToolType(0)
        val buttons = event.buttonState
        val x = event.x
        val pressure = event.pressure
        val tilt = event.getAxisValue(MotionEvent.AXIS_TILT)
    }

    private class Recorder(private val next: Window.Callback, private val seen: MutableList<Seen>) :
        Window.Callback by next {
        override fun dispatchTouchEvent(event: MotionEvent): Boolean {
            seen += Seen(event)
            return next.dispatchTouchEvent(event)
        }

        override fun dispatchGenericMotionEvent(event: MotionEvent): Boolean {
            seen += Seen(event)
            return next.dispatchGenericMotionEvent(event)
        }
    }

    private companion object {
        const val BARS_SHOWN_MS = 1_000L
        val TOUCHES = setOf(MotionEvent.ACTION_DOWN, MotionEvent.ACTION_MOVE, MotionEvent.ACTION_UP)
    }
}
