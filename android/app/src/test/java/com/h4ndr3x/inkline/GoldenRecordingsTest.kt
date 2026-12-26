package com.h4ndr3x.inkline

import com.h4ndr3x.inkline.ink.Document
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.record.InkFile
import com.h4ndr3x.inkline.record.InkFileException
import com.h4ndr3x.inkline.record.InkWriter
import java.io.ByteArrayOutputStream
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.Parameterized

/** Every `.ink` file in `fixtures/ink/`, read and written. The PC also draws them. */
@RunWith(Parameterized::class)
class GoldenRecordingsTest(private val name: String) {
    @Test
    fun recording() {
        val note = Golden.load(Golden.file("$name.json")).asObject()
        val data = Golden.file("$name.ink").readBytes()
        val error = note["error"] as String?
        if (error != null) {
            val thrown = assertThrows(InkFileException::class.java) { InkFile.read(data) }
            assertTrue("${thrown.message} should say: $error", error in thrown.message.orEmpty())
            return
        }

        val recording = InkFile.read(data)
        assertEquals(note.int("records"), recording.records.size)
        val problem = note["problem"] as String?
        assertEquals(problem == null, recording.problem == null)
        assertTrue(problem.orEmpty() in recording.problem.orEmpty())

        val written = ByteArrayOutputStream()
        InkWriter(written, recording.header).use { writer ->
            recording.records.forEach { writer.write(it.tNs, Protocol.encode(it.message)) }
        }
        val whole = if (problem == null) data.size else written.size()
        assertArrayEquals(data.copyOf(whole), written.toByteArray())

        val document = Document()
        recording.records.forEach { document.apply(it.message) }
        assertEquals(note.ids("visible"), document.visible().map { it.begin.strokeId })
    }

    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun names() = Golden.names("ink")
    }
}
