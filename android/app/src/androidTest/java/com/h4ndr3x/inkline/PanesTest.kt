package com.h4ndr3x.inkline

import android.content.ComponentName
import android.graphics.Rect
import android.view.View
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.h4ndr3x.inkline.net.LinkState
import com.h4ndr3x.inkline.net.PairingStep
import com.h4ndr3x.inkline.net.PcAddress
import com.h4ndr3x.inkline.protocol.Mode
import com.h4ndr3x.inkline.protocol.Reason
import com.h4ndr3x.inkline.protocol.SaveStep
import com.h4ndr3x.inkline.protocol.State
import com.h4ndr3x.inkline.protocol.Stats
import com.h4ndr3x.inkline.record.Recording
import com.h4ndr3x.inkline.ui.AddressPane
import com.h4ndr3x.inkline.ui.Card
import com.h4ndr3x.inkline.ui.ConnectionPanel
import com.h4ndr3x.inkline.ui.InklineTheme
import com.h4ndr3x.inkline.ui.PairingPane
import com.h4ndr3x.inkline.ui.Status
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * How every state of the connection panel, of pairing and of the status looks. The states are made
 * up: no PC is asked and nothing is paired. `python tools/e2e.py pair` pairs for real.
 */
@RunWith(AndroidJUnit4::class)
class PanesTest {
    @Test
    fun everyStepOfPairingHasItsPicture() = onCanvas {
        val typed = mutableListOf<String>()
        show { Card { PairingPane(PairingStep.Code(Config.CODE_TRIES), onCode = { typed += it; false }, onCancel = {}) } }
        "48291".forEach { tap(it.toString()) }
        keep("pairing-code.png", look())
        tap("3")
        assertEquals(listOf("482913"), typed)

        val steps = mapOf(
            "calling" to PairingStep.Calling,
            "wrong-code" to PairingStep.Code(Config.CODE_TRIES - 1),
            "matches" to PairingStep.Matches,
            "failed" to PairingStep.Failed(Reason.PAIRING_CLOSED),
        )
        for ((name, step) in steps) {
            show { Card { PairingPane(step, onCode = { false }, onCancel = {}) } }
            find(activity.getString(if (step is PairingStep.Failed) R.string.close else R.string.cancel))
            keep("pairing-$name.png", look())
        }
    }

    @Test
    fun anAddressCanBeTyped() = onCanvas {
        val typed = mutableListOf<PcAddress>()
        show { Card { AddressPane(onCancel = {}, onAddress = { typed += it }) } }
        "192.168.1.10:47800".forEach { tap(it.toString()) }
        keep("pairing-address.png", look())
        tap(activity.getString(R.string.connect))
        assertEquals(listOf(PcAddress.parse("192.168.1.10:47800")), typed)
    }

    @Test
    fun thePanelSaysWhatIsConnected() = onCanvas {
        val pc = LinkState(pcName = "Test PC")
        val states = mapOf(
            "connected" to pc.copy(address = PcAddress.CABLE),
            "replaced" to pc.copy(stopped = Reason.REPLACED),
            "looking" to pc,
        )
        for ((name, state) in states) {
            show { ConnectionPanel(activity.model.link, state, Recording.Off, onRecord = {}) }
            find(activity.getString(R.string.forget))
            keep("panel-$name.png", look())
        }
    }

    /** Else any app could put Inkline over the lock screen. */
    @Test
    fun onlyAdbMayUseTheTestsWayIn() = onCanvas {
        val asked = ComponentName(activity.packageName, MainActivity.FOR_TESTS)
        val found = activity.packageManager.getActivityInfo(asked, 0)
        assertEquals(android.Manifest.permission.DUMP, found.permission)
        assertEquals(MainActivity::class.java.name, found.targetActivity)
    }

    /** Whatever it says, no part of a 16:9 target lies under it. */
    @Test
    fun theStatusLiesBesideTheTarget() = onCanvas {
        val pc = LinkState(pcName = "Test PC", address = PcAddress.CABLE)
        val stats = Stats(1_000, 12.4f, 118.6f, 16.2f, 121.9f, 0.4f)
        val hud = State(
            Mode.OVERLAY, overlayShown = true, ghost = false, hud = true, ghostSeconds = 3f,
            maxWidths = Config.MAX_WIDTHS, minWidthRatio = 0.25f,
            pressureCurve = 0.7f, minCutoffHz = 3f, beta = 30f, dCutoffHz = 10f,
        )
        val states = mapOf(
            "looking" to pc.copy(address = null),
            "nothing-drawn" to pc,
            "latency" to pc.copy(stats = stats),
            "figures" to pc.copy(stats = stats, pc = hud, picture = SaveStep.PLEASE),
            "long-name" to pc.copy(pcName = "A computer with a very long name", stats = stats),
        )
        for ((name, state) in states) {
            val kept = name != "long-name"
            val recording = if (name == "figures") Recording.On("x.ink") else Recording.Off
            val lost = name == "nothing-drawn"
            show(R.id.status) { Status(activity.model.link, state, recording, kept, lost, onRecord = {}) }
            if (name == "latency") find(activity.getString(R.string.latency, stats.requestP50))
            if (!kept) find(activity.getString(R.string.not_kept))
            if (lost) find(activity.getString(R.string.lost_drawing))
            keep("status-$name.png", look())
            val place = onMain { Rect().also(activity.findViewById<View>(R.id.status)::getGlobalVisibleRect) }
            assertTrue("$name: $place and $frame", place.left >= frame.right && place.bottom < activity.canvas.height)
        }
    }

    private fun CanvasRobot.show(content: @Composable () -> Unit) =
        show(R.id.toolbar) { Box(Modifier.padding(PLACE)) { content() } }

    /** In place of the toolbar or the status. */
    private fun CanvasRobot.show(id: Int, content: @Composable () -> Unit) {
        onMain { activity.findViewById<ComposeView>(id).setContent { InklineTheme(content) } }
        look() // Until the one before has gone.
    }

    private companion object {
        val PLACE = 48.dp
    }
}
