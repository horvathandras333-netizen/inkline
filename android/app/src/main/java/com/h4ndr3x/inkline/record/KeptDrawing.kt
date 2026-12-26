package com.h4ndr3x.inkline.record

import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.ink.Document
import com.h4ndr3x.inkline.ink.InkController
import com.h4ndr3x.inkline.ink.InkListener
import com.h4ndr3x.inkline.ink.Stroke
import com.h4ndr3x.inkline.protocol.Hover
import com.h4ndr3x.inkline.protocol.HoverExit
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.Samples
import com.h4ndr3x.inkline.protocol.StrokeEnd
import com.h4ndr3x.inkline.protocol.seq
import java.io.Closeable
import java.io.File
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.channels.FileChannel
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.nio.file.StandardOpenOption
import java.util.concurrent.ScheduledThreadPoolExecutor
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/**
 * Keeps the drawing when the app ends, whatever ended it.
 *
 * It is a `.ink` file in the app's own storage, with the drawing's ID in its name.
 * Actions of the PC are in it with seq 0. Every message is handed to Android at once.
 * What can't be written, for instance because the phone is full, waits and is tried
 * again. [failed] hears of it on the writing thread.
 */
class KeptDrawing(private val folder: File, private val failed: (IOException) -> Unit) : InkListener, Closeable {
    class Contents(val drawingId: Long, val messages: List<Message>)

    private val writing = ScheduledThreadPoolExecutor(1).apply {
        executeExistingDelayedTasksAfterShutdownPolicy = false
        rejectedExecutionHandler = ThreadPoolExecutor.DiscardPolicy()
    }
    private val current = MutableStateFlow(true)

    /** False while something of the drawing waits to be written. */
    val isKept: StateFlow<Boolean> = current

    /** There was a drawing, and [load] couldn't read it. */
    var isLost = false
        private set

    // Only the writing thread uses these.
    private var beginning: (() -> Unit)? = null
    private var newId: Long? = null
    private val waiting = ArrayDeque<ByteArray>()
    private var output: FileChannel? = null

    /** Where the last whole record ends. The next attempt writes over what lies behind it. */
    private var end = 0L

    /**
     * The drawing from last time, or null if there is nothing to see in it: then a new
     * one begins. [isGone] says which strokes have faded meanwhile. A file that has
     * become too long, or is about to run out of numbers for its messages, is reduced to
     * what can be seen, as a new drawing. What was undone or cleared before can't be
     * brought back then.
     */
    fun load(isGone: (Stroke) -> Boolean = { false }): Contents? {
        isLost = false
        val file = files().maxByOrNull(File::lastModified) ?: return null
        val id = file.name.removePrefix(PREFIX).removeSuffix(SUFFIX).toULongOrNull(16)?.toLong() ?: return null
        val messages = try {
            InkFile.read(file.readBytes()).records.map { it.message }
        } catch (_: InkFileException) {
            return null.also { isLost = true }
        } catch (_: IOException) {
            return null.also { isLost = true }
        }
        val drawing = Document()
        messages.forEach { drawing.apply(it, fromPc = it.seq == 0L) }
        val visible = drawing.visible().filterNot(isGone)
        return when {
            visible.isEmpty() -> null
            file.length() > Config.KEPT_DRAWING_BYTES || messages.maxOf { it.seq } > LAST_SEQ -> Contents(InkController.randomId(), onlyWhatIsSeen(visible))
            else -> Contents(id, messages)
        }
    }

    /** Begins a new file with [contents] in place of the old ones. New messages are added to it. */
    fun begin(contents: Contents, aspect: Float) {
        val header = InkHeader(aspect, System.nanoTime(), System.currentTimeMillis())
        writing.execute {
            beginning = { create(contents, header) }
            catchUp()
        }
    }

    /** The same drawing goes on under another ID (PROTOCOL.md 10.3). */
    fun rename(drawingId: Long) = writing.execute {
        newId = drawingId
        if (current.value) catchUp()
    }

    private fun fileOf(drawingId: Long) = File(folder, PREFIX + drawingId.toULong().toString(16) + SUFFIX)

    private fun create(contents: Contents, header: InkHeader) {
        folder.mkdirs()
        val file = fileOf(contents.drawingId)
        val draft = File(folder, DRAFT)
        draft.outputStream().buffered().use { stream ->
            val written = InkWriter(stream, header)
            contents.messages.forEach { written.write(0, Protocol.encode(it)) }
        }
        Files.move(draft.toPath(), file.toPath(), StandardCopyOption.REPLACE_EXISTING)
        files().filter { it != file }.forEach(File::delete)
        output = FileChannel.open(file.toPath(), StandardOpenOption.WRITE).also { end = it.size() }
    }

    override fun onMessage(message: Message, bytes: ByteArray) {
        if (message is Hover || message is HoverExit) return
        val record = InkFile.record(System.nanoTime(), bytes)
        writing.execute {
            waiting += record
            if (current.value) catchUp()
        }
    }

    /** With a last attempt to write what still waits. */
    override fun close() {
        writing.execute {
            catchUp()
            output?.close()
        }
        writing.shutdown()
    }

    /** Everything has been written, after [close]. */
    val isDone get() = writing.isTerminated

    private fun files() = folder.listFiles { file -> file.name.startsWith(PREFIX) && file.name.endsWith(SUFFIX) }.orEmpty()

    private fun catchUp() {
        try {
            beginning?.invoke()
            beginning = null
            newId?.let { Files.move(files().single().toPath(), fileOf(it).toPath()) }
            newId = null
            while (waiting.isNotEmpty()) {
                append(waiting.first())
                waiting.removeFirst()
            }
            current.value = true
        } catch (error: IOException) {
            current.value = false
            failed(error)
            writing.schedule(::catchUp, Config.KEEP_AGAIN_MS, TimeUnit.MILLISECONDS)
        }
    }

    private fun append(record: ByteArray) {
        val output = output!!
        val rest = ByteBuffer.wrap(record)
        while (rest.hasRemaining()) output.write(rest, end + rest.position())
        end += record.size
    }

    private fun onlyWhatIsSeen(strokes: List<Stroke>): List<Message> {
        var seq = 0L
        return strokes.flatMap { stroke ->
            val begin = stroke.begin.copy(seq = ++seq)
            val samples = stroke.samples.chunked(Protocol.MAX_SAMPLES).map {
                Samples(++seq, begin.strokeId, flags = 0, it)
            }
            val end = StrokeEnd(++seq, begin.strokeId, stroke.samples.size.toLong(), stroke.end?.tNs ?: 0)
            listOf(begin) + samples + end
        }
    }

    private companion object {
        const val PREFIX = "drawing-"
        const val SUFFIX = ".ink"
        const val DRAFT = "draft"

        /** Beyond it there might not be enough numbers for the next jump and what is drawn after it. */
        const val LAST_SEQ = Protocol.MAX_SEQ - 2 * Config.SEQ_JUMP
    }
}
