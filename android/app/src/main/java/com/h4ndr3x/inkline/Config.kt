package com.h4ndr3x.inkline

import com.h4ndr3x.inkline.protocol.Colour

/**
 * Every value on the phone that can be tuned.
 *
 * The line's widths and smoothing belong to the PC's `config.toml`, which sends
 * them after connecting. These are the defaults for a phone that has
 * never connected. `fixtures/defaults.json` keeps the two the same.
 */
object Config {
    /** Width at full pressure of the small, medium and large brush, in target heights. */
    val MAX_WIDTHS = listOf(0.0025f, 0.005f, 0.01f)
    const val FIRST_SIZE = 1

    /** Width at no pressure, as a share of the width at full pressure. */
    const val MIN_WIDTH_RATIO = 0.25f
    const val PRESSURE_CURVE = 0.7f

    /** One-euro filter, PROTOCOL.md section 7. */
    const val MIN_CUTOFF_HZ = 3f
    const val BETA = 30f
    const val D_CUTOFF_HZ = 10f

    /** Bone, vermilion, yellow, green, lapis-light and ink. */
    val COLOURS = listOf(
        Colour(0xF2, 0xF0, 0xEA),
        Colour(0xFF, 0x5B, 0x35),
        Colour(0xFF, 0xC5, 0x3D),
        Colour(0x3D, 0xD6, 0x8C),
        Colour(0x87, 0x96, 0xFF),
        Colour(0x0E, 0x0F, 0x13),
    )
    const val FIRST_COLOUR = 0

    /**
     * The pen with the colour of the phone's own canvas can't be seen on it. The phone
     * shows its lines in this colour. What it sends, and the PC shows, is the real one.
     */
    val SHOWN_AS = mapOf(COLOURS[5] to Colour(0x74, 0x78, 0x82))

    /**
     * Ghost ink: how many seconds after the pen was lifted a stroke is
     * gone, until a PC has said so.
     */
    const val GHOST_SECONDS = 3f

    /** Between two pictures of a stroke that fades. */
    const val GHOST_STEP_MS = 33L

    /**
     * A tap with two or three fingers: how long it may take from the first finger
     * down to the last one up, and how far each finger may move meanwhile. A touch that
     * is wider than this comes from a palm. Android's own word for a palm counts too.
     */
    const val TAP_MS = 350L
    const val TAP_MOVE_DP = 16f
    const val PALM_WIDTH_DP = 100f

    /** How long the toolbar says what became of a picture. */
    const val NOTICE_MS = 3_000L

    /** How long it says after a start that the last drawing couldn't be read. */
    const val LOST_NOTICE_MS = 15_000L

    /** How long the toolbar takes to open or close. */
    const val MOTION_MS = 200

    /**
     * How near the pen must come to a line's edge to erase it, in target heights.
     * 0.01 is about 0.7 mm on the S24 Ultra.
     */
    const val ERASER_RADIUS = 0.01f

    /** Shape of the drawing area until a PC says what its target looks like. */
    const val DEFAULT_TARGET_ASPECT = 16f / 9f

    /** Free space between the edge of the screen and the drawing area. */
    const val CANVAS_MARGIN_DP = 8f

    /** The line around the drawing area, just outside it. */
    const val OUTLINE_WIDTH_DP = 1f

    /** The port the PC listens on (D8), and where a cable leads. */
    const val PC_PORT = 47_800
    const val CABLE_HOST = "127.0.0.1"

    /** What PCs announce on the network (PROTOCOL.md 1). */
    const val SERVICE_TYPE = "_inkline._tcp"

    /** How long to wait at one address before trying the next. */
    const val CONNECT_TIMEOUT_MS = 2_000L

    /** A connection that has been silent for so long is dead (PROTOCOL.md 10.4). */
    const val SILENCE_MS = 5_000L
    const val WATCH_EVERY_MS = 500L

    /** Pauses between two searches for the PC. Each is twice as long as the one before. */
    const val FIRST_RETRY_MS = 250L
    const val LAST_RETRY_MS = 3_000L

    /** How much ink may wait inside the connection, and when to look again after that. */
    const val SEND_AHEAD_BYTES = 1L shl 20
    const val SEND_AGAIN_MS = 20L

    /** Wrong codes that may be typed while pairing. */
    const val CODE_TRIES = 3

    /** A drawing kept from last time that is longer than this is reduced to what can be seen. */
    const val KEPT_DRAWING_BYTES = 16L shl 20

    /** The pause before a drawing that couldn't be written is tried again. */
    const val KEEP_AGAIN_MS = 5_000L

    /** After the app was started again, the seqs of a kept drawing go on up to this much higher. */
    const val SEQ_JUMP = 1L shl 24

    /** Where recordings go, seen from the phone's shared storage. */
    const val RECORDINGS_FOLDER = "Documents/Inkline"
}
