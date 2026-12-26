package com.h4ndr3x.inkline.net

import com.h4ndr3x.inkline.Golden
import com.h4ndr3x.inkline.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingTest {
    /** The PC's tests read the same file, so both sides show and expect the same code. */
    @Test
    fun theCodeIsTheOneThePcShows() {
        @Suppress("UNCHECKED_CAST")
        val golden = Golden.load(Golden.file("pairing.json")) as JsonObject
        fun text(name: String) = golden[name] as String
        val pairing = Pairing(text("phone_id"), text("nonce_a"))
        assertEquals(text("commit"), pairing.commitment)

        assertFalse("nothing is right before the PC has answered", pairing.isRight(text("code")))
        pairing.onPcNonce(text("nonce_b"), text("cert_fp"))
        assertTrue(pairing.isRight(text("code")))
        assertEquals(2, pairing.triesLeft)

        // A computer in between has another certificate.
        val other = Pairing(text("phone_id"), text("nonce_a"))
        other.onPcNonce(text("nonce_b"), text("cert_fp").replaceFirst('f', 'e'))
        assertFalse(other.isRight(text("code")))
    }

    @Test
    fun onlyRealAddressesAreAccepted() {
        assertEquals(PcAddress("192.168.1.10", 47_800), PcAddress.parse(" 192.168.1.10 "))
        assertEquals(PcAddress("10.0.0.7", 4711), PcAddress.parse("10.0.0.7:4711"))
        assertEquals("10.0.0.7:4711", PcAddress("10.0.0.7", 4711).toString())
        val forms = listOf("", "192.168.1", "192.168.1.256", "192.168.1.1.1", "10.2.3.4:", "10.2.3.4:0", "10.2.3.4:65536", "a.b.c.d", "10.2.3.4:1:2")
        val onTheInternet = listOf("8.8.8.8", "172.15.0.1", "172.32.0.1", "192.169.1.1", "100.64.0.1")
        for (wrong in forms + onTheInternet) {
            assertNull(wrong, PcAddress.parse(wrong))
        }
    }

    @Test
    fun aPhonesNameFitsIntoAMessage() {
        assertEquals("Angela's S24", shortName("  Angela's \n S24 "))
        assertEquals("ä".repeat(32), shortName("ä".repeat(40)))
        assertEquals("a" + "\uD83D\uDE00".repeat(15), shortName("a" + "\uD83D\uDE00".repeat(40)))
    }
}
