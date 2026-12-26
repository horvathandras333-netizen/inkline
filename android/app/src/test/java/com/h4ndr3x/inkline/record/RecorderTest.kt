package com.h4ndr3x.inkline.record

import com.h4ndr3x.inkline.protocol.HoverExit
import com.h4ndr3x.inkline.protocol.Protocol
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.OutputStream
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecorderTest {
    private val files = mutableMapOf<String, ByteArrayOutputStream>()
    private var broken = false
    private val recorder = Recorder { name ->
        val file = ByteArrayOutputStream()
        files["$name ${files.size}"] = file
        object : OutputStream() {
            override fun write(byte: Int) = write(byteArrayOf(byte.toByte()), 0, 1)
            override fun write(bytes: ByteArray, offset: Int, length: Int) {
                if (broken) throw IOException("no space left")
                file.write(bytes, offset, length)
            }
        }
    }

    private fun message(number: Long) = Protocol.encode(HoverExit(number))
    private fun messagesIn(file: Int) = InkFile.read(files.values.elementAt(file).toByteArray())
        .also { assertNull(it.problem) }
        .records.map { (it.message as HoverExit).tNs }

    private inline fun <reified T : Recording> waitFor(): T {
        val until = System.nanoTime() + 5_000_000_000L
        while (recorder.state.value !is T) {
            check(System.nanoTime() < until) { "still ${recorder.state.value}" }
            Thread.sleep(1)
        }
        return recorder.state.value as T
    }

    @After
    fun close() = recorder.close()

    @Test
    fun onlyWhatHappensInBetweenIsRecorded() {
        recorder.record(message(1))
        recorder.start(aspect = 1.5f)
        val name = (recorder.state.value as Recording.On).name
        assertTrue(name, Regex("""inkline-\d{4}-\d\d-\d\d-\d{6}\.ink""").matches(name))
        recorder.record(message(2))
        recorder.record(message(3))
        recorder.stop()
        recorder.record(message(4))
        assertEquals(name, waitFor<Recording.Saved>().name)

        assertEquals(listOf(2L, 3L), messagesIn(0))
        val recording = InkFile.read(files.values.first().toByteArray())
        assertEquals(1.5f, recording.header.aspect)
        val times = listOf(recording.header.startTNs) + recording.records.map { it.tNs }
        assertEquals(times.sorted(), times)
    }

    @Test
    fun twoRecordingsAtOnceDoNotMix() {
        recorder.start(1f)
        recorder.record(message(1))
        recorder.stop()
        recorder.start(1f)
        recorder.record(message(2))
        // The first one is done in the meantime, and must not look like the end of the second.
        Thread.sleep(50)
        assertTrue(recorder.state.value is Recording.On)
        recorder.stop()
        waitFor<Recording.Saved>()
        assertEquals(listOf(listOf(1L), listOf(2L)), listOf(messagesIn(0), messagesIn(1)))
    }

    @Test
    fun aFullPhoneIsReportedAndKeepsWhatWasWritten() {
        recorder.start(1f)
        recorder.record(message(1))
        while (files.isEmpty() || files.values.first().size() < 49) Thread.sleep(1)
        broken = true
        recorder.record(message(2))
        waitFor<Recording.Failed>()
        recorder.record(message(3))
        recorder.stop()
        Thread.sleep(50)
        assertTrue(recorder.state.value is Recording.Failed)
        assertEquals(listOf(1L), messagesIn(0))

        broken = false
        recorder.start(1f)
        recorder.record(message(4))
        recorder.stop()
        waitFor<Recording.Saved>()
        assertEquals(listOf(4L), messagesIn(1))
    }

    @Test
    fun aFileThatCannotBeMadeIsReported() {
        val hopeless = Recorder { throw IOException("no storage") }
        hopeless.start(1f)
        hopeless.record(message(1))
        val until = System.nanoTime() + 5_000_000_000L
        while (hopeless.state.value !is Recording.Failed && System.nanoTime() < until) Thread.sleep(1)
        assertTrue(hopeless.state.value is Recording.Failed)
        hopeless.close()
    }
}
