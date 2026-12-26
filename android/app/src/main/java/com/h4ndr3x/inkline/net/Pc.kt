package com.h4ndr3x.inkline.net

import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.State

/** Where a PC listens. */
data class PcAddress(val host: String, val port: Int = Config.PC_PORT) {
    /** Through `adb reverse`, which the PC sets up when a cable is plugged in. */
    val isCable get() = this == CABLE

    override fun toString() = if (port == Config.PC_PORT) host else "$host:$port"

    companion object {
        val CABLE = PcAddress(Config.CABLE_HOST)

        /** "192.168.1.10" or "192.168.1.10:47800", or null if it isn't one of a network at home. */
        fun parse(text: String): PcAddress? {
            val (host, port) = (text.trim().split(':', limit = 2) + Config.PC_PORT.toString())
            val parts = host.split('.')
            val isHost = parts.size == 4 && parts.all { part ->
                part.length in 1..3 && part.all(Char::isAsciiDigit) && part.toInt() <= 255
            } && isPrivate(parts[0].toInt(), parts[1].toInt())
            val number = port.takeIf { it.length in 1..5 && it.all(Char::isAsciiDigit) }?.toInt()
            return if (isHost && number in 1..65535) PcAddress(host, number!!) else null
        }

        /** Nothing may leave the network, also not by a slip of the finger. Ranges of RFC 1918, 3927 and 1122. */
        private fun isPrivate(first: Int, second: Int) = when (first) {
            10, 127 -> true
            172 -> second in 16..31
            192 -> second == 168
            169 -> second == 254
            else -> false
        }
    }
}

private fun Char.isAsciiDigit() = this in '0'..'9'

/** The PC this phone is paired with. Only a PC with this certificate is accepted. */
data class PairedPc(val name: String, val fingerprint: String, val token: String) {
    /** Without the token, so that it can't get into a log. */
    override fun toString() = "PairedPc($name)"
}

/** A PC that announces itself on the network. [id] is the beginning of its fingerprint. */
data class FoundPc(val name: String, val address: PcAddress, val id: String)

/** What the phone remembers. */
interface Memory {
    val phoneId: String
    var pc: PairedPc?

    /** The last address on the network that worked, or that was typed in. */
    var lanAddress: PcAddress?

    /** The shape of what the PC showed last. */
    var aspect: Float?

    /** How the PC wanted lines to look. */
    var state: State?
}

/** For tests: forgotten when the app ends. */
class ShortMemory(override val phoneId: String = randomHex(PHONE_ID_BYTES)) : Memory {
    override var pc: PairedPc? = null
    override var lanAddress: PcAddress? = null
    override var aspect: Float? = null
    override var state: State? = null
}

/** One connection. */
interface Wire {
    /** Bytes that were handed over and haven't left the phone yet. */
    val waiting: Long

    /** When the PC was last heard, on the clock of [System.nanoTime]. */
    val heardNs: Long

    fun send(bytes: ByteArray)

    /** Says goodbye. */
    fun close()

    /** Ends it at once, because the PC doesn't answer any more. */
    fun drop()
}

/** What happens on a [Wire], told on the main thread. PING has been answered already. */
interface WireEvents {
    /** [fingerprint] is that of the PC's certificate. */
    fun onOpen(fingerprint: String)
    fun onMessage(message: Message)

    /** Comes once, however it ended. [otherPc]: the certificate was not the expected one. */
    fun onClosed(otherPc: Boolean)
}

/** Opens connections. Without a [fingerprint] any certificate is taken, which is for pairing only. */
fun interface Dialler {
    fun dial(address: PcAddress, fingerprint: String?, events: WireEvents): Wire
}

/** Looks for PCs on the network. */
interface PcFinder {
    fun start()
    fun stop()
}

/** Does something on the main thread, after a while. */
fun interface Later {
    fun run(delayMs: Long, work: () -> Unit)
}

internal const val PHONE_ID_BYTES = 16

/** [name] as it fits into a message: on one line, and not too long. */
fun shortName(name: String): String {
    val line = name.map { if (it.isISOControl()) ' ' else it }.joinToString("").trim().replace(Regex(" +"), " ")
    var length = line.length
    while (line.take(length).toByteArray().size > Protocol.MAX_TEXT_BYTES) length--
    // Not in the middle of a character that takes two places.
    if (length in 1..<line.length && line[length - 1].isHighSurrogate()) length--
    return line.take(length)
}
