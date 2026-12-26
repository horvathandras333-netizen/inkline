package com.h4ndr3x.inkline.input

enum class PenAction { DOWN, MOVE, UP, CANCEL, HOVER, HOVER_EXIT }

/** Where the pen was at one moment, in pixels of the canvas. */
data class PenPoint(
    val tNs: Long,
    val x: Float,
    val y: Float,
    val pressure: Float,
    val tilt: Float,
    val orientation: Float,
)

/**
 * What the pen did, with nothing of Android in it, so that the rules in
 * `InkController` can be tested without a phone.
 *
 * [points] are oldest first. Empty after a cancel, whose position means nothing.
 */
data class PenEvent(
    val action: PenAction,
    val tNs: Long,
    val points: List<PenPoint>,
    val eraserEnd: Boolean = false,
    val sideButton: Boolean = false,
) {
    /** The side button and the pen's eraser end both make it an eraser. */
    val erases: Boolean get() = eraserEnd || sideButton
}
