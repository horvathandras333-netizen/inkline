package com.h4ndr3x.inkline.record

import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.ProtocolException
import java.io.Closeable
import java.io.OutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** The head of a `.ink` recording, PROTOCOL.md section 6. */
data class InkHeader(
    val aspect: Float,
    val startTNs: Long,
    val startUnixMs: Long,
    val version: Int = Protocol.VERSION,
)

/** One recorded message and the time the phone made it. */
class InkRecord(val tNs: Long, val message: Message)

/** [problem] says why reading stopped before the end of the file, or is null if it didn't. */
class InkRecording(val header: InkHeader, val records: List<InkRecord>, val problem: String?)

class InkFileException(message: String) : Exception(message)

/** Writes a `.ink` recording as it happens. A file that is cut off can still be replayed. */
class InkWriter(private val output: OutputStream, header: InkHeader) : Closeable {
    init {
        val head = ByteBuffer.allocate(InkFile.HEADER_BYTES).order(ByteOrder.LITTLE_ENDIAN)
        head.put(InkFile.MAGIC)
        head.putShort(header.version.toShort()).putShort(0)
        head.putFloat(header.aspect).putLong(header.startTNs).putLong(header.startUnixMs)
        output.write(head.array())
    }

    /** Adds one message, as the bytes [Protocol.encode] gave for it. */
    fun write(tNs: Long, message: ByteArray) = output.write(InkFile.record(tNs, message))

    override fun close() = output.close()
}

object InkFile {
    internal val MAGIC = "INKL".toByteArray(Charsets.US_ASCII)
    internal const val HEADER_BYTES = 28
    internal const val RECORD_HEAD_BYTES = 12

    /** One message as it stands in the file. */
    fun record(tNs: Long, message: ByteArray): ByteArray =
        ByteBuffer.allocate(RECORD_HEAD_BYTES + message.size).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(message.size).putLong(tNs).put(message).array()

    /** Everything up to the first damaged or cut-off record. */
    fun read(data: ByteArray): InkRecording {
        if (data.size < MAGIC.size || !data.copyOf(MAGIC.size).contentEquals(MAGIC)) {
            throw InkFileException("not an Inkline recording")
        }
        if (data.size < HEADER_BYTES) throw InkFileException("cut off before its first stroke")
        val buffer = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN)
        buffer.position(MAGIC.size)
        val version = buffer.getShort().toInt() and 0xFFFF
        buffer.getShort()
        val header = InkHeader(buffer.getFloat(), buffer.getLong(), buffer.getLong(), version)
        if (version > Protocol.VERSION) {
            throw InkFileException("made by a newer version of Inkline (format $version)")
        }
        if (!(header.aspect.isFinite() && header.aspect > 0f)) {
            throw InkFileException("no valid screen shape")
        }

        val records = ArrayList<InkRecord>()
        var problem: String? = null
        while (buffer.hasRemaining()) {
            val at = buffer.position()
            if (buffer.remaining() < RECORD_HEAD_BYTES) {
                problem = "cut off at byte $at"
                break
            }
            val length = buffer.getInt()
            val tNs = buffer.getLong()
            if (length !in 1..Protocol.MAX_MESSAGE_BYTES) {
                problem = "damaged at byte $at: a message of $length bytes"
                break
            }
            if (buffer.remaining() < length) {
                problem = "cut off at byte $at"
                break
            }
            val message = ByteArray(length).also(buffer::get)
            try {
                records += InkRecord(tNs, Protocol.decode(message))
            } catch (error: ProtocolException) {
                problem = "damaged at byte $at: ${error.message}"
                break
            }
        }
        return InkRecording(header, records, problem)
    }
}
