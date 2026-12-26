package com.h4ndr3x.inkline.protocol

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.charset.CharacterCodingException

/**
 * Inkline's wire format, as PROTOCOL.md defines it.
 *
 * [encode] turns a message into the bytes of one WebSocket frame, [decode] turns
 * them back. The PC's twin is `pc/inkline/protocol.py`; both are tested against
 * `fixtures/messages/`.
 *
 * IDs are unsigned 64-bit numbers on the wire and the same 64 bits in a [Long]
 * here. Sequence numbers and counts are unsigned 32-bit, held in a [Long].
 */
object Protocol {
    const val VERSION = 1
    const val MAX_SAMPLES = 256
    const val MAX_ERASED = 256
    const val MAX_STATES = 1024
    const val MAX_TEXT_BYTES = 64
    const val MAX_MESSAGE_BYTES = 65536
    const val MAX_SEQ = 0xFFFF_FFFFL

    /** Where the flags of an encoded SAMPLES message are, to mark a stored one as queued. */
    const val SAMPLES_FLAGS_OFFSET = 5

    /** The bytes of one frame. Throws [ProtocolException] if a value can't be sent. */
    fun encode(message: Message): ByteArray {
        validate(message)
        return when (message) {
            is StrokeBegin -> frame(StrokeBegin.TYPE, STROKE_BEGIN_BYTES) {
                putU32(message.seq)
                putLong(message.strokeId)
                putU8(message.flags)
                putColour(message.colour)
                putFloat(message.minWidth)
                putFloat(message.maxWidth)
                putFloat(message.pressureCurve)
                putFloat(message.minCutoffHz)
                putFloat(message.beta)
                putFloat(message.dCutoffHz)
            }
            is Samples -> frame(Samples.TYPE, SAMPLES_HEAD_BYTES + message.samples.size * SAMPLE_BYTES) {
                putU32(message.seq)
                putU8(message.flags)
                putLong(message.strokeId)
                putShort(message.samples.size.toShort())
                for (sample in message.samples) {
                    putLong(sample.tNs)
                    putFloat(sample.x)
                    putFloat(sample.y)
                    putFloat(sample.pressure)
                    putFloat(sample.tilt)
                    putFloat(sample.orientation)
                    putU8(sample.flags)
                }
            }
            is StrokeEnd -> frame(StrokeEnd.TYPE, STROKE_END_BYTES) {
                putU32(message.seq)
                putLong(message.strokeId)
                putU32(message.sampleCount)
                putLong(message.tNs)
            }
            is Hover -> frame(Hover.TYPE, HOVER_BYTES) {
                putLong(message.tNs)
                putFloat(message.x)
                putFloat(message.y)
                putU8(message.flags)
            }
            is HoverExit -> frame(HoverExit.TYPE, HOVER_EXIT_BYTES) { putLong(message.tNs) }
            is Erase -> ids(Erase.TYPE, message.seq, message.actionId, message.strokeIds)
            is Clear -> ids(Clear.TYPE, message.seq, message.actionId, message.strokeIds)
            is Undo -> state(Undo.TYPE, message.seq, message.actionId, message.revision)
            is Redo -> state(Redo.TYPE, message.seq, message.actionId, message.revision)
            is ActionStates -> frame(ActionStates.TYPE, STATES_HEAD_BYTES + message.states.size * STATE_BYTES) {
                putShort(message.states.size.toShort())
                for (state in message.states) {
                    putLong(state.actionId)
                    putU32(state.revision)
                    putFlag(state.undone)
                }
            }
            is ToolState -> frame(ToolState.TYPE, 6) {
                putU8(message.size)
                putColour(message.colour)
            }
            is Ghost -> frame(Ghost.TYPE, 2) { putFlag(message.on) }
            is SetMode -> frame(SetMode.TYPE, 2) { putU8(message.mode.ordinal) }
            is ShowOverlay -> frame(ShowOverlay.TYPE, 2) { putFlag(message.shown) }
            is SavePng -> frame(SavePng.TYPE, 2) { putU8(message.step.ordinal) }
            is Hud -> frame(Hud.TYPE, 2) { putFlag(message.on) }
            is Target -> frame(Target.TYPE, 5) { putFloat(message.aspect) }
            is State -> frame(State.TYPE, 41) {
                putU8(message.mode.ordinal)
                putFlag(message.overlayShown)
                putFlag(message.ghost)
                putFlag(message.hud)
                putFloat(message.ghostSeconds)
                message.maxWidths.forEach(::putFloat)
                putFloat(message.minWidthRatio)
                putFloat(message.pressureCurve)
                putFloat(message.minCutoffHz)
                putFloat(message.beta)
                putFloat(message.dCutoffHz)
            }
            is Hello -> withText(Hello.TYPE, 59, message.name) {
                putU16(message.version)
                putHex(message.phoneId, ID_BYTES)
                putHex(message.token, HASH_BYTES)
                putLong(message.drawingId)
            }
            is Welcome -> withText(Welcome.TYPE, 8, message.name) {
                putU16(message.version)
                putFlag(message.known)
                putU32(message.lastSeq)
            }
            is Refused -> frame(Refused.TYPE, 4) {
                putU8(message.reason)
                putU16(message.version)
            }
            is Ack -> frame(Ack.TYPE, 5) { putU32(message.seq) }
            is Ping -> frame(Ping.TYPE, 13) {
                putU32(message.pingId)
                putLong(message.sentNs)
            }
            is Pong -> frame(Pong.TYPE, 29) {
                putU32(message.pingId)
                putLong(message.sentNs)
                putLong(message.receivedNs)
                putLong(message.answeredNs)
            }
            is Stats -> frame(Stats.TYPE, 25) {
                putU32(message.count)
                putFloat(message.requestP50)
                putFloat(message.requestP95)
                putFloat(message.paintP50)
                putFloat(message.paintP95)
                putFloat(message.clockError)
            }
            is PairStart -> withText(PairStart.TYPE, 51, message.name) {
                putU16(message.version)
                putHex(message.phoneId, ID_BYTES)
                putHex(message.commit, HASH_BYTES)
            }
            is PairNonce -> frame(PairNonce.TYPE, 17) { putHex(message.nonce, ID_BYTES) }
            is PairReveal -> frame(PairReveal.TYPE, 17) { putHex(message.nonce, ID_BYTES) }
            PairConfirm -> frame(PairConfirm.TYPE, 1) {}
            is PairResult -> withText(PairResult.TYPE, 33, message.name) { putHex(message.token, HASH_BYTES) }
            is Unknown -> message.data.copyOf()
        }
    }

    /** One frame. Throws [ProtocolException] if it is malformed. */
    fun decode(data: ByteArray): Message {
        if (data.isEmpty()) throw ProtocolException("empty frame")
        val type = data[0].toInt() and 0xFF
        val body = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN).position(1) as ByteBuffer
        val message = when (type) {
            StrokeBegin.TYPE -> {
                requireSize(data, STROKE_BEGIN_BYTES)
                StrokeBegin(
                    seq = body.u32(),
                    strokeId = body.getLong(),
                    flags = body.u8(),
                    colour = body.colour(),
                    minWidth = body.getFloat(),
                    maxWidth = body.getFloat(),
                    pressureCurve = body.getFloat(),
                    minCutoffHz = body.getFloat(),
                    beta = body.getFloat(),
                    dCutoffHz = body.getFloat(),
                )
            }
            Samples.TYPE -> {
                requireHead(data, SAMPLES_HEAD_BYTES)
                val seq = body.u32()
                val flags = body.u8()
                val strokeId = body.getLong()
                val count = body.count(MAX_SAMPLES)
                requireSize(data, SAMPLES_HEAD_BYTES + count * SAMPLE_BYTES)
                Samples(
                    seq,
                    strokeId,
                    flags,
                    List(count) {
                        Sample(
                            tNs = body.getLong(),
                            x = body.getFloat(),
                            y = body.getFloat(),
                            pressure = body.getFloat(),
                            tilt = body.getFloat(),
                            orientation = body.getFloat(),
                            flags = body.u8(),
                        )
                    },
                )
            }
            StrokeEnd.TYPE -> {
                requireSize(data, STROKE_END_BYTES)
                StrokeEnd(body.u32(), body.getLong(), body.u32(), body.getLong())
            }
            Hover.TYPE -> {
                requireSize(data, HOVER_BYTES)
                Hover(body.getLong(), body.getFloat(), body.getFloat(), body.u8())
            }
            HoverExit.TYPE -> {
                requireSize(data, HOVER_EXIT_BYTES)
                HoverExit(body.getLong())
            }
            Erase.TYPE, Clear.TYPE -> {
                requireHead(data, ERASE_HEAD_BYTES)
                val seq = body.u32()
                val actionId = body.getLong()
                val count = body.count(MAX_ERASED)
                requireSize(data, ERASE_HEAD_BYTES + count * Long.SIZE_BYTES)
                val ids = List(count) { body.getLong() }
                if (type == Erase.TYPE) Erase(seq, actionId, ids) else Clear(seq, actionId, ids)
            }
            ActionStates.TYPE -> {
                requireHead(data, STATES_HEAD_BYTES)
                val count = body.count(MAX_STATES)
                requireSize(data, STATES_HEAD_BYTES + count * STATE_BYTES)
                ActionStates(List(count) { ActionState(body.getLong(), body.u32(), body.flag()) })
            }
            else -> SIZES[type]?.let { size ->
                requireSize(data, size)
                plain(type, body)
            } ?: TEXT_HEADS[type]?.let { size ->
                requireHead(data, size + 1)
                val length = data[size].toInt() and 0xFF
                if (length > MAX_TEXT_BYTES) throw ProtocolException("a text of $length bytes")
                requireSize(data, size + 1 + length)
                withText(type, body, text(data, size + 1))
            } ?: Unknown(type, data.copyOf())
        }
        validate(message)
        return message
    }

    /** The messages that always have the same size. */
    private fun plain(type: Int, body: ByteBuffer): Message = when (type) {
        Undo.TYPE -> Undo(body.u32(), body.getLong(), body.u32())
        Redo.TYPE -> Redo(body.u32(), body.getLong(), body.u32())
        ToolState.TYPE -> ToolState(body.u8(), body.colour())
        Ghost.TYPE -> Ghost(body.flag())
        SetMode.TYPE -> SetMode(body.oneOf(Mode.entries))
        ShowOverlay.TYPE -> ShowOverlay(body.flag())
        SavePng.TYPE -> SavePng(body.oneOf(SaveStep.entries))
        Hud.TYPE -> Hud(body.flag())
        Target.TYPE -> Target(body.getFloat())
        State.TYPE -> State(
            mode = body.oneOf(Mode.entries),
            overlayShown = body.flag(),
            ghost = body.flag(),
            hud = body.flag(),
            ghostSeconds = body.getFloat(),
            maxWidths = List(State.SIZES) { body.getFloat() },
            minWidthRatio = body.getFloat(),
            pressureCurve = body.getFloat(),
            minCutoffHz = body.getFloat(),
            beta = body.getFloat(),
            dCutoffHz = body.getFloat(),
        )
        Refused.TYPE -> Refused(body.u8(), body.u16())
        Ack.TYPE -> Ack(body.u32())
        Ping.TYPE -> Ping(body.u32(), body.getLong())
        Pong.TYPE -> Pong(body.u32(), body.getLong(), body.getLong(), body.getLong())
        Stats.TYPE ->
            Stats(body.u32(), body.getFloat(), body.getFloat(), body.getFloat(), body.getFloat(), body.getFloat())
        PairNonce.TYPE -> PairNonce(body.hex(ID_BYTES))
        PairReveal.TYPE -> PairReveal(body.hex(ID_BYTES))
        PairConfirm.TYPE -> PairConfirm
        else -> error("no decoder for type $type")
    }

    /** The messages that end in a text. */
    private fun withText(type: Int, body: ByteBuffer, text: String): Message = when (type) {
        Hello.TYPE -> Hello(body.u16(), body.hex(ID_BYTES), body.hex(HASH_BYTES), body.getLong(), text)
        Welcome.TYPE -> Welcome(body.u16(), body.flag(), body.u32(), text)
        PairStart.TYPE -> PairStart(body.u16(), body.hex(ID_BYTES), body.hex(HASH_BYTES), text)
        PairResult.TYPE -> PairResult(body.hex(HASH_BYTES), text)
        else -> error("no decoder for type $type")
    }

    /** The value rules of PROTOCOL.md, the same for sending and receiving. */
    private fun validate(message: Message) {
        when (message) {
            is StrokeBegin -> with(message) {
                requireFinite(minWidth, maxWidth, pressureCurve, minCutoffHz, beta, dCutoffHz)
                if (minWidth < 0f || maxWidth < minWidth || maxWidth <= 0f) {
                    throw ProtocolException("bad widths: minimum $minWidth, maximum $maxWidth")
                }
                if (minOf(pressureCurve, minCutoffHz, dCutoffHz) <= 0f || beta < 0f) {
                    throw ProtocolException("pressure curve and smoothing numbers must be above 0")
                }
            }
            is Samples -> {
                if (message.samples.size > MAX_SAMPLES) {
                    throw ProtocolException("${message.samples.size} samples, the limit is $MAX_SAMPLES")
                }
                for (s in message.samples) requireFinite(s.x, s.y, s.pressure, s.tilt, s.orientation)
            }
            is Hover -> requireFinite(message.x, message.y)
            is Erase -> require(message.strokeIds.size <= MAX_ERASED, "more than $MAX_ERASED strokes")
            is Clear -> require(message.strokeIds.size <= MAX_ERASED, "more than $MAX_ERASED strokes")
            is Undo -> require(message.revision > 0, "a revision starts at 1")
            is Redo -> require(message.revision > 0, "a revision starts at 1")
            is ActionStates -> require(message.states.size <= MAX_STATES, "more than $MAX_STATES states")
            is ToolState -> require(message.size in 0..<State.SIZES, "size ${message.size}")
            is Target -> {
                requireFinite(message.aspect)
                require(message.aspect > 0f, "the aspect must be above 0")
            }
            is State -> with(message) {
                val above = maxWidths + listOf(pressureCurve, minCutoffHz, dCutoffHz)
                requireFinite(ghostSeconds, minWidthRatio, beta, *above.toFloatArray())
                require(maxWidths.size == State.SIZES, "${maxWidths.size} widths")
                require(above.min() > 0f, "widths, curve and cutoffs must be above 0")
                require(ghostSeconds >= 0f && beta >= 0f, "a number is below 0")
                require(minWidthRatio in 0f..1f, "the minimum width is a share, 0 to 1")
            }
            is Stats -> with(message) { requireFinite(requestP50, requestP95, paintP50, paintP95, clockError) }
            is StrokeEnd, is HoverExit, is Ghost, is SetMode, is ShowOverlay, is SavePng, is Hud, is Hello,
            is Welcome, is Refused, is Ack, is Ping, is Pong, is PairStart, is PairNonce, is PairReveal,
            PairConfirm, is PairResult, is Unknown -> Unit
        }
    }

    private fun require(good: Boolean, problem: String) {
        if (!good) throw ProtocolException(problem)
    }

    private fun requireFinite(vararg values: Float) {
        if (!values.all(Float::isFinite)) throw ProtocolException("a number is not finite")
    }

    private fun requireHead(data: ByteArray, size: Int) {
        if (data.size < size) throw ProtocolException("cut off after ${data.size} bytes")
    }

    private fun requireSize(data: ByteArray, size: Int) {
        if (data.size != size) throw ProtocolException("needs $size bytes, got ${data.size}")
    }

    private fun ids(type: Int, seq: Long, actionId: Long, strokeIds: List<Long>) =
        frame(type, ERASE_HEAD_BYTES + strokeIds.size * Long.SIZE_BYTES) {
            putU32(seq)
            putLong(actionId)
            putShort(strokeIds.size.toShort())
            strokeIds.forEach(::putLong)
        }

    private fun state(type: Int, seq: Long, actionId: Long, revision: Long) = frame(type, 17) {
        putU32(seq)
        putLong(actionId)
        putU32(revision)
    }

    /** [head] bytes with the type, then the length of [text] and the text itself. */
    private inline fun withText(type: Int, head: Int, text: String, fill: ByteBuffer.() -> Unit): ByteArray {
        val bytes = text.toByteArray()
        require(bytes.size <= MAX_TEXT_BYTES, "a text of ${bytes.size} bytes, the limit is $MAX_TEXT_BYTES")
        return frame(type, head + 1 + bytes.size) {
            fill()
            putU8(bytes.size)
            put(bytes)
        }
    }

    private fun text(data: ByteArray, from: Int): String = try {
        // Unlike String(), this refuses what isn't UTF-8.
        Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(data, from, data.size - from)).toString()
    } catch (_: CharacterCodingException) {
        throw ProtocolException("a text is not UTF-8")
    }

    private inline fun frame(type: Int, size: Int, fill: ByteBuffer.() -> Unit): ByteArray {
        val buffer = ByteBuffer.allocate(size).order(ByteOrder.LITTLE_ENDIAN)
        buffer.putU8(type)
        buffer.fill()
        check(!buffer.hasRemaining()) { "message type $type is shorter than its $size bytes" }
        return buffer.array()
    }

    private fun ByteBuffer.putU8(value: Int) {
        if (value !in 0..0xFF) throw ProtocolException("$value does not fit in a byte")
        put(value.toByte())
    }

    private fun ByteBuffer.putU16(value: Int) {
        if (value !in 0..0xFFFF) throw ProtocolException("$value does not fit in 16 bits")
        putShort(value.toShort())
    }

    private fun ByteBuffer.putFlag(value: Boolean) = putU8(if (value) 1 else 0)

    private fun ByteBuffer.putColour(colour: Colour) {
        putU8(colour.red)
        putU8(colour.green)
        putU8(colour.blue)
        putU8(colour.alpha)
    }

    private fun ByteBuffer.putHex(value: String, size: Int) {
        require(value.length == 2 * size && value.all { it in HEX_DIGITS }, "not $size bytes in hexadecimal")
        put(value.hexToByteArray())
    }

    private fun ByteBuffer.putU32(value: Long) {
        if (value !in 0..0xFFFFFFFFL) throw ProtocolException("$value does not fit in 32 bits")
        putInt(value.toInt())
    }

    private fun ByteBuffer.u8(): Int = get().toInt() and 0xFF

    private fun ByteBuffer.u16(): Int = getShort().toInt() and 0xFFFF

    private fun ByteBuffer.flag(): Boolean = when (val value = u8()) {
        0 -> false
        1 -> true
        else -> throw ProtocolException("a flag is $value, not 0 or 1")
    }

    private fun <T> ByteBuffer.oneOf(entries: List<T>): T {
        val value = u8()
        return entries.getOrNull(value) ?: throw ProtocolException("$value is not one of $entries")
    }

    private fun ByteBuffer.colour() = Colour(u8(), u8(), u8(), u8())

    private fun ByteBuffer.hex(size: Int) = ByteArray(size).also(::get).toHexString()

    private fun ByteBuffer.u32(): Long = getInt().toLong() and 0xFFFFFFFFL

    private fun ByteBuffer.count(limit: Int): Int {
        val count = getShort().toInt() and 0xFFFF
        if (count > limit) throw ProtocolException("$count items, the limit is $limit")
        return count
    }

    private const val STROKE_BEGIN_BYTES = 42
    private const val SAMPLES_HEAD_BYTES = 16
    private const val SAMPLE_BYTES = 29
    private const val STROKE_END_BYTES = 25
    private const val HOVER_BYTES = 18
    private const val HOVER_EXIT_BYTES = 9
    private const val ERASE_HEAD_BYTES = 15
    private const val STATES_HEAD_BYTES = 3
    private const val STATE_BYTES = 13
    private const val ID_BYTES = 16
    private const val HASH_BYTES = 32
    private const val HEX_DIGITS = "0123456789abcdef"

    private val SIZES = mapOf(
        Undo.TYPE to 17, Redo.TYPE to 17, ToolState.TYPE to 6, Ghost.TYPE to 2, SetMode.TYPE to 2,
        ShowOverlay.TYPE to 2, SavePng.TYPE to 2, Hud.TYPE to 2, Target.TYPE to 5, State.TYPE to 41,
        Refused.TYPE to 4, Ack.TYPE to 5, Ping.TYPE to 13, Pong.TYPE to 29, Stats.TYPE to 25,
        PairNonce.TYPE to 17, PairReveal.TYPE to 17, PairConfirm.TYPE to 1,
    )

    /** Where the length of the text is. */
    private val TEXT_HEADS = mapOf(Hello.TYPE to 59, Welcome.TYPE to 8, PairStart.TYPE to 51, PairResult.TYPE to 33)
}

/** A frame that breaks PROTOCOL.md. The message says how. */
class ProtocolException(message: String) : Exception(message)
