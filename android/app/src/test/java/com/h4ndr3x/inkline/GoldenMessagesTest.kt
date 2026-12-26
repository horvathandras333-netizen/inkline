package com.h4ndr3x.inkline

import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.ProtocolException
import com.h4ndr3x.inkline.protocol.Samples
import com.h4ndr3x.inkline.protocol.Unknown
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.Parameterized

/** Every file in `fixtures/messages/`, read and written. */
@RunWith(Parameterized::class)
class GoldenMessagesTest(private val name: String) {
    @Test
    fun bytes() {
        val note = Golden.load(Golden.file("$name.json")).asObject()
        val data = Golden.file("$name.bin").readBytes()
        when (note["message"]) {
            "MALFORMED" -> assertThrows(ProtocolException::class.java) { Protocol.decode(data) }
            "UNKNOWN" -> {
                val message = Protocol.decode(data) as Unknown
                assertEquals(note.int("type"), message.type)
                assertArrayEquals(data, Protocol.encode(message))
            }
            else -> {
                val expected = Golden.message(note)
                assertArrayEquals(data, Protocol.encode(expected))
                assertEquals(expected, Protocol.decode(data))
                assertEquals(note.int("type"), data[0].toInt() and 0xFF)
            }
        }
    }

    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun names() = Golden.names("messages")
    }
}

class MessageRulesTest {
    private val good =
        Golden.message(Golden.load(Golden.file("messages/samples_one.json")).asObject()) as Samples

    @Test
    fun messagesThatBreakTheRulesAreNotSent() {
        val first = good.samples.first()
        listOf(
            good.copy(samples = listOf(first.copy(x = Float.NaN))),
            good.copy(samples = List(Protocol.MAX_SAMPLES + 1) { first }),
            good.copy(seq = 1L shl 32),
            good.copy(flags = 256),
        ).forEach { assertThrows(ProtocolException::class.java) { Protocol.encode(it) } }
    }

    @Test
    fun aStoredMessageCanBeMarkedAsQueued() {
        val data = Protocol.encode(good)
        data[Protocol.SAMPLES_FLAGS_OFFSET] = Samples.FLAG_QUEUED.toByte()
        assertEquals(good.copy(flags = Samples.FLAG_QUEUED), Protocol.decode(data))
    }
}
