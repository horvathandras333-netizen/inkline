package com.h4ndr3x.inkline.net

import android.annotation.SuppressLint
import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.protocol.Ping
import com.h4ndr3x.inkline.protocol.Pong
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.ProtocolException
import java.net.InetAddress
import java.net.Socket
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.concurrent.Executor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.SocketFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.X509TrustManager
import okhttp3.ConnectionSpec
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.TlsVersion
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString

/** Opens the real connections. Their events arrive on [main]. */
class SecureDialler(private val main: Executor) : Dialler {
    private val client = OkHttpClient.Builder()
        .socketFactory(PromptSockets)
        .retryOnConnectionFailure(false)
        .connectTimeout(Config.CONNECT_TIMEOUT_MS, TimeUnit.MILLISECONDS)
        // Only until the WebSocket is open. PcLink watches it from then on.
        .readTimeout(Config.SILENCE_MS, TimeUnit.MILLISECONDS)
        .protocols(listOf(okhttp3.Protocol.HTTP_1_1))
        .connectionSpecs(listOf(ConnectionSpec.Builder(ConnectionSpec.MODERN_TLS).tlsVersions(TlsVersion.TLS_1_3).build()))
        // The PC is known by its certificate, not by its name or address.
        .hostnameVerifier { _, _ -> true }
        .build()

    override fun dial(address: PcAddress, fingerprint: String?, events: WireEvents): Wire {
        val pin = Pin(fingerprint)
        val request = Request.Builder().url("https://${address.host}:${address.port}/").build()
        return SecureWire(events, pin, main).also { wire ->
            wire.socket = client.newBuilder().sslSocketFactory(pin.sockets, pin).build().newWebSocket(request, wire)
        }
    }
}

/**
 * Accepts the one certificate with this fingerprint, and nothing else.
 * While pairing there is none yet. Then the code decides, which depends on [seen].
 */
@SuppressLint("CustomX509TrustManager")
internal class Pin(private val wanted: String?) : X509TrustManager {
    @Volatile
    var seen = ""
        private set

    @Volatile
    var refused = false
        private set

    val sockets: SSLSocketFactory =
        SSLContext.getInstance("TLSv1.3").apply { init(null, arrayOf(this@Pin), null) }.socketFactory

    override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
        val certificate = chain?.firstOrNull() ?: throw CertificateException("no certificate")
        seen = sha256(certificate.encoded).toHex()
        if (wanted != null && seen != wanted) {
            refused = true
            throw CertificateException("this is another PC")
        }
    }

    override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) =
        throw CertificateException("the phone is never the server")

    override fun getAcceptedIssuers() = emptyArray<X509Certificate>()
}

private class SecureWire(
    private val events: WireEvents,
    private val pin: Pin,
    private val main: Executor,
) : WebSocketListener(), Wire {
    lateinit var socket: WebSocket
    private val ended = AtomicBoolean()

    @Volatile
    override var heardNs = System.nanoTime()
        private set

    override val waiting get() = socket.queueSize()

    override fun send(bytes: ByteArray) {
        socket.send(bytes.toByteString())
    }

    override fun close() {
        socket.close(NORMAL, null)
    }

    override fun drop() = socket.cancel()

    override fun onOpen(webSocket: WebSocket, response: Response) {
        heardNs = System.nanoTime()
        main.execute { events.onOpen(pin.seen) }
    }

    /** On the thread that reads, so that a PING doesn't wait for the screen. */
    override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
        val now = System.nanoTime()
        heardNs = now
        val message = try {
            Protocol.decode(bytes.toByteArray())
        } catch (_: ProtocolException) {
            return broken(webSocket)
        }
        if (message is Ping) {
            val pong = Pong(message.pingId, message.sentNs, receivedNs = now, answeredNs = System.nanoTime())
            webSocket.send(Protocol.encode(pong).toByteString())
        } else {
            main.execute { events.onMessage(message) }
        }
    }

    override fun onMessage(webSocket: WebSocket, text: String) = broken(webSocket)

    override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
        webSocket.close(NORMAL, null)
        end()
    }

    override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = end()

    private fun broken(webSocket: WebSocket) {
        webSocket.cancel()
        end()
    }

    private fun end() {
        if (ended.compareAndSet(false, true)) main.execute { events.onClosed(pin.refused) }
    }

    private companion object {
        const val NORMAL = 1000
    }
}

/** Sends every message at once, instead of waiting for more to go with it. */
internal object PromptSockets : SocketFactory() {
    private val plain = getDefault()

    private fun Socket.prompt() = apply { tcpNoDelay = true }

    override fun createSocket() = plain.createSocket().prompt()
    override fun createSocket(host: String?, port: Int) = plain.createSocket(host, port).prompt()
    override fun createSocket(host: InetAddress?, port: Int) = plain.createSocket(host, port).prompt()
    override fun createSocket(host: String?, port: Int, localHost: InetAddress?, localPort: Int) =
        plain.createSocket(host, port, localHost, localPort).prompt()
    override fun createSocket(host: InetAddress?, port: Int, localHost: InetAddress?, localPort: Int) =
        plain.createSocket(host, port, localHost, localPort).prompt()
}
