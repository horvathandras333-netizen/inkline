package com.h4ndr3x.inkline.net

import android.content.Context
import android.net.Network
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import android.util.Log
import com.h4ndr3x.inkline.Config
import java.net.Inet4Address
import java.util.concurrent.Executor

/** Finds PCs that announce themselves with mDNS (PROTOCOL.md 1). Android does the asking. */
class NsdPcFinder(
    context: Context,
    private val main: Executor,
    private val changed: (List<FoundPc>) -> Unit,
) : PcFinder {
    private val nsd = context.getSystemService(NsdManager::class.java)
    /** Without it the Wi-Fi chip may drop announcements to save power. */
    private val multicast = context.getSystemService(WifiManager::class.java)
        .createMulticastLock("Inkline").apply { setReferenceCounted(false) }
    private var round: Round? = null

    override fun start() {
        if (round != null) return
        multicast.acquire()
        round = Round().also(Round::begin)
    }

    override fun stop() {
        val ended = round ?: return
        round = null
        ended.end()
        multicast.release()
        changed(emptyList())
    }

    /** One search, from start to stop. Android wants new listeners for each. */
    private inner class Round : NsdManager.DiscoveryListener {
        private val found = LinkedHashMap<String, FoundPc>()
        private val watched = HashMap<String, NsdManager.ServiceInfoCallback>()

        fun begin() = tryTo("look for PCs") {
            nsd.discoverServices(Config.SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, null as Network?, main, this)
        }

        fun end() {
            tryTo("stop looking") { nsd.stopServiceDiscovery(this) }
            watched.values.forEach { tryTo("stop watching") { nsd.unregisterServiceInfoCallback(it) } }
            watched.clear()
        }

        override fun onServiceFound(service: NsdServiceInfo) {
            val name = service.serviceName
            if (round !== this || name in watched) return
            val callback = Watch(name)
            watched[name] = callback
            tryTo("ask for an address") { nsd.registerServiceInfoCallback(service, main, callback) }
        }

        override fun onServiceLost(service: NsdServiceInfo) {
            watched.remove(service.serviceName)?.let { tryTo("stop watching") { nsd.unregisterServiceInfoCallback(it) } }
            tell(service.serviceName, null)
        }

        private fun tell(name: String, pc: FoundPc?) {
            if (round !== this || found[name] == pc) return
            if (pc == null) found.remove(name) else found[name] = pc
            changed(found.values.toList())
        }

        override fun onDiscoveryStarted(serviceType: String) = Unit
        override fun onDiscoveryStopped(serviceType: String) = Unit
        override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) = Unit
        override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
            Log.w(TAG, "can't look for PCs: error $errorCode")
        }

        private inner class Watch(private val name: String) : NsdManager.ServiceInfoCallback {
            override fun onServiceUpdated(service: NsdServiceInfo) {
                val host = service.hostAddresses.firstOrNull { it is Inet4Address }?.hostAddress
                val id = service.attributes["id"]?.toString(Charsets.US_ASCII).orEmpty()
                tell(name, host?.let { FoundPc(name, PcAddress(it, service.port), id) })
            }

            override fun onServiceLost() = tell(name, null)
            override fun onServiceInfoCallbackUnregistered() = Unit
            override fun onServiceInfoCallbackRegistrationFailed(errorCode: Int) {
                Log.w(TAG, "can't ask for a PC's address: error $errorCode")
            }
        }
    }

    /** Android throws if a listener isn't registered any more. There is nothing to do about it. */
    private fun tryTo(what: String, work: () -> Unit) = try {
        work()
    } catch (error: IllegalArgumentException) {
        Log.w(TAG, "could not $what", error)
        Unit
    }

    private companion object {
        const val TAG = "InklineFinder"
    }
}
