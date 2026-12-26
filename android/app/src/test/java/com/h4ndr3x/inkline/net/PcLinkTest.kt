package com.h4ndr3x.inkline.net

import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.ink.InkController
import com.h4ndr3x.inkline.ink.TargetFrame
import com.h4ndr3x.inkline.input.PenAction
import com.h4ndr3x.inkline.input.PenEvent
import com.h4ndr3x.inkline.input.PenPoint
import com.h4ndr3x.inkline.protocol.Clear
import com.h4ndr3x.inkline.protocol.Ghost
import com.h4ndr3x.inkline.protocol.Hello
import com.h4ndr3x.inkline.protocol.Hover
import com.h4ndr3x.inkline.protocol.HoverExit
import com.h4ndr3x.inkline.protocol.Hud
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Mode
import com.h4ndr3x.inkline.protocol.PairConfirm
import com.h4ndr3x.inkline.protocol.PairNonce
import com.h4ndr3x.inkline.protocol.PairResult
import com.h4ndr3x.inkline.protocol.PairReveal
import com.h4ndr3x.inkline.protocol.PairStart
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.Reason
import com.h4ndr3x.inkline.protocol.Refused
import com.h4ndr3x.inkline.protocol.Samples
import com.h4ndr3x.inkline.protocol.SavePng
import com.h4ndr3x.inkline.protocol.SaveStep
import com.h4ndr3x.inkline.protocol.SetMode
import com.h4ndr3x.inkline.protocol.ShowOverlay
import com.h4ndr3x.inkline.protocol.State
import com.h4ndr3x.inkline.protocol.Stats
import com.h4ndr3x.inkline.protocol.StrokeBegin
import com.h4ndr3x.inkline.protocol.Target
import com.h4ndr3x.inkline.protocol.ToolState
import com.h4ndr3x.inkline.protocol.Undo
import com.h4ndr3x.inkline.protocol.Welcome
import com.h4ndr3x.inkline.protocol.seq
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The phone's end, against a network that does what the test says. */
class PcLinkTest {
    private class FakeWire(val address: PcAddress, val fingerprint: String?, val events: WireEvents, now: Long) : Wire {
        val sent = mutableListOf<Message>()
        var closed = false
        override var waiting = 0L
        override var heardNs = now
        override fun send(bytes: ByteArray) {
            check(!closed)
            sent += Protocol.decode(bytes)
        }
        override fun close() { closed = true }
        override fun drop() { closed = true }
        fun take() = sent.toList().also { sent.clear() }
    }

    private class Timer(val atMs: Long, val work: () -> Unit)

    private val finder = object : PcFinder {
        var looking = false
        override fun start() { looking = true }
        override fun stop() { looking = false }
    }
    private val lan = PcAddress("192.168.1.10")
    private val paired = PairedPc("Desk", "ab".repeat(32), "cd".repeat(32))
    private val memory = ShortMemory("01".repeat(16)).apply {
        pc = paired
        lanAddress = lan
    }
    private val dials = mutableListOf<FakeWire>()
    private val timers = mutableListOf<Timer>()
    private val newIds = mutableListOf<Long>()
    private var nowMs = 0L
    private var lastId = 0L
    private val ink = InkController(newId = { ++lastId }, nowNs = { penNs })
    private var penNs = 0L
    private val link by lazy { newLink() }
    private val state get() = link.state.value

    private fun newLink() = PcLink(
        ink, DRAWING, Outbox(), memory, "S24",
        { address, fingerprint, events -> FakeWire(address, fingerprint, events, nowMs * 1_000_000).also(dials::add) },
        { delayMs, work -> timers += Timer(nowMs + delayMs, work) },
        { nowMs * 1_000_000 },
    ).also {
        it.finder = finder
        it.onNewId = newIds::add
        ink.listeners += it
    }

    private fun pass(ms: Long) {
        val end = nowMs + ms
        while (true) {
            val next = timers.filter { it.atMs <= end }.minByOrNull { it.atMs } ?: break
            timers -= next
            nowMs = next.atMs
            next.work()
        }
        nowMs = end
    }

    private fun answer(wire: FakeWire = dials.last(), known: Boolean = false, lastSeq: Long = 0): FakeWire {
        wire.events.onOpen(paired.fingerprint)
        assertEquals(Hello(Protocol.VERSION, memory.phoneId, paired.token, DRAWING, "S24"), wire.take().single())
        wire.events.onMessage(Welcome(Protocol.VERSION, known, lastSeq, "Desk"))
        return wire
    }

    private fun fail(otherPc: Boolean = false) = dials.last().events.onClosed(otherPc)

    /** Three messages of samples between STROKE_BEGIN and STROKE_END. */
    private fun draw() = listOf(PenAction.DOWN, PenAction.MOVE, PenAction.UP).forEach(::pen)

    private fun pen(action: PenAction) {
        link // It must listen from the start, as in the app.
        penNs += 1_000_000
        val point = PenPoint(penNs, 100f + penNs / 1e6f, 100f, 0.5f, 0f, 0f)
        ink.onPen(PenEvent(action, penNs, listOf(point), false, false), TargetFrame(0f, 0f, 1000f, 1.6f))
    }

    @Test
    fun itTriesTheCableThenTheLastAddressAndThenWaits() {
        link.start()
        assertEquals(PcAddress.CABLE, dials.single().address)
        assertEquals(paired.fingerprint, dials.single().fingerprint)
        fail()
        assertEquals(lan, dials.last().address)
        fail()
        assertEquals(2, dials.size)
        pass(Config.FIRST_RETRY_MS)
        assertEquals(PcAddress.CABLE, dials.last().address)

        // It goes on, but ever more slowly.
        repeat(20) {
            val before = dials.size
            repeat(2) { fail() }
            pass(Config.LAST_RETRY_MS)
            assertEquals("the last address and the cable", before + 2, dials.size)
        }
        // A PC that has moved to another address is found there.
        repeat(2) { fail() }
        val moved = PcAddress("192.168.1.77")
        link.onFound(listOf(FoundPc("Other", PcAddress("192.168.1.5"), "ffff"), FoundPc("Desk", moved, "abababab")))
        repeat(2) { fail() }
        assertEquals(moved, dials.last().address)
        answer()
        assertEquals(moved, memory.lanAddress)
        assertFalse(finder.looking)
    }

    @Test
    fun strokesWaitForThePcAndArriveInOrder() {
        draw()
        link.start()
        val first = answer()
        val sent = first.take()
        assertEquals((1L..5L).toList(), sent.filter { it.seq > 0 }.map { it.seq })
        assertTrue(sent.filterIsInstance<Samples>().all { it.flags == Samples.FLAG_QUEUED })
        assertEquals(link.tool, sent.last())

        // Live ones aren't marked.
        pen(PenAction.DOWN)
        assertTrue(first.take().filterIsInstance<Samples>().single().flags == 0)

        // The connection goes away in the middle of a stroke, and the PC got as far as 6.
        first.events.onClosed(false)
        assertFalse(state.connected)
        pen(PenAction.MOVE)
        pen(PenAction.UP)
        val second = answer(known = true, lastSeq = 6)
        val rest = second.take().filter { it.seq > 0 }
        assertEquals((7L..10L).toList(), rest.map { it.seq })
        assertTrue(rest.filterIsInstance<Samples>().all { it.flags == Samples.FLAG_QUEUED })

        // A PC that was started again gets everything.
        second.events.onClosed(false)
        assertEquals((1L..10L).toList(), answer(known = false).take().filter { it.seq > 0 }.map { it.seq })
    }

    /** The phone lost the end of its drawing, and the PC still has it. */
    @Test
    fun aPcThatHasMoreThanThePhoneGetsANewDrawing() {
        draw()
        link.start()
        val first = dials.last()
        first.events.onOpen(paired.fingerprint)
        first.take()
        first.events.onMessage(Welcome(Protocol.VERSION, known = true, lastSeq = 9, "Desk"))
        assertEquals("nothing for the drawing that ends here", emptyList<Message>(), first.take())
        assertTrue(first.closed)
        assertFalse(state.connected)
        val second = dials.last()
        second.events.onOpen(paired.fingerprint)
        val hello = second.take().single() as Hello
        assertNotEquals(DRAWING, hello.drawingId)
        assertEquals("the kept drawing has it too", listOf(hello.drawingId), newIds)
        second.events.onMessage(Welcome(Protocol.VERSION, known = false, lastSeq = 0, "Desk"))
        assertTrue(state.connected)
        assertEquals((1L..5L).toList(), second.take().filter { it.seq > 0 }.map { it.seq })

        // It stays that drawing.
        second.events.onClosed(false)
        dials.last().events.onOpen(paired.fingerprint)
        assertEquals(hello, dials.last().take().single())
    }

    @Test
    fun aSlowConnectionIsNotFlooded() {
        repeat(3) { draw() }
        link.start()
        dials.last().waiting = Config.SEND_AHEAD_BYTES
        val wire = answer()
        assertEquals(listOf(link.tool), wire.take())
        pen(PenAction.HOVER)
        assertTrue("a hover never waits", wire.take().isEmpty())
        wire.waiting = 0
        pass(Config.SEND_AGAIN_MS)
        assertEquals((1L..15L).toList(), wire.take().map { it.seq })
        pen(PenAction.HOVER)
        assertTrue(wire.take().single() is Hover)
        pen(PenAction.HOVER_EXIT)
        assertTrue(wire.take().single() is HoverExit)
    }

    @Test
    fun aSilentPcIsGivenUp() {
        link.start()
        val wire = answer()
        pass(Config.SILENCE_MS - 1_000)
        wire.heardNs = nowMs * 1_000_000
        pass(Config.SILENCE_MS - 1_000)
        assertTrue(state.connected)
        pass(1_000 + Config.WATCH_EVERY_MS)
        assertTrue(wire.closed)
        assertFalse(state.connected)
        assertEquals("it calls again at once", 2, dials.size)

        // What the old connection still says is not listened to.
        answer()
        wire.events.onMessage(Refused(Reason.REPLACED.code, Protocol.VERSION))
        wire.events.onClosed(false)
        assertTrue(state.connected)
    }

    @Test
    fun pairingAsksForTheCodeAndForgetsNothingElse() {
        memory.pc = null
        memory.lanAddress = null
        link.start()
        assertTrue("there is nobody to call", dials.isEmpty())
        assertTrue(finder.looking)

        link.pair(lan)
        val wire = dials.single()
        assertNull("any certificate, because the code depends on it", wire.fingerprint)
        wire.events.onOpen(paired.fingerprint)
        val start = wire.take().single() as PairStart
        val pcNonce = "0f".repeat(16)
        wire.events.onMessage(PairNonce(pcNonce))
        val reveal = wire.take().single() as PairReveal
        assertEquals(Pairing(memory.phoneId, reveal.nonce).commitment, start.commit)
        val code = Pairing.codeOf(memory.phoneId, paired.fingerprint, reveal.nonce, pcNonce)

        assertFalse(link.typeCode(if (code == "000000") "000001" else "000000"))
        assertEquals(PairingStep.Code(2), state.pairing)
        assertTrue(wire.take().isEmpty())
        assertTrue(link.typeCode(code))
        assertEquals(PairConfirm, wire.take().single())
        assertNull(memory.pc)
        wire.events.onMessage(PairResult(paired.token, "Desk"))
        assertEquals(paired, memory.pc)
        assertEquals(lan, memory.lanAddress)
        assertNull(state.pairing)
        assertTrue(wire.closed)
        assertEquals(paired.fingerprint, dials.last().fingerprint)
    }

    @Test
    fun threeWrongCodesEndPairing() {
        memory.pc = null
        link.start()
        link.pair(lan)
        val wire = dials.single()
        wire.events.onOpen(paired.fingerprint)
        wire.events.onMessage(PairNonce("0f".repeat(16)))
        repeat(Config.CODE_TRIES) { assertFalse(link.typeCode("no")) }
        assertEquals(PairingStep.Failed(Reason.PAIRING_FAILED), state.pairing)
        assertTrue(wire.closed)
        link.cancelPairing()
        assertNull(state.pairing)

        // A PC that gives a token before the code was typed isn't believed.
        link.pair(lan)
        dials.last().events.onOpen(paired.fingerprint)
        dials.last().events.onMessage(PairNonce("0f".repeat(16)))
        dials.last().events.onMessage(PairResult(paired.token, "Desk"))
        assertTrue(state.pairing is PairingStep.Failed)
        assertNull(memory.pc)
    }

    @Test
    fun aRefusalStopsTheSearch() {
        link.start()
        answer().events.onMessage(Refused(Reason.REPLACED.code, Protocol.VERSION))
        pass(60_000)
        assertEquals(1, dials.size)
        assertEquals(Reason.REPLACED, state.stopped)
        assertEquals("Desk", state.pcName)
        link.connect()
        assertEquals(2, dials.size)

        dials.last().events.onOpen(paired.fingerprint)
        dials.last().events.onMessage(Refused(Reason.NOT_PAIRED.code, Protocol.VERSION))
        assertNull(memory.pc)
        assertNull(state.pcName)
        assertEquals(Reason.NOT_PAIRED, state.stopped)
    }

    @Test
    fun anotherPcAtTheAddressIsReportedAndNeverTold() {
        link.start()
        fail(otherPc = true)
        assertTrue(state.otherPc)
        assertTrue(dials.first().sent.isEmpty())
        answer()
        assertFalse(state.otherPc)
    }

    /** Lines fade without the PC too, so there has to be a way to stop that. */
    @Test
    fun ghostInkCanBeSwitchedWithoutThePc() {
        link.start()
        val wire = answer()
        val on = State(
            Mode.OVERLAY, overlayShown = true, ghost = true, hud = false, ghostSeconds = 3f,
            maxWidths = Config.MAX_WIDTHS, minWidthRatio = 0.25f,
            pressureCurve = 0.7f, minCutoffHz = 3f, beta = 30f, dCutoffHz = 10f,
        )
        wire.events.onMessage(on)
        assertTrue(ink.brush.ghost)
        wire.events.onClosed(false)
        link.setGhost(false)
        assertFalse(ink.brush.ghost)
        assertEquals(on.copy(ghost = false), state.pc)
        val next = answer()
        assertEquals("the PC hears of it", listOf(Ghost(false)), next.take().filterIsInstance<Ghost>())
        next.events.onClosed(false)
        assertEquals("once", emptyList<Ghost>(), answer().take().filterIsInstance<Ghost>())
    }

    /** Every control message, in both directions. */
    @Test
    fun controlsGoToThePcAndItsAnswersAreFollowed() {
        link.setGhost(true) // Without a PC there has never been any ghost ink.
        assertNull(state.pc)
        link.savePng()
        assertEquals(SaveStep.FAILED, state.picture)

        link.start()
        val wire = answer()
        wire.take()
        link.choose(2, Config.COLOURS[1])
        link.setGhost(true)
        link.setMode(Mode.entries[1])
        link.showOverlay(false)
        link.showHud(true)
        link.savePng()
        assertEquals(
            listOf(
                ToolState(2, Config.COLOURS[1]), Ghost(true), SetMode(Mode.entries[1]),
                ShowOverlay(false), Hud(true), SavePng(SaveStep.PLEASE),
            ),
            wire.take(),
        )
        assertEquals(SaveStep.PLEASE, state.picture)
        assertEquals("shown at once, as it is the phone's own", ToolState(2, Config.COLOURS[1]), state.tool)
        assertEquals("shown when the PC says so", null, state.pc)

        wire.events.onMessage(SavePng(SaveStep.SAVED))
        assertEquals(SaveStep.SAVED, state.picture)
        wire.events.onMessage(Target(2.5f))
        assertEquals(2.5f, ink.targetAspect)
        val said = State(
            Mode.entries[1], overlayShown = false, ghost = true, hud = true, ghostSeconds = 1.5f,
            maxWidths = listOf(0.01f, 0.02f, 0.04f), minWidthRatio = 0.5f,
            pressureCurve = 1.5f, minCutoffHz = 2f, beta = 0.5f, dCutoffHz = 3f,
        )
        wire.events.onMessage(said)
        assertEquals(said, state.pc)
        val stats = Stats(10, 5f, 9f, 6f, 11f, 0.4f)
        wire.events.onMessage(stats)
        assertEquals(stats, state.stats)
        wire.events.onMessage(said.copy(hud = false))
        assertEquals("the switch is only for the details", stats, state.stats)
        wire.events.onMessage(said)

        // The next line looks as the PC wants it, also after both were started again.
        draw()
        val begin = wire.take().filterIsInstance<StrokeBegin>().single()
        assertEquals(listOf(0.04f, 0.02f, 1.5f, 2f, 0.5f, 3f), begin.run { listOf(maxWidth, minWidth, pressureCurve, minCutoffHz, beta, dCutoffHz) })
        assertEquals(Config.COLOURS[1], begin.colour)
        assertEquals(StrokeBegin.FLAG_GHOST, begin.flags)
        assertEquals(1.5f, ink.brush.ghostSeconds)
        val again = InkController()
        PcLink(again, 1, Outbox(), memory, "S24", { _, _, _ -> error("not called") }, { _, _ -> })
        assertEquals(2.5f, again.targetAspect)
        assertEquals(0.5f, again.brush.beta)

        // The phone's own undo is sent. One made on the PC isn't sent back.
        assertTrue(ink.undo())
        assertTrue(wire.take().single() is Undo)
        assertTrue(ink.redo())
        wire.take()
        wire.events.onMessage(Clear(1, 99, listOf(begin.strokeId)))
        assertTrue(ink.visible.isEmpty())
        assertTrue(wire.take().isEmpty())
    }

    @Test
    fun aPictureThatNobodyWillAnswerForIsForgotten() {
        link.start()
        var wire = answer()
        link.savePng()
        wire.events.onMessage(SavePng(SaveStep.SAVED))
        link.forgetPicture()
        assertEquals(null, state.picture)
        link.savePng()
        link.stop()
        assertEquals(null, state.picture)
        link.start()
        wire = answer()
        link.savePng()
        wire.events.onMessage(SavePng(SaveStep.FAILED))
        link.stop()
        assertEquals("the user hasn't read it yet", SaveStep.FAILED, state.picture)
    }

    @Test
    fun leavingTheAppEndsEverything() {
        link.start()
        val wire = answer()
        link.stop()
        assertTrue(wire.closed)
        assertFalse(state.connected)
        draw()
        pass(60_000)
        assertEquals(1, dials.size)
        link.start()
        assertEquals((1L..5L).toList(), answer(known = true).take().filter { it.seq > 0 }.map { it.seq })
    }

    private companion object {
        const val DRAWING = 7L
    }
}
