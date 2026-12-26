package com.h4ndr3x.inkline.net

import com.h4ndr3x.inkline.ink.InkController
import com.h4ndr3x.inkline.ink.InkListener
import com.h4ndr3x.inkline.ink.TargetFrame
import com.h4ndr3x.inkline.input.PenAction
import com.h4ndr3x.inkline.input.PenEvent
import com.h4ndr3x.inkline.input.PenPoint
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Mode
import com.h4ndr3x.inkline.protocol.Reason
import com.h4ndr3x.inkline.protocol.SaveStep
import com.h4ndr3x.inkline.protocol.seq
import java.io.File
import java.net.ServerSocket
import java.util.concurrent.Executors
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** The phone's code against the PC's, over TLS on this computer: `python -m inkline --headless`. */
class RealPcTest {
    @get:Rule
    val folder = TemporaryFolder()
    private val pcFolder = File(System.getProperty("inkline.pc") ?: error("inkline.pc is not set"))

    /** Only the main folder has a `.venv`. In a worktree it lies beside this one. */
    private val python = listOf("../.venv", "../../inkline/.venv")
        .map { pcFolder.resolve("$it/Scripts/python.exe") }.let { all -> all.firstOrNull(File::exists) ?: all.first() }
    private val port = ServerSocket(0).use { it.localPort }

    /** Everything of the phone's happens in it, as on the main thread of the app. */
    private val main = Executors.newSingleThreadScheduledExecutor()
    private val memory = ShortMemory()
    private val drawingId = InkController.randomId()
    private var ink = InkController()
    private var link = newLink(Outbox())

    private fun newLink(outbox: Outbox) = PcLink(
        ink, drawingId, outbox, memory, "Test phone", SecureDialler(main),
        { delayMs, work -> if (!main.isShutdown) main.schedule(work, delayMs, TimeUnit.MILLISECONDS) },
    ).also { ink.listeners += it }

    /** The app ends and comes back with what it kept of its drawing. */
    private fun startAgainWith(kept: List<Message>) = onMain {
        link.stop()
        ink = InkController()
        link = newLink(Outbox().apply { kept.forEach(::add) })
        ink.restore(kept)
    }
    private var pc: Pc? = null

    private inner class Pc {
        private val process = ProcessBuilder(python.path, "-m", "inkline", "--headless", "--no-mdns", "--port", "$port")
            .directory(pcFolder).redirectError(ProcessBuilder.Redirect.INHERIT)
            .also { it.environment()["INKLINE_DATA_DIR"] = folder.root.path }.start()
        private val said = LinkedBlockingQueue<String>()

        init {
            thread(isDaemon = true) { process.inputStream.bufferedReader().forEachLine(said::add) }
            hear("listening")
        }

        fun tell(command: String) = process.outputStream.run {
            write("$command\n".toByteArray())
            flush()
        }

        /** The next line about this event that [fits]. */
        fun hear(event: String, fits: (String) -> Boolean = { true }): String {
            while (true) {
                val line = said.poll(PATIENCE_S, TimeUnit.SECONDS) ?: error("no \"$event\" from the PC")
                if ("\"event\": \"$event\"" in line && fits(line)) return line
            }
        }

        /** The complete strokes that can be seen, bottom first. */
        fun strokes(): List<Long> {
            tell("drawing")
            val answer = hear("drawing").substringAfter("strokes")
            return Regex("\"0x([0-9a-f]+)\", \\d+, true").findAll(answer)
                .map { it.groupValues[1].toULong(16).toLong() }.toList()
        }

        /** Waits for it, because commands and ink reach the PC in different ways. */
        fun shows(what: String, fits: (List<Long>) -> Boolean) {
            val until = System.nanoTime() + PATIENCE_S * 1_000_000_000
            while (true) {
                val there = strokes()
                if (fits(there)) return
                check(System.nanoTime() < until) { "the PC shows ${there.size} complete strokes, not $what" }
            }
        }

        fun shows(strokes: Int) = shows("$strokes") { it.size == strokes }

        /** Without a goodbye. */
        fun kill() {
            process.destroyForcibly().waitFor()
        }
    }

    private fun <T> onMain(work: () -> T): T = main.submit(work).get(PATIENCE_S, TimeUnit.SECONDS)

    private fun waitFor(what: String, question: () -> Boolean) {
        val until = System.nanoTime() + PATIENCE_S * 1_000_000_000
        while (!onMain(question)) {
            check(System.nanoTime() < until) { "waited in vain for $what: ${link.state.value}" }
            Thread.sleep(10)
        }
    }

    private fun pen(vararg actions: PenAction) = actions.forEach { touch(it, 100f + System.nanoTime() % 1000) }

    /** With the pen's other end, right across everything that [pen] draws. */
    private fun eraser() {
        touch(PenAction.DOWN, 0f, eraser = true)
        touch(PenAction.MOVE, 1200f, eraser = true)
        touch(PenAction.UP, 1200f, eraser = true)
    }

    private fun touch(action: PenAction, x: Float, eraser: Boolean = false) {
        val now = System.nanoTime()
        val point = PenPoint(now, x, 100f, 0.5f, 0f, 0f)
        onMain { ink.onPen(PenEvent(action, now, listOf(point), eraser, false), TargetFrame(0f, 0f, 1000f, 1.6f)) }
    }

    private fun draw() = pen(PenAction.DOWN, PenAction.MOVE, PenAction.MOVE, PenAction.UP)

    /** A wrong one first. */
    private fun typeTheCode(pc: Pc) {
        onMain { link.pair(PcAddress("127.0.0.1", port)) }
        val code = Regex("\"code\": \"(\\d{6})\"").find(pc.hear("pairing") { "\"code\": \"\"" !in it })!!.groupValues[1]
        waitFor("the question for the code") { link.state.value.pairing is PairingStep.Code }
        assertFalse(onMain { link.typeCode(if (code == "123456") "654321" else "123456") })
        assertTrue(onMain { link.typeCode(code) })
        pc.hear("pairing") { "\"matched\": true" in it }
    }

    private val visible get() = onMain { ink.visible.map { it.begin.strokeId } }

    @After
    fun stop() {
        onMain { link.stop() }
        pc?.kill()
        main.shutdownNow()
    }

    @Test
    fun pairDrawBreakOffAndCarryOn() {
        assumeTrue("the PC's Python isn't set up: $python", python.exists())
        val first = Pc().also { pc = it }
        onMain { link.start() }
        draw() // Before there is any PC.

        onMain { link.pair(PcAddress("127.0.0.1", port)) }
        waitFor("a refusal, because pairing isn't open") { link.state.value.pairing is PairingStep.Failed }
        onMain { link.cancelPairing() }
        first.tell("pair")
        typeTheCode(first)
        first.tell("deny")
        waitFor("the no") { (link.state.value.pairing as? PairingStep.Failed)?.why == Reason.PAIRING_DENIED }
        onMain { link.cancelPairing() }
        typeTheCode(first)
        first.tell("allow")
        waitFor("the connection") { link.state.value.connected }
        first.shows(1) // The line from before.

        // Both sides' requests.
        draw()
        waitFor("the PC's state") { link.state.value.pc != null }
        first.shows(2) // A line that arrives after the undo would leave nothing to redo.
        first.tell("undo")
        waitFor("the PC's undo") { ink.visible.size == 1 }
        first.tell("redo")
        waitFor("the PC's redo") { ink.visible.size == 2 }
        onMain { link.setMode(Mode.BOARD); link.setGhost(true); link.showHud(true); link.savePng() }
        waitFor("the answers") {
            link.state.value.run { pc?.mode == Mode.BOARD && pc.ghost && pc.hud && picture == SaveStep.SAVED && stats != null }
        }
        first.tell("ghost off") // A change made on the PC.
        waitFor("the PC's change") { link.state.value.pc?.ghost == false }
        for (removeAll in listOf({ onMain { ink.clear() } }, ::eraser)) {
            removeAll()
            first.shows(0)
            onMain { ink.undo() }
            first.shows(2)
            onMain { ink.redo() }
            first.shows(0)
            onMain { ink.undo() }
            first.shows(2)
        }

        // The PC goes away in the middle of a line and comes back without the drawing.
        pen(PenAction.DOWN, PenAction.MOVE)
        first.kill()
        pen(PenAction.MOVE, PenAction.UP)
        draw()
        waitFor("the loss of the connection") { !link.state.value.connected }
        val second = Pc().also { pc = it }
        waitFor("the connection, without a code") { link.state.value.connected }
        second.shows(4)

        // The phone breaks off, and the PC still has the drawing.
        onMain { link.stop() }
        second.hear("left")
        draw()
        onMain { link.start() }
        waitFor("the connection") { link.state.value.connected }
        second.shows(5)
    }

    /** What the phone still has is what both show, whatever it has lost. */
    @Test
    fun thePcFollowsAPhoneThatLostTheEndOfItsDrawing() {
        assumeTrue("the PC's Python isn't set up: $python", python.exists())
        val pc = Pc().also { pc = it }
        val told = mutableListOf<Message>()
        onMain {
            ink.listeners += InkListener { message, _ -> told += message }
            link.start()
        }
        pc.tell("pair")
        typeTheCode(pc)
        pc.tell("allow")
        repeat(3) { draw() }
        pc.shows(3)

        // The last line and a half never reached the phone's storage.
        startAgainWith(onMain { told.filter { it.seq > 0 }.dropLast(6) })
        assertEquals(2, visible.size)
        repeat(4) { draw() } // More than was lost, before there is a connection.
        val left = visible
        onMain { link.start() }
        pc.shows("the phone's six strokes") { it == left }
        draw()
        pc.shows(7)
        onMain { ink.clear() }
        pc.shows(0)
    }

    /** The phone tells a PC that was started again everything, also what faded long ago. */
    @Test
    fun ghostInkFromLongAgoStaysHidden() {
        assumeTrue("the PC's Python isn't set up: $python", python.exists())
        folder.newFile("config.toml").writeText("[ghost]\nseconds = 1.0\n")
        val first = Pc().also { pc = it }
        onMain { link.start() }
        first.tell("pair")
        typeTheCode(first)
        first.tell("allow")
        waitFor("the connection") { link.state.value.connected }

        draw()
        first.tell("ghost on")
        waitFor("ghost ink") { ink.brush.ghost }
        draw()
        first.shows(2)
        waitFor("the ghost to go") { ink.dropFaded(); ink.visible.size == 1 }
        first.shows(1)
        first.tell("ghost off")
        waitFor("lasting ink") { !ink.brush.ghost }
        draw()
        val lasting = visible
        first.shows("the two lasting strokes") { it == lasting }
        first.kill()

        val second = Pc().also { pc = it }
        // They arrive in order, so with the last one there the PC has had the ghost.
        second.shows("the last stroke") { lasting.last() in it }
        val until = System.nanoTime() + 2_000_000_000 // Meanwhile the clock becomes known.
        while (System.nanoTime() < until) assertEquals(lasting, second.strokes())
        second.tell("undo")
        waitFor("the PC's undo") { ink.visible.size == 1 }
        second.shows("the first stroke") { it == lasting.take(1) }
    }

    private companion object {
        const val PATIENCE_S = 20L
    }
}
