package com.h4ndr3x.inkline.net

import java.net.InetAddress
import java.net.ServerSocket
import java.security.KeyStore
import java.security.cert.CertificateException
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class SecureDiallerTest {
    @Test
    fun onlyThePairedPcsCertificateIsAccepted() {
        // Any two real certificates will do. Java brings some.
        val factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        factory.init(null as KeyStore?)
        val (one, other) = factory.trustManagers.filterIsInstance<X509TrustManager>().first().acceptedIssuers

        val pairing = Pin(wanted = null)
        pairing.checkServerTrusted(arrayOf(one), "RSA")
        assertEquals(64, pairing.seen.length)

        val paired = Pin(pairing.seen)
        paired.checkServerTrusted(arrayOf(one), "RSA")
        assertEquals(false, paired.refused)
        assertThrows(CertificateException::class.java) { paired.checkServerTrusted(arrayOf(other), "RSA") }
        assertTrue(paired.refused)
        assertThrows(CertificateException::class.java) { paired.checkServerTrusted(emptyArray(), "RSA") }
    }

    @Test
    fun noSocketWaitsForMoreToSend() {
        val here = InetAddress.getLoopbackAddress()
        ServerSocket(0, 10, here).use { server ->
            val port = server.localPort
            listOf(
                PromptSockets.createSocket(),
                PromptSockets.createSocket(here.hostAddress, port),
                PromptSockets.createSocket(here, port),
                PromptSockets.createSocket(here.hostAddress, port, here, 0),
                PromptSockets.createSocket(here, port, here, 0),
            ).forEach { socket -> socket.use { assertTrue(it.tcpNoDelay) } }
        }
    }
}
