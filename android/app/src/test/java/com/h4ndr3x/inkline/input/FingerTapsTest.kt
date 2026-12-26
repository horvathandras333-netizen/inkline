package com.h4ndr3x.inkline.input

import org.junit.Assert.assertEquals
import org.junit.Test

class FingerTapsTest {
    private val taps = mutableListOf<Int>()
    private val hand = FingerTaps(longestMs = 300, movePx = 50f, palmPx = 200f) { taps += it }

    private fun finger(id: Int, x: Float = 400f * id, y: Float = 100f, width: Float = 80f) = Finger(id, x, y, width)

    private fun touch(fingers: List<Finger>, forMs: Long = 100, meanwhile: () -> Unit = {}): List<Int> {
        taps.clear()
        hand.begin(1_000)
        fingers.forEach(hand::down)
        hand.look(fingers)
        meanwhile()
        repeat(fingers.size - 1) { hand.up() }
        hand.look(fingers.takeLast(1))
        hand.end(1_000 + forMs)
        return taps.toList()
    }

    @Test
    fun onlyTwoAndThreeFingersCount() {
        for (count in 1..5) {
            assertEquals("$count", if (count in 2..3) listOf(count) else emptyList<Int>(), touch(List(count) { finger(it) }))
        }
    }

    @Test
    fun aLongTouchIsNoTap() {
        val two = listOf(finger(0), finger(1))
        assertEquals(listOf(2), touch(two, forMs = 300))
        assertEquals(emptyList<Int>(), touch(two, forMs = 301))
    }

    @Test
    fun aMovingTouchIsNoTap() {
        val two = listOf(finger(0), finger(1))
        // A finger is never quite still.
        assertEquals(listOf(2), touch(two) { hand.look(listOf(finger(0, y = 140f), finger(1))) })
        // It counts also when the finger comes back.
        assertEquals(emptyList<Int>(), touch(two) { hand.look(listOf(finger(0), finger(1, y = 160f))) })
    }

    @Test
    fun aPalmIsNoFinger() {
        assertEquals(emptyList<Int>(), touch(listOf(finger(0), finger(1, width = 201f))))
        assertEquals(emptyList<Int>(), touch(listOf(finger(0), Finger(1, 400f, 100f, 80f, isFinger = false))))
        // It becomes wide only when the hand comes to rest.
        assertEquals(emptyList<Int>(), touch(listOf(finger(0), finger(1))) { hand.look(listOf(finger(0, width = 300f), finger(1))) })
    }

    @Test
    fun theFingersMustBeDownTogether() {
        hand.begin(0)
        hand.down(finger(0))
        hand.down(finger(1))
        hand.up()
        hand.down(finger(2))
        hand.end(100)
        assertEquals(emptyList<Int>(), taps)
    }

    @Test
    fun whatThePenOrAndroidSpoilsStaysSpoiltUntilTheNextTouch() {
        val two = listOf(finger(0), finger(1))
        assertEquals(emptyList<Int>(), touch(two, meanwhile = hand::spoil))
        assertEquals(listOf(2), touch(two))
        hand.end(1_100)
        assertEquals("one touch gives one tap", listOf(2), taps)
    }
}
