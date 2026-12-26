package com.h4ndr3x.inkline

import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.h4ndr3x.inkline.net.FoundPc
import com.h4ndr3x.inkline.net.NsdPcFinder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * The phone's half of the search for a PC, with Android's real mDNS. The phone itself
 * announces a made-up PC, in the way the PC does it (`pc/inkline/discovery.py`), so
 * the test needs Wi-Fi but no PC and no firewall rule.
 */
@RunWith(AndroidJUnit4::class)
class PcFinderTest : NsdManager.RegistrationListener {
    private val context = ApplicationProvider.getApplicationContext<android.content.Context>()
    private val nsd = context.getSystemService(NsdManager::class.java)
    private val main = context.mainExecutor
    private val announced = CountDownLatch(1)
    private val lists = LinkedBlockingQueue<List<FoundPc>>()

    @Test
    fun findsAnAnnouncedPcAndForgetsItAfterwards() {
        val service = NsdServiceInfo().apply {
            serviceName = NAME
            serviceType = Config.SERVICE_TYPE
            port = PORT
            setAttribute("v", "1")
            setAttribute("id", ID)
        }
        val finder = NsdPcFinder(context, main, lists::add)
        nsd.registerService(service, NsdManager.PROTOCOL_DNS_SD, main, this)
        try {
            assertTrue("Android announced nothing", announced.await(PATIENCE_S, TimeUnit.SECONDS))
            onMain(finder::start)
            val pc = waitForPc()
            assertEquals(ID, pc.id)
            assertEquals(PORT, pc.address.port)
            assertTrue("${pc.address} is no IPv4 address", Regex("(\\d+\\.){3}\\d+").matches(pc.address.host))
        } finally {
            onMain(finder::stop)
            nsd.unregisterService(this)
        }
        assertEquals("nothing is left after the search", emptyList<FoundPc>(), lists.last())
    }

    private fun onMain(work: () -> Unit) = InstrumentationRegistry.getInstrumentation().runOnMainSync(work)

    /** Other PCs may be there as well. */
    private fun waitForPc(): FoundPc {
        while (true) {
            val list = lists.poll(PATIENCE_S, TimeUnit.SECONDS) ?: throw AssertionError("the PC wasn't found")
            return list.firstOrNull { it.name == NAME } ?: continue
        }
    }

    override fun onServiceRegistered(service: NsdServiceInfo) = announced.countDown()
    override fun onRegistrationFailed(service: NsdServiceInfo, errorCode: Int) = Unit
    override fun onServiceUnregistered(service: NsdServiceInfo) = Unit
    override fun onUnregistrationFailed(service: NsdServiceInfo, errorCode: Int) = Unit

    private companion object {
        const val NAME = "Inkline test"
        const val ID = "0123456789abcdef"
        const val PORT = 47_999
        const val PATIENCE_S = 15L
    }
}
