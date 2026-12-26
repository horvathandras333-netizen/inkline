package com.h4ndr3x.inkline.net

import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.Samples
import com.h4ndr3x.inkline.protocol.seq
import kotlin.experimental.or

/**
 * Every message of the drawing that has a seq, and how far they were sent.
 *
 * They all stay, because a PC that was started again needs the whole drawing.
 */
class Outbox {
    private class Entry(val seq: Long, val bytes: ByteArray)

    private val entries = ArrayList<Entry>()
    private var next = 0

    /** Those before it were made while there was no connection. */
    private var firstLive = 0

    /** Everything was handed to the connection. */
    val isSent get() = next == entries.size

    fun add(message: Message, bytes: ByteArray = Protocol.encode(message)) {
        entries += Entry(message.seq, bytes)
    }

    /**
     * A new connection: [lastSeq] is the last the PC has, if it has this drawing. False
     * if that message isn't here, because the phone has lost the end of its drawing.
     */
    fun resume(known: Boolean, lastSeq: Long): Boolean {
        val hasNothing = !known || lastSeq == 0L
        val last = if (hasNothing) -1 else entries.binarySearchBy(lastSeq) { it.seq }
        if (last < 0 && !hasNothing) return false
        next = last + 1
        firstLive = entries.size
        return true
    }

    /** Hands over what fits. A slow connection must not fill the phone's memory. */
    fun sendTo(wire: Wire) {
        while (!isSent && wire.waiting < Config.SEND_AHEAD_BYTES) {
            val bytes = entries[next].bytes
            wire.send(if (next < firstLive) asQueued(bytes) else bytes)
            next++
        }
    }

    /** Samples that waited would spoil the latency figures, so they are marked. */
    private fun asQueued(bytes: ByteArray): ByteArray {
        if (bytes[0].toInt() != Samples.TYPE) return bytes
        return bytes.copyOf().also {
            val at = Protocol.SAMPLES_FLAGS_OFFSET
            it[at] = it[at] or Samples.FLAG_QUEUED.toByte()
        }
    }
}
