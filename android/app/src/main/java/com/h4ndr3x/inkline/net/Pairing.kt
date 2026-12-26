package com.h4ndr3x.inkline.net

import com.h4ndr3x.inkline.Config
import java.security.MessageDigest
import java.security.SecureRandom

/**
 * The phone's half of pairing (PROTOCOL.md 11). The code is worked out from both
 * nonces and the certificate the phone sees, so a computer in between would make
 * the PC show another code.
 */
class Pairing(private val phoneId: String, val nonce: String = randomHex(NONCE_BYTES)) {
    val commitment = sha256("inkline-commit-v1:$nonce:$phoneId").toHex()
    private var code: String? = null
    var triesLeft = Config.CODE_TRIES
        private set

    fun onPcNonce(pcNonce: String, fingerprint: String) {
        code = codeOf(phoneId, fingerprint, nonce, pcNonce)
    }

    /** Whether the user typed what the PC shows. Each wrong one costs a try. */
    fun isRight(typed: String): Boolean {
        check(triesLeft > 0) { "no tries left" }
        return (code != null && typed == code).also { if (!it) triesLeft-- }
    }

    companion object {
        const val NONCE_BYTES = 16
        const val DIGITS = 6

        fun codeOf(phoneId: String, fingerprint: String, nonce: String, pcNonce: String): String {
            val digest = sha256("inkline-pair-v1:$phoneId:$fingerprint:$nonce:$pcNonce")
            val number = digest.take(4).fold(0L) { sum, byte -> sum shl 8 or (byte.toLong() and 0xFF) }
            return (number % 1_000_000).toString().padStart(DIGITS, '0')
        }
    }
}

internal fun sha256(data: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(data)
private fun sha256(text: String) = sha256(text.toByteArray(Charsets.US_ASCII))

@OptIn(ExperimentalStdlibApi::class)
internal fun ByteArray.toHex() = toHexString()

internal fun randomHex(bytes: Int) = ByteArray(bytes).also(SecureRandom()::nextBytes).toHex()
