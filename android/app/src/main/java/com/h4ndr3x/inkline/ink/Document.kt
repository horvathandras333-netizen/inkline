package com.h4ndr3x.inkline.ink

import com.h4ndr3x.inkline.protocol.ActionState
import com.h4ndr3x.inkline.protocol.ActionStates
import com.h4ndr3x.inkline.protocol.Clear
import com.h4ndr3x.inkline.protocol.Erase
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.Redo
import com.h4ndr3x.inkline.protocol.Sample
import com.h4ndr3x.inkline.protocol.Samples
import com.h4ndr3x.inkline.protocol.StrokeBegin
import com.h4ndr3x.inkline.protocol.StrokeEnd
import com.h4ndr3x.inkline.protocol.Undo

class Stroke(val begin: StrokeBegin) {
    internal var lastSeq = begin.seq
    private val taken = mutableListOf<Sample>()

    val samples: List<Sample> get() = taken
    var end: StrokeEnd? = null
        internal set

    val isGhost get() = begin.flags and StrokeBegin.FLAG_GHOST != 0

    /** Ended, with every sample there. */
    val isComplete: Boolean get() = end?.sampleCount == taken.size.toLong()

    internal fun add(samples: List<Sample>) {
        taken += samples
    }
}

/**
 * The drawing: strokes, and what was done to them.
 *
 * PROTOCOL.md section 5 is the definition. The PC's twin is
 * `pc/inkline/document.py`, and both run the scenarios in `fixtures/document/`.
 * [onPc] says whose copy this is: it decides ties, and what undo takes back. Only
 * those scenarios ever set it to true here.
 */
class Document(private val onPc: Boolean = false) {
    /** In drawing order: a later stroke lies on top. */
    private val strokes = LinkedHashMap<Long, Stroke>()

    /** The strokes that each erase or clear removes. */
    private val covers = LinkedHashMap<Long, MutableSet<Long>>()
    private val clearsFromPc = mutableListOf<Long>()

    /** Revision and "undone" of each action that was ever undone. */
    private val states = LinkedHashMap<Long, Known>()
    private val undoable = mutableListOf<Long>()
    private val redoable = mutableListOf<Long>()

    private data class Known(val revision: Long, val undone: Boolean)

    /**
     * Take in one message. False if it changed nothing.
     *
     * A repeated message changes nothing, and an action may arrive before the
     * stroke it names.
     */
    fun apply(message: Message, fromPc: Boolean = false): Boolean = when (message) {
        is StrokeBegin -> if (message.strokeId in strokes) {
            false
        } else {
            strokes[message.strokeId] = Stroke(message)
            newAction(message.strokeId, fromPc)
            true
        }
        is Samples -> open(message.strokeId, message.seq)?.add(message.samples) != null
        is StrokeEnd -> open(message.strokeId, message.seq)?.apply { end = message } != null
        is Erase -> cover(message.actionId, message.strokeIds, fromPc, isClear = false)
        is Clear -> cover(message.actionId, message.strokeIds, fromPc, isClear = true)
        is Undo -> setState(message.actionId, Known(message.revision, undone = true), fromPc)
        is Redo -> setState(message.actionId, Known(message.revision, undone = false), fromPc)
        is ActionStates -> message.states.count { (id, revision, undone) ->
            setState(id, Known(revision, undone), fromPc)
        } > 0
        else -> false
    }

    /** The strokes to draw, bottom first. */
    fun visible(): List<Stroke> {
        val covered = covered()
        return strokes.values.filter { isActive(it.begin.strokeId) && it.begin.strokeId !in covered }
    }

    /**
     * A ghost stroke has faded. It is gone, and neither undo nor redo brings it back
     *. Only this side's copy changes: the other side sees to its own.
     */
    fun forget(strokeId: Long) {
        strokes.remove(strokeId)
    }

    /** Those that no STROKE_END has come for. */
    fun unfinished(): List<Stroke> = strokes.values.filter { it.end == null }

    // --- What the user does on this side. [seq] gives the next number of this direction.

    val canUndo get() = lastUndoable() != null
    val canRedo get() = lastRedoable() != null
    val canClear get() = visible().any { it.end != null }

    /** Takes back the last action. The message is for the other side. */
    fun undo(seq: () -> Long): Undo? {
        val id = lastUndoable() ?: return null
        return Undo(seq(), id, revision(id) + 1).also {
            apply(it, onPc)
            redoable += id
        }
    }

    fun redo(seq: () -> Long): Redo? {
        val id = lastRedoable() ?: return null
        redoable.removeAt(redoable.lastIndex)
        return Redo(seq(), id, revision(id) + 1).also { apply(it, onPc) }
    }

    /** Removes every finished stroke that can be seen. Nothing if there is none. */
    fun clear(actionId: Long, seq: () -> Long): List<Clear> = visible()
        .filter { it.end != null }
        .map { it.begin.strokeId }
        .chunked(Protocol.MAX_ERASED) { Clear(seq(), actionId, it.toList()) }
        .onEach { apply(it, onPc) }

    /** After a reconnect: what the other side may have missed (PROTOCOL.md 10.3). */
    fun toldAgain(): List<Message> {
        val clears = clearsFromPc.flatMap { id ->
            covers.getValue(id).chunked(Protocol.MAX_ERASED) { Clear(0, id, it.toList()) }
        }
        val all = states.map { (id, known) -> ActionState(id, known.revision, known.undone) }
        return clears + all.chunked(Protocol.MAX_STATES) { ActionStates(it.toList()) }
    }

    // ---

    /** The stroke that takes in the message with this [seq], or null if it is to be ignored. */
    private fun open(strokeId: Long, seq: Long): Stroke? = strokes[strokeId]
        ?.takeIf { it.end == null && seq > it.lastSeq }
        ?.also { it.lastSeq = seq }

    private fun newAction(id: Long, fromPc: Boolean) {
        redoable.clear()
        if (onPc || !fromPc) undoable += id
    }

    private fun cover(id: Long, strokeIds: List<Long>, fromPc: Boolean, isClear: Boolean): Boolean {
        val covered = covers.getOrPut(id) {
            newAction(id, fromPc)
            if (isClear && fromPc) clearsFromPc += id
            mutableSetOf()
        }
        return covered.addAll(strokeIds)
    }

    private fun setState(id: Long, new: Known, fromPc: Boolean): Boolean {
        val known = states[id] ?: NEVER_UNDONE
        val taken = new.revision > known.revision || (new.revision == known.revision && fromPc && new != known)
        if (taken) states[id] = new
        return taken
    }

    private fun isActive(id: Long) = states[id]?.undone != true
    private fun revision(id: Long) = states[id]?.revision ?: 0

    /** How many active erases and clears name each stroke. */
    private fun covered(): Map<Long, Int> {
        val counts = HashMap<Long, Int>()
        for ((id, strokeIds) in covers) {
            if (isActive(id)) strokeIds.forEach { counts.merge(it, 1, Int::plus) }
        }
        return counts
    }

    /** The last action whose undo would change what can be seen. */
    private fun lastUndoable(): Long? {
        val covered = covered()
        fun shows(id: Long, byOthers: Int) = id in strokes && isActive(id) && (covered[id] ?: 0) == byOthers
        return undoable.lastOrNull { id ->
            isActive(id) && covers[id].let { strokeIds ->
                if (strokeIds != null) strokeIds.any { shows(it, 1) } else strokes[id]?.end != null && shows(id, 0)
            }
        }
    }

    private fun lastRedoable(): Long? {
        while (redoable.isNotEmpty() && redoable.last().let { isActive(it) || hasFaded(it) }) {
            redoable.removeAt(redoable.lastIndex)
        }
        return redoable.lastOrNull()
    }

    /** Every stroke that this action is about is gone. */
    private fun hasFaded(id: Long) = covers[id]?.none { it in strokes } ?: (id !in strokes)

    private companion object {
        val NEVER_UNDONE = Known(0, undone = false)
    }
}
