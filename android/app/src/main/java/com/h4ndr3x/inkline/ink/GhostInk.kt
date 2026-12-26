package com.h4ndr3x.inkline.ink

/**
 * How much of a ghost stroke can still be seen, [sinceNs] after the pen was lifted.
 * It gets paler all the time, from 1 to 0 in [seconds]. The PC does the same.
 */
fun ghostOpacity(sinceNs: Long, seconds: Float): Float = (1f - sinceNs / NS_PER_S / seconds).coerceIn(0f, 1f)

/** For a stroke from before the app was started. The phone's clock begins again when the phone does. */
fun Stroke.hasFaded(nowNs: Long, seconds: Float): Boolean {
    val lifted = end?.tNs ?: return false
    return isGhost && (lifted > nowNs || ghostOpacity(nowNs - lifted, seconds) == 0f)
}

private const val NS_PER_S = 1e9f
