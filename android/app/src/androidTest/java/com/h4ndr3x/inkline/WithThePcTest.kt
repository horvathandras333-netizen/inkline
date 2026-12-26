package com.h4ndr3x.inkline

import android.os.SystemClock
import android.view.MotionEvent
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.h4ndr3x.inkline.net.LinkState
import com.h4ndr3x.inkline.protocol.Mode
import com.h4ndr3x.inkline.protocol.SaveStep
import java.io.File
import kotlin.math.abs
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Every tool of the phone, with the real PC app at the other end (gate G5).
 *
 * `python tools/e2e.py tools` starts it. At each [meet] both sides stop until each has
 * compared its strokes with the other's and has taken a picture. Without that script
 * there is nobody to meet, so the test is skipped.
 */
@RunWith(AndroidJUnit4::class)
class WithThePcTest {
    @Test
    fun everyTool() {
        assumeTrue("only with tools/e2e.py", InstrumentationRegistry.getArguments().getString("pc") == "yes")
        onCanvas(alone = false) {
            waitFor("the PC") { connected && pc != null }
            onMain { ink.clear() } // What an earlier run has left.
            tap(R.string.open_toolbar)
            val strokes = coloursAndSizes()
            eraseAndUndo(strokes)
            ghostInk(strokes)
            val more = windows(strokes)
            latency()
            hotkeys(strokes + more)
        }
    }

    private fun CanvasRobot.coloursAndSizes(): List<Long> {
        val colours = activity.resources.getStringArray(R.array.colours)
        val sizes = activity.resources.getStringArray(R.array.sizes)
        val strokes = colours.mapIndexed { i, name ->
            tap(name)
            tap(sizes[i % sizes.size])
            draw(*wave(0.1f, 0.9f, row(i), WAVE, steps = 40))!!
        }
        meet("01-colours-and-sizes", strokes)
        return strokes
    }

    private fun CanvasRobot.eraseAndUndo(strokes: List<Long>) {
        fun across(row: Int, tool: Int) = line(0.5f, row(row) - 0.06f, 0.5f, row(row) + 0.06f, steps = 4, tool = tool)
        draw(*across(0, MotionEvent.TOOL_TYPE_STYLUS), buttons = MotionEvent.BUTTON_STYLUS_PRIMARY)
        meet("02-side-button-erases", strokes.drop(1))
        draw(*across(1, MotionEvent.TOOL_TYPE_ERASER))
        meet("03-eraser-end-erases", strokes.drop(2))

        val two = arrayOf(finger(0.4f, 0.5f), finger(0.5f, 0.5f))
        fingers(*two)
        meet("04-two-fingers-undo", strokes.drop(1))
        fingers(*two, finger(0.6f, 0.5f))
        meet("05-three-fingers-redo", strokes.drop(2))

        repeat(2) { tap(R.string.undo) }
        meet("06-undo", strokes)
        tap(R.string.redo)
        meet("07-redo", strokes.drop(1))
        tap(R.string.clear)
        meet("08-clear", emptyList())
        repeat(2) { tap(R.string.undo) }
    }

    private fun CanvasRobot.ghostInk(strokes: List<Long>) {
        tap(activity.resources.getStringArray(R.array.colours).first())
        tap(activity.resources.getStringArray(R.array.sizes).last())
        tap(R.string.ghost)
        waitFor("ghost ink") { pc?.ghost == true }
        val lastsMs = (1000 * onMain { ink.brush.ghostSeconds }).toLong()
        val ghost = draw(*wave(0.1f, 0.9f, GHOST_ROW, WAVE, steps = 40))!!
        val lifted = SystemClock.uptimeMillis()
        val half = lifted + lastsMs / 2 - SystemClock.uptimeMillis()
        meet("09-ghost-ink-halfway", strokes + ghost, settleMs = half)
        SystemClock.sleep(maxOf(0, lifted + lastsMs + 200 - SystemClock.uptimeMillis()))
        meet("10-ghost-ink-gone", strokes)
        tap(R.string.ghost)
        waitFor("lasting ink") { pc?.ghost == false }
    }

    /** The strokes that are new. */
    private fun CanvasRobot.windows(strokes: List<Long>): List<Long> {
        tap(R.string.overlay)
        waitFor("no overlay") { pc?.overlayShown == false }
        meet("11-overlay-hidden", strokes)
        tap(R.string.overlay)
        waitFor("the overlay") { pc?.overlayShown == true }
        meet("12-overlay-shown", strokes)

        val overlay = onMain { ink.targetAspect }
        tap(R.string.board)
        waitFor("the Board") { pc?.mode == Mode.BOARD }
        meet("13-board", strokes)
        // Now the PC's side gives the Board window another shape.
        waitFor("the other shape") { abs(ink.targetAspect - overlay) > 0.1f }
        val more = listOf(draw(*wave(0.1f, 0.9f, GHOST_ROW, WAVE, steps = 40))!!)
        meet("14-board-in-another-shape", strokes + more)
        savePicture("15-picture-of-the-board", strokes + more)
        tap(R.string.board)
        waitFor("the overlay's shape") { pc?.mode == Mode.OVERLAY && abs(ink.targetAspect - overlay) < 0.01f }
        meet("16-overlay-again", strokes + more)
        savePicture("17-picture-of-the-overlay", strokes + more)
        return more
    }

    private fun CanvasRobot.savePicture(name: String, strokes: List<Long>) {
        tap(R.string.save_picture)
        waitFor("a saved picture") { picture == SaveStep.SAVED }
        find(activity.getString(R.string.picture_saved))
        meet(name, strokes)
        waitFor("the notice to go") { picture == null }
    }

    private fun CanvasRobot.latency() {
        val before = visible
        waitFor("the latency beside the status without the HUD") { pc?.hud == false && (stats?.count ?: 0) > 0 }
        tap(R.string.hud)
        waitFor("the figures' switch") { pc?.hud == true }
        repeat(LINES) { i ->
            val places = line(0.1f, 0.03f, 0.95f, 0.03f + 0.01f * i, steps = 90) // Up to where the status begins.
            inject(MotionEvent.ACTION_DOWN, places.first())
            places.drop(1).forEach {
                SystemClock.sleep(SAMPLE_MS)
                inject(MotionEvent.ACTION_MOVE, it)
            }
            inject(MotionEvent.ACTION_UP, places.last())
        }
        waitFor("figures") { (stats?.count ?: 0) > 0 }
        SystemClock.sleep(FIGURES_MS) // The last of them.
        val drawn = visible
        assertEquals(before.size + LINES, drawn.size)
        meet("18-latency", drawn)
        repeat(LINES) { onMain { ink.undo() } }
    }

    /** Pressed on the PC. The phone follows, and its buttons show it. */
    private fun CanvasRobot.hotkeys(strokes: List<Long>) {
        fun follow(name: String, strokes: List<Long>, state: LinkState.() -> Boolean) {
            waitFor(name, state)
            meet(name, strokes)
        }
        follow("19-hotkey-latency", strokes) { pc?.hud == false }
        follow("20-hotkey-ghost-ink", strokes) { pc?.ghost == true }
        follow("21-hotkey-overlay", strokes) { pc?.overlayShown == false }
        follow("22-hotkey-overlay-again", strokes) { pc?.overlayShown == true }
        follow("23-hotkey-clear", emptyList()) { ink.visible.isEmpty() }
        follow("24-hotkey-undo", strokes) { ink.visible.isNotEmpty() }
        follow("25-hotkey-redo", emptyList()) { ink.visible.isEmpty() }
        follow("26-hotkey-undo-again", strokes) { ink.visible.isNotEmpty() }
        follow("27-hotkey-board", strokes) { pc?.mode == Mode.BOARD }
        meet("28-hotkey-picture", strokes)
        follow("29-hotkey-overlay-mode", strokes) { pc?.mode == Mode.OVERLAY }
    }

    /**
     * Takes a picture once these are the visible strokes, tells the PC's side which they
     * are, and goes on when that side is done.
     */
    private fun CanvasRobot.meet(name: String, strokes: List<Long>, settleMs: Long = PICTURE_MS) {
        waitFor("$name: ${strokes.size} strokes, not ${visible.size}") { ink.visible.map { it.begin.strokeId } == strokes }
        val shot = look(maxOf(0, settleMs))
        val seen = onMain { ink.visible.map { "${it.begin.strokeId.toULong().toString(16)} ${ink.opacity(it)}" } }
        keep("$name.png", shot)
        val folder = File(activity.filesDir, "meet").apply { mkdirs() }
        // Written in one go under another name, so that it is never read half finished.
        val note = File(folder, "draft").apply { writeText(seen.joinToString("\n")) }
        check(note.renameTo(File(folder, "at-$name")))
        until("the PC's side at $name") { File(folder, "go-$name").exists() }
    }

    private fun CanvasRobot.waitFor(what: String, question: LinkState.() -> Boolean) =
        until(what) { onMain { activity.model.link.state.value.question() } }

    private fun until(what: String, question: () -> Boolean) {
        val deadline = SystemClock.uptimeMillis() + PATIENCE_MS
        while (!question()) {
            if (SystemClock.uptimeMillis() > deadline) throw AssertionError("waited in vain for $what")
            SystemClock.sleep(20)
        }
    }

    private fun CanvasRobot.tap(text: Int) = tap(activity.getString(text))

    private companion object {
        const val PATIENCE_MS = 15_000L
        const val PICTURE_MS = 250L

        /** The PC works its figures out once a second. */
        const val FIGURES_MS = 1_300L
        const val SAMPLE_MS = 4L
        const val LINES = 3
        const val WAVE = 0.03f
        const val GHOST_ROW = 0.94f

        fun row(i: Int) = 0.14f + 0.135f * i
    }
}
