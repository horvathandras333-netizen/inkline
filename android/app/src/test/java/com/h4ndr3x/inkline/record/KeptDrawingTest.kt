package com.h4ndr3x.inkline.record

import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.ink.InkController
import com.h4ndr3x.inkline.ink.InkListener
import com.h4ndr3x.inkline.ink.Stroke
import com.h4ndr3x.inkline.ink.TargetFrame
import com.h4ndr3x.inkline.input.PenAction
import com.h4ndr3x.inkline.input.PenEvent
import com.h4ndr3x.inkline.input.PenPoint
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.Undo
import com.h4ndr3x.inkline.protocol.seq
import java.io.File
import java.io.IOException
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption
import java.util.concurrent.CopyOnWriteArrayList
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** The drawing survives the end of the app. */
class KeptDrawingTest {
    @get:Rule
    val folder = TemporaryFolder()
    private var tNs = 0L

    private inner class App(isGone: (Stroke) -> Boolean = { false }) {
        private val startedNs = System.nanoTime()
        val failures = CopyOnWriteArrayList<IOException>()
        val kept = KeptDrawing(folder.root, failures::add)
        val loaded = kept.load(isGone)
        val ink = InkController()
        val heard = mutableListOf<Message>()

        init {
            val drawing = loaded ?: KeptDrawing.Contents(42, emptyList())
            kept.begin(drawing, aspect = 1.6f)
            ink.listeners += listOf(kept, InkListener { message, _ -> heard += message })
            ink.restore(drawing.messages)
        }

        fun pen(vararg actions: PenAction, points: Int = 1) = actions.forEach { action ->
            val at = List(points) { PenPoint(++tNs, 100f + tNs % 900, 100f, 0.5f, 0f, 0f) }
            ink.onPen(PenEvent(action, tNs, at, false, false), TargetFrame(0f, 0f, 1000f, 1.6f))
        }

        fun draw() = pen(PenAction.DOWN, PenAction.MOVE, PenAction.UP)
        fun ids() = ink.visible.map { it.begin.strokeId }
        fun end() {
            kept.close()
            while (!kept.isDone) Thread.sleep(1)
        }

        fun waitUntil(what: String, question: () -> Boolean) {
            val until = System.nanoTime() + 3 * Config.KEEP_AGAIN_MS * 1_000_000
            while (!question()) {
                check(System.nanoTime() < until) { "waited in vain for $what: $failures" }
                Thread.sleep(1)
            }
        }

        fun waitUntilKept(yes: Boolean) = waitUntil("kept: $yes") { kept.isKept.value == yes }

        /** What a full phone does to the app. Windows lets nobody write where another one holds a lock. */
        fun whileNothingCanBeWritten(work: () -> Unit) {
            waitUntil("its file") { files().singleOrNull()?.let(::isWhole) == true }
            FileChannel.open(files().single().toPath(), StandardOpenOption.WRITE).use { other -> other.lock().use { work() } }
        }

        private fun isWhole(file: File) = try {
            InkFile.read(file.readBytes()).run {
                header.startTNs >= startedNs && records.size == (loaded?.messages.orEmpty() + heard).size
            }
        } catch (_: IOException) { // The new file is just taking the place of the old one.
            false
        }
    }

    private fun files() = folder.root.listFiles { file -> file.name.startsWith("drawing") }!!

    @Test
    fun theDrawingComesBackWithItsHistory() {
        val first = App()
        repeat(3) { first.draw() }
        first.ink.undo()
        // An action of the PC, on the first stroke.
        first.ink.onPcAction(Undo(5, first.ids().first(), 1))
        val ids = first.ids()
        assertEquals(1, ids.size)
        // The app ends in the middle of a line.
        first.pen(PenAction.DOWN, PenAction.MOVE)
        first.end()

        val second = App()
        assertEquals(42L, second.loaded!!.drawingId)
        assertEquals(ids.first(), second.ids().first())
        assertEquals(2, second.ids().size)
        assertTrue("the unfinished line is finished", second.ink.visible.all { it.finished })
        val last = first.heard.maxOf { it.seq }
        assertTrue("a number that was used", second.heard.single().seq > last)
        assertTrue(second.ink.undo())
        assertEquals(ids, second.ids())
        second.end()
    }

    @Test
    fun anEmptyDrawingIsNotKept() {
        val first = App()
        first.draw()
        first.ink.clear()
        first.end()
        val second = App()
        assertNull(second.loaded)
        assertFalse(second.kept.isLost)
        second.end()
        folder.root.listFiles()!!.single().writeBytes(byteArrayOf(1, 2, 3))
        App().also {
            assertNull("a broken file", it.loaded)
            assertTrue("the user hears of it", it.kept.isLost)
        }.end()
    }

    @Test
    fun onlyFadedInkIsAnEmptyDrawing() {
        val first = App()
        repeat(2) { first.draw() }
        val faded = first.ids().first()
        first.end()
        // As long as one stroke is left the drawing goes on, with every message in it.
        val second = App { it.begin.strokeId == faded }
        assertEquals(42L, second.loaded!!.drawingId)
        assertEquals(first.heard, second.loaded.messages)
        second.end()
        App { true }.also { assertNull(it.loaded) }.end()
    }

    @Test
    fun aLongHistoryIsReducedToWhatIsSeen() {
        val first = App()
        repeat(3) { first.draw() }
        first.ink.undo()
        while (folder.root.listFiles()!!.sumOf { it.length() } <= Config.KEPT_DRAWING_BYTES) {
            first.pen(PenAction.DOWN, PenAction.MOVE, PenAction.UP, points = 5_000)
            first.ink.undo()
            Thread.sleep(5)
        }
        first.end()
        val second = App()
        assertNotEquals("the PC has to forget the old one", 42L, second.loaded!!.drawingId)
        assertEquals(first.ids(), second.ids())
        assertEquals((1L..second.loaded.messages.size).toList(), second.loaded.messages.map { it.seq })
        second.end()
        assertTrue(folder.root.listFiles()!!.single().length() < 1_000)
    }

    @Test
    fun whatCouldNotBeWrittenFollows() {
        val first = App()
        first.draw()
        first.whileNothingCanBeWritten {
            first.draw()
            first.waitUntilKept(false)
            first.draw()
        }
        first.waitUntilKept(true)
        first.draw()
        first.end()
        val second = App()
        assertEquals(first.heard, second.loaded!!.messages)
        assertEquals(4, second.ids().size)
        second.end()

        // Also what the app has only just begun with, and at the very end.
        folder.root.deleteRecursively()
        folder.root.writeText("no folder")
        val third = App()
        third.draw()
        third.waitUntilKept(false)
        folder.root.delete()
        third.end()
        assertTrue(third.failures.isNotEmpty())
        App().also { assertEquals(third.heard, it.loaded!!.messages) }.end()
    }

    @Test
    fun theDrawingGoesOnUnderAnotherId() {
        val first = App()
        first.draw()
        first.kept.rename(7)
        first.draw()
        first.end()
        val second = App()
        assertEquals(7L, second.loaded!!.drawingId)
        assertEquals(first.heard, second.loaded.messages)
        assertEquals(1, files().size)
        second.end()

        // Also if that can't be done at once.
        folder.root.deleteRecursively()
        folder.root.writeText("no folder")
        val third = App()
        third.draw()
        third.waitUntilKept(false)
        third.kept.rename(8)
        folder.root.delete()
        third.end()
        App().also { assertEquals(8L, it.loaded!!.drawingId) }.end()
    }

    /** The app was ended while its last messages were lost, and the PC has them. */
    @Test
    fun aLostNumberIsNeverUsedAgain() {
        val first = App()
        first.draw()
        first.whileNothingCanBeWritten {
            repeat(2) { first.draw() }
            first.end()
        }
        val file = files().single()
        file.writeBytes(file.readBytes().dropLast(5).toByteArray())
        val used = first.heard.map { it.seq }.toMutableSet()
        repeat(2) {
            val next = App()
            assertEquals("the unfinished line is there", 1, next.ids().size)
            next.whileNothingCanBeWritten {
                next.draw()
                next.end()
            }
            assertTrue("a number that was used", next.heard.all { used.add(it.seq) })
        }
    }

    @Test
    fun aDrawingThatRunsOutOfNumbersBecomesANewOne() {
        val first = App()
        first.ink.restore(listOf(Undo(Protocol.MAX_SEQ - Config.SEQ_JUMP * 2, 5, 1)))
        first.draw()
        first.end()
        val second = App()
        assertNotEquals(42L, second.loaded!!.drawingId)
        assertEquals(first.ids(), second.ids())
        assertTrue(second.loaded.messages.all { it.seq < 100 })
        second.end()
    }
}
