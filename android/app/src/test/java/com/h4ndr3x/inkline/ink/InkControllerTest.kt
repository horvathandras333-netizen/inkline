package com.h4ndr3x.inkline.ink

import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.input.PenAction
import com.h4ndr3x.inkline.input.PenEvent
import com.h4ndr3x.inkline.input.PenPoint
import com.h4ndr3x.inkline.protocol.Erase
import com.h4ndr3x.inkline.protocol.Hover
import com.h4ndr3x.inkline.protocol.HoverExit
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.Sample
import com.h4ndr3x.inkline.protocol.Samples
import com.h4ndr3x.inkline.protocol.StrokeBegin
import com.h4ndr3x.inkline.protocol.StrokeEnd
import com.h4ndr3x.inkline.protocol.Undo
import com.h4ndr3x.inkline.protocol.seq
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the pen does, and the messages and the drawing that must come out of it. */
class InkControllerTest {
    /** 1000 px high and 2:1, so a share of the target is easy to read as pixels. */
    private val frame = TargetFrame(left = 100f, top = 50f, height = 1000f, aspect = 2f)
    private val display = object : InkDisplay {
        var extended = 0
        var redrawn = 0
        override fun extend(curve: StrokeCurve) { extended++ }
        override fun redraw() { redrawn++ }
    }
    private val messages = mutableListOf<Message>()
    private var lastId = 0L
    private val ink = InkController(newId = { ++lastId }, nowNs = { now }).also {
        it.targetAspect = frame.aspect
        it.display = display
        it.listeners += InkListener { message, bytes ->
            messages += message
            assertArrayEquals(Protocol.encode(message), bytes)
        }
    }
    private var now = 1_000_000L

    /** Places are in thousandths of the target's height. */
    private fun point(x: Int, y: Int, pressure: Float = 0.5f): PenPoint {
        now += 4_000_000L
        return PenPoint(now, frame.left + x, frame.top + y, pressure, tilt = 0.3f, orientation = -0.7f)
    }

    private fun pen(
        action: PenAction,
        vararg points: PenPoint,
        eraser: Boolean = false,
        side: Boolean = false,
    ) = ink.onPen(PenEvent(action, now, points.toList(), eraser, side), frame)

    private fun drawLine(fromX: Int, toX: Int, y: Int): Long {
        pen(PenAction.DOWN, point(fromX, y))
        for (step in 1..10) pen(PenAction.MOVE, point(fromX + (toX - fromX) * step / 10, y))
        pen(PenAction.UP, point(toX, y))
        return messages.filterIsInstance<StrokeBegin>().last().strokeId
    }

    private inline fun <reified T : Message> sent() = messages.filterIsInstance<T>()
    private val visible get() = ink.visible.map { it.begin.strokeId }

    @Test
    fun aStrokeCarriesEverySampleInOrder() {
        pen(PenAction.DOWN, point(200, 100, 0.2f))
        // One event with two older samples in it.
        pen(PenAction.MOVE, point(210, 110, 0.3f), point(220, 120, 0.4f), point(230, 130, 0.5f))
        pen(PenAction.UP, point(240, 140, 0f))

        assertEquals(
            listOf(StrokeBegin::class, Samples::class, Samples::class, Samples::class, StrokeEnd::class),
            messages.map { it::class },
        )
        assertEquals(listOf(1L, 2L, 3L, 4L, 5L), seqs())
        assertEquals(listOf(1, 3, 1), sent<Samples>().map { it.samples.size })
        val samples = sent<Samples>().flatMap { it.samples }
        assertEquals(listOf(0.1f, 0.105f, 0.11f, 0.115f, 0.12f), samples.map { it.x })
        assertEquals(listOf(0.1f, 0.11f, 0.12f, 0.13f, 0.14f), samples.map { it.y })
        assertEquals(listOf(0.2f, 0.3f, 0.4f, 0.5f, 0f), samples.map { it.pressure })
        assertEquals(listOf(Sample.FLAG_PEN_DOWN, 0, 0, 0, Sample.FLAG_PEN_UP), samples.map { it.flags })
        assertTrue(samples.all { it.tilt == 0.3f && it.orientation == -0.7f })
        assertEquals(5L, sent<StrokeEnd>().single().sampleCount)
        assertEquals(now, sent<StrokeEnd>().single().tNs)
        assertTrue(ink.visible.single().finished)
    }

    @Test
    fun aStrokeSaysHowItLooks() {
        ink.brush = Brush(colour = Config.COLOURS[1], maxWidth = Config.MAX_WIDTHS[2])
        drawLine(100, 300, 100)
        val begin = sent<StrokeBegin>().single()
        assertEquals(Config.COLOURS[1], begin.colour)
        assertEquals(0.01f, begin.maxWidth)
        assertEquals(0.0025f, begin.minWidth)
        assertEquals(Config.BETA, begin.beta)
    }

    @Test
    fun aLongEventIsSplit() {
        pen(PenAction.DOWN, point(100, 100))
        pen(PenAction.MOVE, *Array(Protocol.MAX_SAMPLES + 10) { point(100 + it, 100) })
        pen(PenAction.UP, point(500, 100))
        assertEquals(listOf(1, 256, 10, 1), sent<Samples>().map { it.samples.size })
        assertEquals(268L, sent<StrokeEnd>().single().sampleCount)
        assertEquals((1L..6L).toList(), seqs())
    }

    @Test
    fun aCancelledStrokeStays() {
        pen(PenAction.DOWN, point(100, 100))
        pen(PenAction.MOVE, point(150, 100))
        pen(PenAction.CANCEL)
        assertEquals(2L, sent<StrokeEnd>().single().sampleCount)
        assertTrue(sent<Samples>().flatMap { it.samples }.none { it.flags and Sample.FLAG_PEN_UP != 0 })
        assertEquals(1, visible.size)
        pen(PenAction.MOVE, point(200, 100))
        assertEquals("the pen was not down any more", 2, sent<Samples>().size)
    }

    @Test
    fun aMissingLiftEndsTheStrokeAtTheNextTouch() {
        pen(PenAction.DOWN, point(100, 100))
        pen(PenAction.MOVE, point(150, 100))
        drawLine(100, 300, 500)
        assertEquals(2, sent<StrokeBegin>().size)
        assertEquals(sent<StrokeBegin>().map { it.strokeId }, sent<StrokeEnd>().map { it.strokeId })
        assertTrue(ink.visible.all { it.finished })
    }

    @Test
    fun timesNeverGoBack() {
        val down = point(100, 100)
        pen(PenAction.DOWN, down)
        pen(PenAction.MOVE, point(110, 100).copy(tNs = down.tNs - 5), point(120, 100))
        val times = sent<Samples>().flatMap { it.samples }.map { it.tNs }
        assertEquals(times.sorted(), times)
    }

    @Test
    fun aTouchOutsideTheTargetDrawsNothing() {
        pen(PenAction.DOWN, point(-20, 100))
        pen(PenAction.MOVE, point(100, 100))
        pen(PenAction.MOVE, point(300, 100))
        pen(PenAction.UP, point(400, 100))
        assertTrue(messages.isEmpty())
        assertEquals(0, display.extended)
    }

    @Test
    fun aStrokeThatLeavesTheTargetKeepsItsPlace() {
        pen(PenAction.DOWN, point(1900, 100))
        pen(PenAction.MOVE, point(2100, 100))
        pen(PenAction.UP, point(1900, 1200))
        val samples = sent<Samples>().flatMap { it.samples }
        assertEquals(listOf(0.95f, 1.05f, 0.95f), samples.map { it.x })
        assertEquals(1.2f, samples.last().y)
        assertEquals(1, visible.size)
    }

    @Test
    fun theEraserEndTakesWholeStrokes() = erasing(eraser = true, side = false)

    @Test
    fun theSideButtonTakesWholeStrokes() = erasing(eraser = false, side = true)

    private fun erasing(eraser: Boolean, side: Boolean) {
        val first = drawLine(100, 600, 200)
        val second = drawLine(100, 600, 400)
        val third = drawLine(100, 600, 600)
        messages.clear()

        // Down through the first two lines. The steps are far apart: no sample lies on a line.
        pen(PenAction.DOWN, point(300, 100), eraser = eraser, side = side)
        pen(PenAction.MOVE, point(300, 300), eraser = eraser, side = side)
        // The button is let go before the pen is lifted. It stays an eraser.
        pen(PenAction.MOVE, point(300, 500), eraser = eraser)
        pen(PenAction.UP, point(300, 500), eraser = eraser)

        assertEquals(listOf(third), visible)
        assertTrue(sent<StrokeBegin>().isEmpty() && sent<Samples>().isEmpty())
        assertEquals(listOf(listOf(first), listOf(second)), sent<Erase>().map { it.strokeIds })
        assertEquals("one drag is one action", 1, sent<Erase>().map { it.actionId }.toSet().size)
        assertTrue(sent<Hover>().isNotEmpty())
        assertTrue(sent<Hover>().all { it.flags == Hover.FLAG_ERASING })
        assertEquals(0.5f, sent<Hover>().last().y)

        // The next drag is another action.
        pen(PenAction.DOWN, point(300, 600), eraser = true)
        pen(PenAction.UP, point(300, 600), eraser = true)
        assertTrue(visible.isEmpty())
        assertEquals(2, sent<Erase>().map { it.actionId }.toSet().size)
    }

    @Test
    fun theButtonInTheMiddleOfAStrokeDoesNotEraseIt() {
        pen(PenAction.DOWN, point(100, 100))
        pen(PenAction.MOVE, point(200, 100), side = true)
        pen(PenAction.MOVE, point(300, 100), side = true)
        pen(PenAction.UP, point(400, 100))
        assertTrue(sent<Erase>().isEmpty())
        assertEquals(1, visible.size)
        val button = Sample.FLAG_SIDE_BUTTON
        assertEquals(
            listOf(Sample.FLAG_PEN_DOWN, button, button, Sample.FLAG_PEN_UP),
            sent<Samples>().flatMap { it.samples }.map { it.flags },
        )
    }

    @Test
    fun theEraserReachesItsRadiusAndNoFurther() {
        ink.brush = Brush(minWidth = 0.01f, maxWidth = 0.01f)
        drawLine(100, 600, 200)
        // The line's edge is 5 below its middle, the eraser reaches 10 further.
        pen(PenAction.DOWN, point(300, 217), eraser = true)
        pen(PenAction.UP, point(320, 217), eraser = true)
        assertEquals(1, visible.size)
        pen(PenAction.DOWN, point(300, 213), eraser = true)
        assertTrue(visible.isEmpty())
    }

    @Test
    fun aDotCanBeErased() {
        pen(PenAction.DOWN, point(500, 500))
        pen(PenAction.UP, point(500, 500))
        assertEquals(1, ink.visible.single().points.size)
        pen(PenAction.DOWN, point(520, 520), eraser = true)
        assertEquals(1, visible.size)
        pen(PenAction.MOVE, point(480, 480), eraser = true)
        assertTrue(visible.isEmpty())
    }

    @Test
    fun whatLiesOutsideTheTargetIsNotErased() {
        pen(PenAction.DOWN, point(1900, 500))
        for (x in 1910..2200 step 10) pen(PenAction.MOVE, point(x, 500))
        pen(PenAction.UP, point(2200, 500))
        // Across the part that nobody can see.
        pen(PenAction.DOWN, point(2100, 400), eraser = true)
        pen(PenAction.MOVE, point(2100, 600), eraser = true)
        assertEquals(1, visible.size)
        // An eraser may begin outside and come in.
        pen(PenAction.MOVE, point(2100, 500), eraser = true)
        pen(PenAction.MOVE, point(1950, 500), eraser = true)
        assertTrue(visible.isEmpty())
    }

    @Test
    fun hoverFollowsThePenUntilItLeaves() {
        pen(PenAction.HOVER, point(200, 100), point(400, 300))
        pen(PenAction.HOVER, point(500, 300), side = true)
        pen(PenAction.HOVER_EXIT, point(500, 300))
        pen(PenAction.HOVER_EXIT, point(500, 300))
        assertEquals(listOf(Hover::class, Hover::class, HoverExit::class), messages.map { it::class })
        assertEquals("the newest place counts", 0.2f to 0.3f, sent<Hover>().first().let { it.x to it.y })
        assertEquals(listOf(0, Hover.FLAG_ERASING), sent<Hover>().map { it.flags })
        assertEquals(0, display.extended + display.redrawn)
    }

    @Test
    fun drawingEndsTheHover() {
        pen(PenAction.HOVER, point(200, 100))
        pen(PenAction.DOWN, point(200, 100))
        assertEquals(
            listOf(Hover::class, HoverExit::class, StrokeBegin::class, Samples::class),
            messages.map { it::class },
        )
    }

    @Test
    fun anotherTargetShapeKeepsTheDrawing() {
        drawLine(100, 600, 200)
        pen(PenAction.DOWN, point(100, 700))
        for (x in 150..600 step 50) pen(PenAction.MOVE, point(x, 700))
        val before = ink.visible.map { it.points.last().x }
        ink.targetAspect = 1f
        assertEquals("once for the line, once for the shape", 2, display.redrawn)
        ink.visible.zip(before) { curve, x -> assertEquals(x / 2, curve.points.last().x, 0.01) }
        assertEquals(listOf(true, false), ink.visible.map { it.finished })
        // The stroke that was being drawn goes on.
        pen(PenAction.UP, point(600, 700))
        assertTrue(ink.visible.all { it.finished })
    }

    @Test
    fun ghostInkIsSettledWhenThePenTouchesDown() {
        ink.brush = Brush(ghost = true)
        pen(PenAction.DOWN, point(200, 100))
        ink.brush = Brush(ghost = false)
        pen(PenAction.UP, point(300, 100))
        drawLine(200, 300, 200)
        assertEquals(listOf(StrokeBegin.FLAG_GHOST, 0), sent<StrokeBegin>().map { it.flags })
        assertTrue(ink.isFading)
    }

    @Test
    fun aGhostStrokeFadesAndStaysGone() {
        val lasting = drawLine(200, 300, 100)
        ink.brush = Brush(ghost = true, ghostSeconds = 2f)
        pen(PenAction.DOWN, point(200, 200))
        passSeconds(5.0)
        ink.dropFaded()
        assertFalse("not while the pen is down", ink.isFading)
        pen(PenAction.UP, point(300, 200))
        val lines = ink.visible.toList()
        assertEquals(listOf(1f, 1f), lines.map(ink::opacity))
        passSeconds(1.0)
        assertEquals(listOf(1f, 0.5f), lines.map(ink::opacity))
        assertEquals(2, ink.visible.size)
        passSeconds(1.0)
        ink.dropFaded()
        assertEquals(listOf(lasting), visible)
        assertFalse(ink.isFading)

        // Undo passes over it and takes back the line before it.
        assertTrue(ink.undo())
        assertEquals(lasting, sent<Undo>().single().actionId)
        assertTrue(ink.redo())
        assertEquals(Possible(undo = true, redo = false, clear = true), ink.possible.value)
    }

    @Test
    fun whatFadedCanNeitherBeUndoneNorRedone() {
        ink.brush = Brush(ghost = true, ghostSeconds = 2f)
        drawLine(200, 300, 100)
        ink.undo()
        assertEquals(Possible(redo = true), ink.possible.value)
        passSeconds(2.0)
        assertFalse(ink.redo())
        drawLine(200, 300, 100)
        ink.clear()
        assertEquals(Possible(undo = true), ink.possible.value)
        passSeconds(2.0)
        assertFalse(ink.undo())
        assertEquals(Possible(), ink.possible.value)
        assertFalse(ink.clear())
    }

    @Test
    fun aGhostStrokeThatFadedWhileTheAppWasAwayDoesNotComeBack() {
        ink.brush = Brush(ghost = true)
        drawLine(200, 300, 100)
        passSeconds(Config.GHOST_SECONDS - 1.0)
        val fresh = drawLine(200, 300, 200)
        passSeconds(1.5)
        val kept = messages.toList()
        fun restored(at: Long) = InkController(nowNs = { at }).apply { restore(kept) }
        val again = restored(now)
        assertEquals(listOf(fresh), again.visible.map { it.begin.strokeId })
        assertEquals(0.5f, again.opacity(again.visible.single()), 0.01f)
        assertEquals("the phone was started anew", 0, restored(at = 0).visible.size)
        // The PC takes no message with a number it has seen.
        val told = mutableListOf<Message>()
        again.listeners += InkListener { message, _ -> told += message }
        again.clear()
        assertTrue(told.single().seq > kept.maxOf { it.seq })
    }

    @Test
    fun theButtonsKnowWhatIsPossible() {
        assertEquals(Possible(), ink.possible.value)
        pen(PenAction.DOWN, point(200, 100))
        assertEquals("not in the middle of the only line", Possible(), ink.possible.value)
        pen(PenAction.UP, point(300, 100))
        assertEquals(Possible(undo = true, clear = true), ink.possible.value)
        // An erase is an action of its own.
        pen(PenAction.DOWN, point(250, 100), eraser = true)
        pen(PenAction.UP, point(250, 100), eraser = true)
        assertEquals(Possible(undo = true), ink.possible.value)
        ink.undo()
        assertEquals(Possible(undo = true, redo = true, clear = true), ink.possible.value)
        ink.onPcAction(Undo(1, visible.single(), 1))
        assertEquals(false, ink.possible.value.clear)
    }

    private fun passSeconds(seconds: Double) {
        now += (seconds * 1e9).toLong()
    }

    @Test
    fun whoeverGetsTheMessagesHasTheSameDrawing() {
        drawLine(100, 600, 200)
        val erased = drawLine(100, 600, 400)
        drawLine(100, 600, 600)
        pen(PenAction.DOWN, point(300, 390), side = true)
        pen(PenAction.UP, point(300, 410), side = true)
        val other = Document()
        messages.forEach { other.apply(Protocol.decode(Protocol.encode(it))) }
        assertEquals(visible, other.visible().map { it.begin.strokeId })
        assertFalse(erased in visible)
        assertTrue(other.visible().all { it.isComplete })
    }

    private fun seqs() = messages.mapNotNull {
        when (it) {
            is StrokeBegin -> it.seq
            is Samples -> it.seq
            is StrokeEnd -> it.seq
            is Erase -> it.seq
            else -> null
        }
    }
}
