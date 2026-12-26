package com.h4ndr3x.inkline.protocol

// The messages of PROTOCOL.md 4.7 to 4.9 and 9 to 11. IDs of phones, tokens, nonces
// and hashes are lowercase hexadecimal text here, as in the hashes of section 11.

data class Undo(val seq: Long, val actionId: Long, val revision: Long) : Message {
    companion object {
        const val TYPE = 0x21
    }
}

data class Redo(val seq: Long, val actionId: Long, val revision: Long) : Message {
    companion object {
        const val TYPE = 0x22
    }
}

data class Clear(val seq: Long, val actionId: Long, val strokeIds: List<Long>) : Message {
    companion object {
        const val TYPE = 0x23
    }
}

data class ActionState(val actionId: Long, val revision: Long, val undone: Boolean)

data class ActionStates(val states: List<ActionState>) : Message {
    companion object {
        const val TYPE = 0x24
    }
}

/** Where the PC shows the drawing. */
enum class Mode { OVERLAY, BOARD }

enum class SaveStep { PLEASE, SAVED, FAILED }

/** [size] is 0 small, 1 medium or 2 large. */
data class ToolState(val size: Int, val colour: Colour) : Message {
    companion object {
        const val TYPE = 0x40
    }
}

data class Ghost(val on: Boolean) : Message {
    companion object {
        const val TYPE = 0x41
    }
}

data class SetMode(val mode: Mode) : Message {
    companion object {
        const val TYPE = 0x42
    }
}

data class ShowOverlay(val shown: Boolean) : Message {
    companion object {
        const val TYPE = 0x43
    }
}

data class SavePng(val step: SaveStep = SaveStep.PLEASE) : Message {
    companion object {
        const val TYPE = 0x44
    }
}

data class Hud(val on: Boolean) : Message {
    companion object {
        const val TYPE = 0x45
    }
}

data class Target(val aspect: Float) : Message {
    companion object {
        const val TYPE = 0x46
    }
}

/** The PC's real state, and how it wants lines to look. */
data class State(
    val mode: Mode,
    val overlayShown: Boolean,
    val ghost: Boolean,
    val hud: Boolean,
    val ghostSeconds: Float,
    val maxWidths: List<Float>,
    val minWidthRatio: Float,
    val pressureCurve: Float,
    val minCutoffHz: Float,
    val beta: Float,
    val dCutoffHz: Float,
) : Message {
    companion object {
        const val TYPE = 0x47
        const val SIZES = 3
    }
}

data class Hello(
    val version: Int,
    val phoneId: String,
    val token: String,
    val drawingId: Long,
    val name: String,
) : Message {
    /** Without the token, so that it can't get into a log. */
    override fun toString() = "Hello(version=$version, phoneId=$phoneId, name=$name)"

    companion object {
        const val TYPE = 0x60
    }
}

data class Welcome(val version: Int, val known: Boolean, val lastSeq: Long, val name: String) : Message {
    companion object {
        const val TYPE = 0x61
    }
}

/** Why the PC closes the connection. [code] is the number on the wire. */
enum class Reason(val code: Int) {
    NOT_PAIRED(1),
    VERSION(2),
    REPLACED(3),
    PAIRING_CLOSED(4),
    PAIRING_BUSY(5),
    PAIRING_FAILED(6),
    PAIRING_DENIED(7),
    TOO_MANY_CODES(8),
}

/** [reason] is a number, because a newer PC may have reasons that this phone doesn't know. */
data class Refused(val reason: Int, val version: Int) : Message {
    val known get() = Reason.entries.firstOrNull { it.code == reason } ?: Reason.PAIRING_FAILED

    companion object {
        const val TYPE = 0x62
    }
}

data class Ack(val seq: Long) : Message {
    companion object {
        const val TYPE = 0x63
    }
}

data class Ping(val pingId: Long, val sentNs: Long) : Message {
    companion object {
        const val TYPE = 0x64
    }
}

data class Pong(val pingId: Long, val sentNs: Long, val receivedNs: Long, val answeredNs: Long) : Message {
    companion object {
        const val TYPE = 0x65
    }
}

/** Latency in milliseconds. */
data class Stats(
    val count: Long,
    val requestP50: Float,
    val requestP95: Float,
    val paintP50: Float,
    val paintP95: Float,
    val clockError: Float,
) : Message {
    companion object {
        const val TYPE = 0x66
    }
}

data class PairStart(val version: Int, val phoneId: String, val commit: String, val name: String) : Message {
    companion object {
        const val TYPE = 0x80
    }
}

data class PairNonce(val nonce: String) : Message {
    companion object {
        const val TYPE = 0x81
    }
}

data class PairReveal(val nonce: String) : Message {
    companion object {
        const val TYPE = 0x82
    }
}

data object PairConfirm : Message {
    const val TYPE = 0x83
}

data class PairResult(val token: String, val name: String) : Message {
    override fun toString() = "PairResult(name=$name)"

    companion object {
        const val TYPE = 0x84
    }
}
