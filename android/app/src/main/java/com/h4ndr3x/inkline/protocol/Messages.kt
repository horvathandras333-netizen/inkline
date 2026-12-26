package com.h4ndr3x.inkline.protocol

/** One message of PROTOCOL.md section 4. The field names are the same as there. */
sealed interface Message

data class Colour(val red: Int, val green: Int, val blue: Int, val alpha: Int = 255)

data class StrokeBegin(
    val seq: Long,
    val strokeId: Long,
    val flags: Int,
    val colour: Colour,
    val minWidth: Float,
    val maxWidth: Float,
    val pressureCurve: Float,
    val minCutoffHz: Float,
    val beta: Float,
    val dCutoffHz: Float,
) : Message {
    companion object {
        const val TYPE = 0x01
        const val FLAG_GHOST = 0x01
    }
}

data class Sample(
    val tNs: Long,
    val x: Float,
    val y: Float,
    val pressure: Float,
    val tilt: Float,
    val orientation: Float,
    val flags: Int = 0,
) {
    companion object {
        const val FLAG_PEN_DOWN = 0x01
        const val FLAG_PEN_UP = 0x02
        const val FLAG_SIDE_BUTTON = 0x04
    }
}

data class Samples(
    val seq: Long,
    val strokeId: Long,
    val flags: Int,
    val samples: List<Sample>,
) : Message {
    companion object {
        const val TYPE = 0x02
        const val FLAG_QUEUED = 0x01
    }
}

data class StrokeEnd(
    val seq: Long,
    val strokeId: Long,
    val sampleCount: Long,
    val tNs: Long,
) : Message {
    companion object {
        const val TYPE = 0x03
    }
}

data class Hover(val tNs: Long, val x: Float, val y: Float, val flags: Int) : Message {
    companion object {
        const val TYPE = 0x04
        const val FLAG_ERASING = 0x01
    }
}

data class HoverExit(val tNs: Long) : Message {
    companion object {
        const val TYPE = 0x05
    }
}

data class Erase(val seq: Long, val actionId: Long, val strokeIds: List<Long>) : Message {
    companion object {
        const val TYPE = 0x20
    }
}

/** A type this version doesn't know. The receiver skips it. */
class Unknown(val type: Int, val data: ByteArray) : Message

/** The message's place in the drawing, or 0 if it has none (PROTOCOL.md 2). */
val Message.seq: Long
    get() = when (this) {
        is StrokeBegin -> seq
        is Samples -> seq
        is StrokeEnd -> seq
        is Erase -> seq
        is Undo -> seq
        is Redo -> seq
        is Clear -> seq
        else -> 0
    }
