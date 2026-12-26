package com.h4ndr3x.inkline.ink

import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.input.PenAction
import com.h4ndr3x.inkline.input.PenEvent
import com.h4ndr3x.inkline.input.PenPoint
import com.h4ndr3x.inkline.protocol.ActionStates
import com.h4ndr3x.inkline.protocol.Clear
import com.h4ndr3x.inkline.protocol.Colour
import com.h4ndr3x.inkline.protocol.Erase
import com.h4ndr3x.inkline.protocol.Hover
import com.h4ndr3x.inkline.protocol.HoverExit
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.Redo
import com.h4ndr3x.inkline.protocol.Sample
import com.h4ndr3x.inkline.protocol.Samples
import com.h4ndr3x.inkline.protocol.StrokeBegin
import com.h4ndr3x.inkline.protocol.StrokeEnd
import com.h4ndr3x.inkline.protocol.Undo
import com.h4ndr3x.inkline.protocol.seq
import kotlin.random.Random
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** How the next stroke will look. */
data class Brush(
    val colour: Colour = Config.COLOURS[Config.FIRST_COLOUR],
    val maxWidth: Float = Config.MAX_WIDTHS[Config.FIRST_SIZE],
    val minWidth: Float = maxWidth * Config.MIN_WIDTH_RATIO,
    val pressureCurve: Float = Config.PRESSURE_CURVE,
    val minCutoffHz: Float = Config.MIN_CUTOFF_HZ,
    val beta: Float = Config.BETA,
    val dCutoffHz: Float = Config.D_CUTOFF_HZ,
    /** It fades, and is gone [ghostSeconds] after the pen was lifted. */
    val ghost: Boolean = false,
    val ghostSeconds: Float = Config.GHOST_SECONDS,
)

/** What undo, redo and clear could do now. */
data class Possible(val undo: Boolean = false, val redo: Boolean = false, val clear: Boolean = false)

/** Shows the drawing. */
interface InkDisplay {
    /** [curve], the stroke being drawn, has new points. */
    fun extend(curve: StrokeCurve)

    /** Something else than the end of the live stroke has changed. */
    fun redraw()
}

/** Gets every message the phone makes, together with its bytes. */
fun interface InkListener {
    fun onMessage(message: Message, bytes: ByteArray)
}

/**
 * Turns what the pen does into messages, and holds the drawing they make.
 *
 * The drawing changes only through those messages, so whoever gets them all (the
 * PC, a recording) ends up with the same one. Everything here runs on the main
 * thread.
 *
 * What the pen is, is settled when it touches down: with its side button held or
 * its eraser end it erases, otherwise it draws, until it is lifted. A button
 * pressed by accident in the middle of a line would otherwise delete that line.
 */
class InkController(
    private val newId: () -> Long = ::randomId,
    /** On the clock of the samples. */
    private val nowNs: () -> Long = System::nanoTime,
) {
    val listeners = mutableListOf<InkListener>()
    var display: InkDisplay? = null
    var brush = Brush()

    /** Width divided by height of what the PC shows. */
    var targetAspect: Float = Config.DEFAULT_TARGET_ASPECT
        set(value) {
            if (field == value) return
            field = value
            curves.clear()
            refreshCurves()
        }

    private val document = Document()
    private val canDo = MutableStateFlow(Possible())
    val possible: StateFlow<Possible> = canDo

    /** The lines of the visible strokes, by stroke ID and bottom first. */
    private val curves = LinkedHashMap<Long, StrokeCurve>()

    /** When the pen was lifted from each ghost stroke that hasn't gone yet. */
    private val fading = HashMap<Long, Long>()
    private var seq = 0L
    private var hovering = false
    private var touch: Touch? = null

    /** The lines to show, bottom first. The one being drawn isn't finished yet. */
    val visible: Collection<StrokeCurve> get() = curves.values

    private sealed interface Touch
    private class Drawing(val strokeId: Long) : Touch {
        var sent = 0L
        var lastTNs = Long.MIN_VALUE
    }
    private class Erasing(val actionId: Long) : Touch {
        var last: Sample? = null
    }
    /** It began outside the target, so it draws nothing. */
    private data object Outside : Touch

    /** Takes in what the pen did, on a canvas whose target lies at [frame]. */
    fun onPen(event: PenEvent, frame: TargetFrame) {
        when (event.action) {
            PenAction.HOVER -> hover(event.points.last(), frame, event.erases)
            PenAction.HOVER_EXIT -> stopHovering(event.tNs)
            PenAction.DOWN -> {
                end(event.tNs) // Only if the pen was never seen to lift.
                touch = begin(event, frame)
                move(event, frame, Sample.FLAG_PEN_DOWN, 0)
            }
            PenAction.MOVE -> move(event, frame, 0, 0)
            PenAction.UP -> {
                move(event, frame, 0, Sample.FLAG_PEN_UP)
                end(event.tNs)
            }
            PenAction.CANCEL -> end(event.tNs)
        }
    }

    /** Takes back the last action made on the phone. False if there is none. */
    fun undo(): Boolean {
        dropFaded()
        return document.undo { ++seq }.also { it?.let(::tell) } != null
    }

    fun redo(): Boolean {
        dropFaded()
        return document.redo { ++seq }.also { it?.let(::tell) } != null
    }

    /** Removes every finished stroke, as one action. False if there is none. */
    fun clear(): Boolean {
        dropFaded()
        return document.clear(newId()) { ++seq }.onEach(::tell).isNotEmpty()
    }

    // --- ghost ink

    /** How solid this line is to be shown now, from 0 to 1. */
    fun opacity(curve: StrokeCurve): Float =
        fading[curve.begin.strokeId]?.let { ghostOpacity(nowNs() - it, brush.ghostSeconds) } ?: 1f

    /** Takes out the ghost strokes that have faded. The display calls it before it paints. */
    fun dropFaded() {
        val gone = fading.filterValues { ghostOpacity(nowNs() - it, brush.ghostSeconds) == 0f }.keys
        if (gone.isEmpty()) return
        gone.forEach {
            document.forget(it)
            curves.remove(it)
        }
        fading -= gone
        updatePossible()
    }

    /** The drawing looks different a moment later, although nobody draws. */
    val isFading get() = fading.isNotEmpty()

    /**
     * Takes back a drawing from last time. A line that was being drawn when the app
     * ended is finished now, and the listeners hear of that.
     *
     * The last messages may be missing in [messages], although the PC has them. So the
     * numbers go on after a jump, and none of theirs is used a second time.
     */
    fun restore(messages: List<Message>) {
        messages.forEach { document.apply(it, fromPc = it.seq == 0L) }
        seq = messages.maxOfOrNull { it.seq } ?: 0
        if (seq > 0) seq += Random.nextLong(1, Config.SEQ_JUMP + 1)
        for (stroke in document.unfinished()) {
            val tNs = stroke.samples.lastOrNull()?.tNs ?: 0
            emit(StrokeEnd(++seq, stroke.begin.strokeId, stroke.samples.size.toLong(), tNs))
        }
        for (stroke in document.visible().filter { it.isGhost }) {
            val id = stroke.begin.strokeId
            if (stroke.hasFaded(nowNs(), brush.ghostSeconds)) document.forget(id) else fading[id] = stroke.end!!.tNs
        }
        refreshCurves()
    }

    /** An action made on the PC. The phone's listeners hear of it with seq 0. */
    fun onPcAction(message: Message) {
        val heard = when (message) {
            is Undo -> message.copy(seq = 0)
            is Redo -> message.copy(seq = 0)
            is Clear -> message.copy(seq = 0)
            is ActionStates -> message
            else -> return
        }
        if (!document.apply(heard, fromPc = true)) return
        refreshCurves()
        val bytes = Protocol.encode(heard)
        listeners.forEach { it.onMessage(heard, bytes) }
    }

    /** What the PC may have missed (PROTOCOL.md 10.3). */
    fun toldAgain(): List<Message> = document.toldAgain()

    private fun begin(event: PenEvent, frame: TargetFrame): Touch {
        if (event.erases) return Erasing(newId())
        stopHovering(event.tNs)
        val at = event.points.first().toSample(frame)
        if (at.isOutside) return Outside
        return Drawing(newId()).also { drawing ->
            emit(
                StrokeBegin(
                    seq = ++seq,
                    strokeId = drawing.strokeId,
                    flags = if (brush.ghost) StrokeBegin.FLAG_GHOST else 0,
                    colour = brush.colour,
                    minWidth = brush.minWidth,
                    maxWidth = brush.maxWidth,
                    pressureCurve = brush.pressureCurve,
                    minCutoffHz = brush.minCutoffHz,
                    beta = brush.beta,
                    dCutoffHz = brush.dCutoffHz,
                ),
            )
        }
    }

    private fun move(event: PenEvent, frame: TargetFrame, firstFlag: Int, lastFlag: Int) {
        when (val touch = touch) {
            is Drawing -> draw(touch, event, frame, firstFlag, lastFlag)
            is Erasing -> erase(touch, event, frame)
            Outside, null -> Unit
        }
    }

    private fun draw(touch: Drawing, event: PenEvent, frame: TargetFrame, firstFlag: Int, lastFlag: Int) {
        val side = if (event.sideButton) Sample.FLAG_SIDE_BUTTON else 0
        val samples = event.points.mapIndexed { i, point ->
            // The receiver relies on samples that never go back in time.
            touch.lastTNs = maxOf(touch.lastTNs, point.tNs)
            val first = if (i == 0) firstFlag else 0
            val last = if (i == event.points.lastIndex) lastFlag else 0
            point.toSample(frame).copy(tNs = touch.lastTNs, flags = side or first or last)
        }
        for (part in samples.chunked(Protocol.MAX_SAMPLES)) {
            touch.sent += part.size
            emit(Samples(++seq, touch.strokeId, flags = 0, part))
        }
    }

    private fun erase(touch: Erasing, event: PenEvent, frame: TargetFrame) {
        val hit = LinkedHashSet<Long>()
        for (sample in event.points.map { it.toSample(frame) }) {
            val from = touch.last ?: sample
            touch.last = sample
            // What lies outside the target can't be seen, so it can't be erased either.
            if (from.isOutside && sample.isOutside) continue
            for ((id, curve) in curves) {
                if (id !in hit && curve.isTouched(from.place, sample.place, ERASER_RADIUS)) hit += id
            }
        }
        for (ids in hit.chunked(Protocol.MAX_ERASED)) emit(Erase(++seq, touch.actionId, ids))
        event.points.lastOrNull()?.let { hover(it, frame, erasing = true) }
    }

    private fun end(tNs: Long) {
        (touch as? Drawing)?.let { emit(StrokeEnd(++seq, it.strokeId, it.sent, maxOf(tNs, it.lastTNs))) }
        touch = null
    }

    private fun hover(point: PenPoint, frame: TargetFrame, erasing: Boolean) {
        hovering = true
        val flags = if (erasing) Hover.FLAG_ERASING else 0
        emit(Hover(point.tNs, frame.shareX(point.x), frame.shareY(point.y), flags))
    }

    private fun stopHovering(tNs: Long) {
        if (hovering) emit(HoverExit(tNs))
        hovering = false
    }

    /** The one way in for every change, the phone's own included. */
    private fun emit(message: Message) {
        val bytes = Protocol.encode(message)
        if (document.apply(message)) show(message)
        listeners.forEach { it.onMessage(message, bytes) }
    }

    /** An action that the drawing has already taken in. */
    private fun tell(message: Message) {
        refreshCurves()
        val bytes = Protocol.encode(message)
        listeners.forEach { it.onMessage(message, bytes) }
    }

    private fun show(message: Message) {
        when (message) {
            is Samples -> curves[message.strokeId]?.let {
                it.add(message.samples)
                display?.extend(it)
            }
            is StrokeEnd -> {
                curves[message.strokeId]?.let {
                    it.finish()
                    if (it.begin.flags and StrokeBegin.FLAG_GHOST != 0) fading[message.strokeId] = message.tNs
                }
                updatePossible()
                display?.redraw()
            }
            is StrokeBegin -> {
                curves[message.strokeId] = StrokeCurve(message, targetAspect)
                updatePossible()
            }
            else -> refreshCurves()
        }
    }

    /** Matches the lines with the drawing again. Only the ones that are missing are worked out. */
    private fun refreshCurves() {
        val known = HashMap(curves)
        curves.clear()
        for (stroke in document.visible()) {
            curves[stroke.begin.strokeId] = known[stroke.begin.strokeId]
                ?: StrokeCurve(stroke.begin, targetAspect).apply {
                    add(stroke.samples)
                    if (stroke.end != null) finish()
                }
        }
        updatePossible()
        display?.redraw()
    }

    private fun updatePossible() {
        canDo.value = document.run { Possible(canUndo, canRedo, canClear) }
    }

    private val Sample.isOutside get() = x !in 0f..1f || y !in 0f..1f
    private val Sample.place get() = Place(x.toDouble() * targetAspect, y.toDouble())

    private fun PenPoint.toSample(frame: TargetFrame) =
        Sample(tNs, frame.shareX(x), frame.shareY(y), pressure, tilt, orientation)

    companion object {
        private const val ERASER_RADIUS = Config.ERASER_RADIUS.toDouble()

        /** 0 is never an ID. */
        fun randomId(): Long = generateSequence { Random.nextLong() }.first { it != 0L }
    }
}
