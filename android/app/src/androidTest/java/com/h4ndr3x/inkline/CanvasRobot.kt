package com.h4ndr3x.inkline

import android.graphics.Bitmap
import android.graphics.Rect
import android.os.SystemClock
import android.view.MotionEvent
import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.core.app.ActivityScenario
import androidx.test.platform.app.InstrumentationRegistry
import com.h4ndr3x.inkline.ink.InkController
import com.h4ndr3x.inkline.ink.InkListener
import com.h4ndr3x.inkline.ink.TargetFrame
import com.h4ndr3x.inkline.protocol.Message
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin

/**
 * Inkline on the phone with an empty drawing, a pen and fingers for it, and every
 * message it makes. Places are shares of the target, as in the messages.
 */
class CanvasRobot(scenario: ActivityScenario<MainActivity>) {
    val instrumentation = InstrumentationRegistry.getInstrumentation()!!
    val messages = CopyOnWriteArrayList<Message>()
    lateinit var activity: MainActivity
        private set
    val injector: SafeInjector
    private var downTime = 0L
    private var held: List<Pointer> = emptyList()

    init {
        scenario.onActivity {
            activity = it
            it.model.ink.listeners += InkListener { message, _ -> messages += message }
        }
        injector = SafeInjector(activity)
    }

    val ink: InkController get() = activity.model.ink
    val frame: TargetFrame get() = onMain { activity.canvas.frame }
    val visible: List<Long> get() = onMain { ink.visible.map { it.begin.strokeId } }

    fun <T> onMain(work: () -> T): T {
        var result: Result<T>? = null
        instrumentation.runOnMainSync { result = runCatching(work) }
        return result!!.getOrThrow()
    }

    inline fun <reified T : Message> sent(): List<T> {
        instrumentation.waitForIdleSync()
        return messages.filterIsInstance<T>()
    }

    /** A pen or a finger at a place on the target. */
    fun at(
        x: Float,
        y: Float,
        pressure: Float = 0.5f,
        tilt: Float = 0f,
        orientation: Float = 0f,
        tool: Int = MotionEvent.TOOL_TYPE_STYLUS,
    ) = with(frame) {
        Pointer(left + x * width, top + y * height, pressure, tilt, orientation, tool)
    }

    fun finger(x: Float, y: Float) = at(x, y, tool = MotionEvent.TOOL_TYPE_FINGER)

    /** One event. Every touch needs its own ACTION_DOWN first and ACTION_UP last. */
    fun event(action: Int, vararg pointers: Pointer, buttons: Int = 0): MotionEvent {
        if (action == MotionEvent.ACTION_DOWN) downTime = SystemClock.uptimeMillis()
        return motionEvent(action, *pointers, downTime = downTime, buttonState = buttons)
    }

    fun inject(action: Int, vararg pointers: Pointer, buttons: Int = 0) {
        if (action == MotionEvent.ACTION_DOWN) injector.waitUntilAlone()
        injector.inject(event(action, *pointers, buttons = buttons))
        held = if (action == MotionEvent.ACTION_DOWN || action == MotionEvent.ACTION_MOVE) pointers.toList() else emptyList()
    }

    /** Ends a touch that a failed test has left. Android would refuse every touch of the next tests. */
    fun letGo() {
        if (held.isNotEmpty()) inject(MotionEvent.ACTION_CANCEL, *held.toTypedArray())
    }

    /** A whole touch along [places], and the ID of the stroke that came out of it, if any. */
    fun draw(vararg places: Pointer, buttons: Int = 0): Long? {
        val before = visible.toSet()
        inject(MotionEvent.ACTION_DOWN, places.first(), buttons = buttons)
        places.drop(1).forEach { inject(MotionEvent.ACTION_MOVE, it, buttons = buttons) }
        inject(MotionEvent.ACTION_UP, places.last(), buttons = buttons)
        instrumentation.waitForIdleSync()
        return visible.firstOrNull { it !in before }
    }

    /** A straight line of [steps] steps, with the same pressure all along. */
    fun line(x1: Float, y1: Float, x2: Float, y2: Float, steps: Int = 12, tool: Int = MotionEvent.TOOL_TYPE_STYLUS) =
        Array(steps + 1) { i ->
            val along = i.toFloat() / steps
            at(x1 + (x2 - x1) * along, y1 + (y2 - y1) * along, tool = tool)
        }

    /** A wavy line whose pressure, and so its width, goes up and down three times. */
    fun wave(x1: Float, x2: Float, y: Float, height: Float, steps: Int = 80) = Array(steps + 1) { i ->
        val along = i.toFloat() / steps
        at(
            x = x1 + (x2 - x1) * along,
            y = y + height * sin(along * 4 * PI).toFloat(),
            pressure = 0.1f + 0.9f * abs(sin(along * 3 * PI)).toFloat(),
        )
    }

    /**
     * [fingers] touch the glass one after another, stay for [ms] and are lifted again.
     * They end [movedPx] further to the right.
     */
    fun fingers(vararg fingers: Pointer, ms: Long = 80, movedPx: Float = 0f) {
        injector.waitUntilAlone()
        injector.inject(touchOf(*fingers, ms = ms, movedPx = movedPx))
        instrumentation.waitForIdleSync()
    }

    /** The events of such a touch. */
    fun touchOf(vararg fingers: Pointer, ms: Long = 80, movedPx: Float = 0f, device: Int = 0): List<MotionEvent> {
        val down = SystemClock.uptimeMillis()
        val moved = fingers.map { it.copy(x = it.x + movedPx) }
        fun at(atMs: Long, action: Int, pointers: List<Pointer>, index: Int = 0) = motionEvent(
            action or (index shl MotionEvent.ACTION_POINTER_INDEX_SHIFT),
            *pointers.toTypedArray(), downTime = down, eventTime = down + atMs, device = device,
        )
        val last = fingers.lastIndex
        return listOf(at(0, MotionEvent.ACTION_DOWN, fingers.take(1))) +
            (1..last).map { at(it * FINGER_MS, MotionEvent.ACTION_POINTER_DOWN, fingers.take(it + 1), it) } +
            at(ms / 2, MotionEvent.ACTION_MOVE, moved) +
            (last downTo 1).map { at(ms - it * FINGER_MS, MotionEvent.ACTION_POINTER_UP, moved.take(it + 1), it) } +
            at(ms, MotionEvent.ACTION_UP, moved.take(1))
    }

    /** What is on the screen now. */
    fun look(settleMs: Long = SETTLE_MS): Bitmap {
        instrumentation.waitForIdleSync()
        SystemClock.sleep(settleMs)
        return injector.screenshot()
    }

    /** Leaves something for a person to look at in the app's own folder. `evidence.py` fetches it. */
    fun keep(name: String, bytes: ByteArray) {
        File(File(activity.filesDir, "evidence").apply { mkdirs() }, name).writeBytes(bytes)
    }

    fun keep(name: String, shot: Bitmap) {
        val file = ByteArrayOutputStream()
        shot.compress(Bitmap.CompressFormat.PNG, 100, file)
        keep(name, file.toByteArray())
    }

    /** Taps a control that shows or says [text], with a finger. */
    fun tap(text: String) {
        val place = Rect()
        find(text).getBoundsInScreen(place)
        val finger = Pointer(place.exactCenterX(), place.exactCenterY(), toolType = MotionEvent.TOOL_TYPE_FINGER)
        inject(MotionEvent.ACTION_DOWN, finger)
        inject(MotionEvent.ACTION_UP, finger)
        instrumentation.waitForIdleSync()
    }

    fun isShown(text: String) = controls().any { text in it.words }

    /** Waits until a control that shows or says exactly [text] is on the screen. */
    fun find(text: String): AccessibilityNodeInfo {
        val deadline = SystemClock.uptimeMillis() + FIND_TIMEOUT_MS
        while (true) {
            val controls = controls()
            controls.firstOrNull { text in it.words }?.let { return it }
            if (SystemClock.uptimeMillis() > deadline) {
                throw AssertionError("\"$text\" is not on the screen, only ${controls.flatMap { it.words }}")
            }
            SystemClock.sleep(FIND_POLL_MS)
        }
    }

    /** Asks until the answer is [wanted]: the controls follow the drawing one frame later or two. */
    fun <T> soon(wanted: T, answer: () -> T) {
        val deadline = SystemClock.uptimeMillis() + FIND_TIMEOUT_MS
        while (true) {
            val now = answer()
            if (now == wanted) return
            if (SystemClock.uptimeMillis() > deadline) throw AssertionError("expected $wanted, but it stays $now")
            SystemClock.sleep(FIND_POLL_MS)
        }
    }

    /** Only ever in Inkline's own window, whatever else may be in front. */
    private fun controls(): List<AccessibilityNodeInfo> = instrumentation.uiAutomation.rootInActiveWindow
        ?.takeIf { it.packageName == activity.packageName }?.let(::controls).orEmpty()

    private fun controls(node: AccessibilityNodeInfo): List<AccessibilityNodeInfo> =
        listOf(node) + (0 until node.childCount).mapNotNull(node::getChild).flatMap(::controls)

    private val AccessibilityNodeInfo.words get() = listOfNotNull(text?.toString(), contentDescription?.toString())

    private companion object {
        const val FIND_TIMEOUT_MS = 5_000L
        const val FIND_POLL_MS = 100L

        /** Between two fingers of the same tap. */
        const val FINGER_MS = 8L

        /** The front buffer is not part of any frame, so nothing says when it is on the screen. */
        const val SETTLE_MS = 250L
    }
}

/** Runs [test] on a canvas of its own, or on the app's real one if it isn't [alone]. */
fun onCanvas(alone: Boolean = true, test: CanvasRobot.() -> Unit) = launchInkline(alone).use {
    val robot = CanvasRobot(it)
    try {
        robot.test()
    } finally {
        robot.letGo()
    }
}
