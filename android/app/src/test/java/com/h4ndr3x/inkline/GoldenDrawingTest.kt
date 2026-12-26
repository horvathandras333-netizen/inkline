package com.h4ndr3x.inkline

import com.h4ndr3x.inkline.ink.CurvePoint
import com.h4ndr3x.inkline.ink.Document
import com.h4ndr3x.inkline.ink.StrokeSmoother
import com.h4ndr3x.inkline.protocol.ActionStates
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.Parameterized

/** The shared scenarios for the drawing, in `fixtures/document/`. */
@RunWith(Parameterized::class)
class GoldenDocumentTest(private val name: String) {
    @Test
    fun scenario() {
        val steps = Golden.load(Golden.file("$name.json")).asList().map { it.asObject() }
        val document = Document(onPc = steps.first()["side"] != "phone")
        val checks = steps.count { step -> "side" !in step && play(document, step) }
        assertTrue(checks > 0)
    }

    /** One step of PROTOCOL.md 8. True if it checked something. */
    private fun play(document: Document, step: JsonObject): Boolean {
        fun wanted(command: String) = if (step[command] == null) null else step.id(command)
        when {
            "visible" in step ->
                assertEquals(step.ids("visible"), document.visible().map { it.begin.strokeId })
            "complete" in step -> {
                val complete = document.visible().filter { it.isComplete }.map { it.begin.strokeId }
                assertEquals(step.ids("complete").toSet(), complete.toSet())
            }
            "states" in step -> {
                val told = document.toldAgain().filterIsInstance<ActionStates>().flatMap { it.states }
                assertEquals(step.states("states").toSet(), told.toSet())
            }
            "undo" in step -> {
                assertEquals(step["undo"] != null, document.canUndo)
                assertEquals(wanted("undo"), document.undo { 1 }?.actionId)
            }
            "redo" in step -> {
                assertEquals(step["redo"] != null, document.canRedo)
                assertEquals(wanted("redo"), document.redo { 1 }?.actionId)
            }
            "clear" in step -> {
                val cleared = document.clear(step.id("action_id")) { 1 }
                assertEquals(step.ids("clear"), cleared.flatMap { it.strokeIds })
            }
            "faded" in step -> {
                step.ids("faded").forEach(document::forget)
                return false
            }
            else -> {
                val message = Golden.message(step)
                val fromPc = step["from"] == "pc"
                document.apply(message, fromPc)
                assertFalse("a repeated message changed something", document.apply(message, fromPc))
                return false
            }
        }
        return true
    }

    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun names() = Golden.names("document")
    }
}

/** The shared samples and the line they must give, in `fixtures/smoothing/`. */
@RunWith(Parameterized::class)
class GoldenSmoothingTest(private val name: String) {
    @Test
    fun line() {
        val note = Golden.load(Golden.file("$name.json")).asObject()
        val begin = Golden.strokeBegin(note.child("begin"))
        val samples = note.rows("samples").map(Golden::sample)
        val expected = note.rows("points").map { (x, y, width) ->
            CurvePoint(x as Double, y as Double, width as Double)
        }

        val smoother = StrokeSmoother(begin, note["aspect"] as Double)
        for (sample in samples) {
            val before = smoother.points.toList()
            smoother.add(sample)
            assertEquals("a final point changed", before, smoother.points.take(before.size))
            assertTrue((smoother.points + smoother.tail()).isNotEmpty())
        }
        smoother.finish()
        smoother.finish()
        assertTrue(smoother.tail().isEmpty())
        assertEquals(expected.size, smoother.points.size)
        expected.zip(smoother.points).forEachIndexed { i, (wanted, point) ->
            assertEquals("x of point $i", wanted.x, point.x, TOLERANCE)
            assertEquals("y of point $i", wanted.y, point.y, TOLERANCE)
            assertEquals("width of point $i", wanted.width, point.width, TOLERANCE)
        }
    }

    companion object {
        const val TOLERANCE = 1e-9

        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun names() = Golden.names("smoothing")
    }
}
