package com.h4ndr3x.inkline

import android.accessibilityservice.AccessibilityServiceInfo
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Rect
import android.graphics.Region
import android.os.SystemClock
import android.util.Log
import android.view.InputDevice
import android.view.InputEvent
import android.view.MotionEvent
import android.view.WindowManager
import android.view.accessibility.AccessibilityWindowInfo
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import androidx.test.platform.app.InstrumentationRegistry

/**
 * The only way a test on the phone may inject input.
 *
 * The phone is locked and belongs to someone. An event that misses Inkline can
 * land on the lock screen, so before every event this checks that [activity] has
 * the window focus and that the event is inside it. When a pointer goes down, the
 * window on top at that point must be Inkline's too: a message banner, Samsung's
 * floating pen button and the edge panel lie above it without taking the focus.
 * If not, the test stops, and this injector never sends anything again.
 */
class SafeInjector(private val activity: Activity) {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private var stopped = false

    init {
        val automation = instrumentation.uiAutomation
        automation.serviceInfo = automation.serviceInfo.apply {
            flags = flags or AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS
        }
    }

    /** With [wait] it returns once Inkline is done with the event. */
    fun inject(event: InputEvent, wait: Boolean = true) {
        if (!stopped) stopped = !mayReceive(event) || !isOnTop(event)
        if (stopped) throw AssertionError("Inkline does not have the focus here: no input was sent")
        check(instrumentation.uiAutomation.injectInputEvent(event, wait)) { "$event was refused" }
        // tools/device.py reads it, to tell this touch from a person's.
        Log.i(OWN_TOUCH_TAG, "${event.eventTime}")
    }

    /** Sends [events] in order, each at its own time. */
    fun inject(events: List<MotionEvent>) = events.forEach { event ->
        val wait = event.eventTime - SystemClock.uptimeMillis()
        if (wait > 0) SystemClock.sleep(wait)
        inject(event)
    }

    private fun mayReceive(event: InputEvent): Boolean {
        var allowed = false
        instrumentation.runOnMainSync {
            val bounds = Rect(activity.windowManager.currentWindowMetrics.bounds)
            val inside = event !is MotionEvent ||
                (0 until event.pointerCount).all { i ->
                    bounds.contains(event.getX(i).toInt(), event.getY(i).toInt())
                }
            allowed = activity.hasWindowFocus() && !activity.isFinishing && inside
        }
        return allowed
    }

    /** A gesture stays with the window where it began, so only its start is looked at. */
    private fun isOnTop(event: InputEvent): Boolean {
        if (event !is MotionEvent || event.actionMasked !in STARTS) return true
        val x = event.getX(event.actionIndex).toInt()
        val y = event.getY(event.actionIndex).toInt()
        val region = Region()
        val top = windows().firstOrNull {
            it.getRegionInScreen(region)
            region.contains(x, y)
        }
        // Inkline's own menus lie on top without the focus.
        return top != null && (top.isFocused || top.isInkline)
    }

    /** What is on the screen, for a test to look at. Only ever taken while Inkline is alone on it. */
    fun screenshot(): Bitmap {
        waitUntilAlone()
        val shot = checkNotNull(instrumentation.uiAutomation.takeScreenshot()) { "no picture was taken" }
        if (!hasFocus() || covers().isNotEmpty()) throw AssertionError("something came in front of Inkline")
        return shot.copy(Bitmap.Config.ARGB_8888, false)
    }

    /**
     * Until nothing of another app covers more than a handle or a button. A message
     * banner goes away by itself. Another app's accessibility service posts one
     * whenever a test begins.
     */
    fun waitUntilAlone() {
        val deadline = SystemClock.uptimeMillis() + ALONE_TIMEOUT_MS
        while (true) {
            val covers = covers()
            if (hasFocus() && covers.isEmpty()) return
            if (SystemClock.uptimeMillis() > deadline) {
                throw AssertionError("Inkline is not alone on the screen: focus ${hasFocus()}, covered at $covers")
            }
            SystemClock.sleep(FOCUS_POLL_MS)
        }
    }

    private fun hasFocus(): Boolean {
        var focused = false
        instrumentation.runOnMainSync { focused = activity.hasWindowFocus() }
        return focused
    }

    /** Where windows of other apps lie above Inkline. Never what is in them. */
    private fun covers(): List<Rect> {
        val screen = activity.windowManager.maximumWindowMetrics.bounds
        val small = SMALL_WINDOW * screen.width() * screen.height()
        return windows().takeWhile { !it.isFocused && !it.isInkline }
            .map { window -> Rect().also(window::getBoundsInScreen) }
            .filter { it.width().toDouble() * it.height() > small }
    }

    private val AccessibilityWindowInfo.isInkline get() = root?.packageName == activity.packageName

    /** From top to bottom. Android's list is empty for a moment after the first question. */
    private fun windows(): List<AccessibilityWindowInfo> {
        val deadline = SystemClock.uptimeMillis() + WINDOWS_TIMEOUT_MS
        while (true) {
            val found = instrumentation.uiAutomation.windows
            if (found.isNotEmpty() || SystemClock.uptimeMillis() > deadline) return found
            SystemClock.sleep(FOCUS_POLL_MS)
        }
    }

    private companion object {
        val STARTS = setOf(MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN)

        /** Samsung's pen button and the edge panel's handle are smaller than this share of the screen. */
        const val SMALL_WINDOW = 0.02
        const val ALONE_TIMEOUT_MS = 10_000L

        /** `OWN_TOUCH_TAG` in tools/device.py. */
        const val OWN_TOUCH_TAG = "InklineOwnTouch"
    }
}

/**
 * Starts Inkline over the lock screen and waits until it has the focus, in landscape.
 * If it isn't [alone], it has the drawing and the PC that it has for everybody else.
 */
fun launchInkline(alone: Boolean = true): ActivityScenario<MainActivity> {
    val intent = Intent()
        .setClassName(ApplicationProvider.getApplicationContext<Context>(), MainActivity.FOR_TESTS)
        .putExtra(MainActivity.EXTRA_OVER_LOCK_SCREEN, true)
        .putExtra(MainActivity.EXTRA_ALONE, alone)
    val scenario = ActivityScenario.launch<MainActivity>(intent)
    // Only the test keeps the screen on. The app must do that only while connected.
    scenario.onActivity { it.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
    val deadline = SystemClock.uptimeMillis() + FOCUS_TIMEOUT_MS
    while (true) {
        var ready = false
        scenario.onActivity {
            val bounds = it.windowManager.currentWindowMetrics.bounds
            ready = it.hasWindowFocus() && bounds.width() > bounds.height()
        }
        if (ready) return scenario
        if (SystemClock.uptimeMillis() > deadline) {
            throw AssertionError("Inkline did not get the focus in landscape")
        }
        SystemClock.sleep(FOCUS_POLL_MS)
    }
}

/** One pointer of a made-up event, in screen pixels. */
data class Pointer(
    val x: Float,
    val y: Float,
    val pressure: Float = 0.5f,
    val tilt: Float = 0f,
    val orientation: Float = 0f,
    val toolType: Int = MotionEvent.TOOL_TYPE_STYLUS,
    val touchMajor: Float = 0f,
)

/** A MotionEvent as the pen or the fingers would make it. Several pointers need [action] to say which. */
fun motionEvent(
    action: Int,
    vararg pointers: Pointer,
    downTime: Long,
    eventTime: Long = SystemClock.uptimeMillis(),
    buttonState: Int = 0,
    device: Int = 0,
): MotionEvent {
    val properties = Array(pointers.size) { i ->
        MotionEvent.PointerProperties().apply {
            id = i
            toolType = pointers[i].toolType
        }
    }
    val coordinates = Array(pointers.size) { i ->
        MotionEvent.PointerCoords().apply {
            x = pointers[i].x
            y = pointers[i].y
            pressure = pointers[i].pressure
            size = 1f
            touchMajor = pointers[i].touchMajor
            orientation = pointers[i].orientation
            setAxisValue(MotionEvent.AXIS_TILT, pointers[i].tilt)
        }
    }
    val fingers = pointers.all { it.toolType == MotionEvent.TOOL_TYPE_FINGER }
    val source = if (fingers) InputDevice.SOURCE_TOUCHSCREEN else InputDevice.SOURCE_STYLUS or InputDevice.SOURCE_TOUCHSCREEN
    return MotionEvent.obtain(
        downTime, eventTime, action, pointers.size, properties, coordinates,
        0, buttonState, 1f, 1f, device, 0, source, 0,
    )
}

private const val FOCUS_TIMEOUT_MS = 10_000L
private const val FOCUS_POLL_MS = 50L
private const val WINDOWS_TIMEOUT_MS = 1_000L
