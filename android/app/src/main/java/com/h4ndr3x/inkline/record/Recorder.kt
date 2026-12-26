package com.h4ndr3x.inkline.record

import java.io.Closeable
import java.io.IOException
import java.io.OutputStream
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.concurrent.Executors
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** What the user sees of the recorder. */
sealed interface Recording {
    data object Off : Recording

    /** Not a data class: two recordings of the same second are still two. */
    class On(val name: String) : Recording
    data class Saved(val name: String) : Recording

    /** Whatever was written before it went wrong can still be replayed. */
    data class Failed(val name: String) : Recording
}

/**
 * Writes the messages to a `.ink` file while they are made (PROTOCOL.md 6).
 *
 * Called on the main thread. Writing happens on a thread of its own, because a
 * slow file must not hold up the pen. Every message is handed to Android at once,
 * so a crash loses nothing that was drawn before it.
 *
 * [create] makes the file with that name, and throws [IOException] if it can't.
 */
class Recorder(private val create: (String) -> OutputStream) : Closeable {
    /** One file. Used on the writing thread only, except for [shown]. */
    private class File(val shown: Recording.On) {
        var output: OutputStream? = null
        var writer: InkWriter? = null
    }

    private val writing = Executors.newSingleThreadExecutor()
    private val current = MutableStateFlow<Recording>(Recording.Off)
    private var file: File? = null

    val state: StateFlow<Recording> = current

    /** Begins a new file for a target of that [aspect], and ends the one before. */
    fun start(aspect: Float) {
        stop()
        val shown = Recording.On("inkline-${LocalDateTime.now().format(NAME_TIME)}.ink")
        val header = InkHeader(aspect, startTNs = System.nanoTime(), startUnixMs = System.currentTimeMillis())
        current.value = shown
        file = File(shown).also {
            write(it) {
                output = create(shown.name).buffered()
                writer = InkWriter(output!!, header)
                output?.flush()
            }
        }
    }

    fun record(message: ByteArray) {
        val tNs = System.nanoTime()
        write(file ?: return) {
            writer?.write(tNs, message)
            output?.flush()
        }
    }

    fun stop() {
        write(file ?: return) {
            val open = writer
            writer = null
            open?.close()
            if (open != null) current.compareAndSet(shown, Recording.Saved(shown.name))
        }
        file = null
    }

    override fun close() {
        stop()
        writing.shutdown()
    }

    private fun write(file: File, step: File.() -> Unit) = writing.execute {
        try {
            file.step()
        } catch (_: IOException) {
            // Later messages for this file find no writer and are left out.
            file.writer = null
            try {
                file.output?.close()
            } catch (_: IOException) {
                // The user is told below either way.
            }
            current.compareAndSet(file.shown, Recording.Failed(file.shown.name))
        }
    }

    private companion object {
        val NAME_TIME: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd-HHmmss")
    }
}
