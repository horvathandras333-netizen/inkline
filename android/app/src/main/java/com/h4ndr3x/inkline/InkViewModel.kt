package com.h4ndr3x.inkline

import android.app.Application
import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.util.Log
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.SavedStateHandle
import com.h4ndr3x.inkline.ink.InkController
import com.h4ndr3x.inkline.ink.InkListener
import com.h4ndr3x.inkline.ink.hasFaded
import com.h4ndr3x.inkline.net.Later
import com.h4ndr3x.inkline.net.NsdPcFinder
import com.h4ndr3x.inkline.net.Outbox
import com.h4ndr3x.inkline.net.PcLink
import com.h4ndr3x.inkline.net.PreferencesMemory
import com.h4ndr3x.inkline.net.SecureDialler
import com.h4ndr3x.inkline.net.ShortMemory
import com.h4ndr3x.inkline.net.shortName
import com.h4ndr3x.inkline.protocol.seq
import com.h4ndr3x.inkline.record.KeptDrawing
import com.h4ndr3x.inkline.record.Recorder
import com.h4ndr3x.inkline.record.SharedStorage
import java.util.concurrent.Executor
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** What must outlive the screen, for example when the phone switches to dark mode. */
class InkViewModel(app: Application, launch: SavedStateHandle) : AndroidViewModel(app) {
    /** A test's own copy: an empty drawing, nothing kept, and no PC. */
    private val alone = launch.get<Boolean>(MainActivity.EXTRA_ALONE) == true

    val ink = InkController()
    val recorder = Recorder(SharedStorage(app.contentResolver)::create)
    val link: PcLink
    private val kept = if (alone) null else KeptDrawing(app.filesDir.resolve("drawing")) { Log.w(TAG, "the drawing isn't kept", it) }

    /** False while the phone can't save the drawing. */
    val isKept: StateFlow<Boolean> = kept?.isKept ?: MutableStateFlow(true)

    /** The last drawing couldn't be read, so that this one began empty. */
    val lostDrawing get() = kept?.isLost == true

    init {
        val main = Handler(Looper.getMainLooper())
        val memory = if (alone) ShortMemory() else PreferencesMemory(app.getSharedPreferences("inkline", Context.MODE_PRIVATE))
        val ghostSeconds = memory.state?.ghostSeconds ?: Config.GHOST_SECONDS
        val drawing = kept?.load { it.hasFaded(System.nanoTime(), ghostSeconds) } ?: KeptDrawing.Contents(InkController.randomId(), emptyList())
        val outbox = Outbox()
        for (message in drawing.messages) if (message.seq > 0) outbox.add(message)
        link = PcLink(
            ink,
            drawing.drawingId,
            outbox,
            memory,
            phoneName(app),
            SecureDialler(Executor(main::post)),
            Later { delayMs, work -> main.postDelayed(work, delayMs) },
        )
        if (!alone) link.finder = NsdPcFinder(app, Executor(main::post), link::onFound)
        kept?.begin(drawing, ink.targetAspect)
        link.onNewId = { kept?.rename(it) }
        ink.listeners += listOfNotNull(kept, link, InkListener { _, bytes -> recorder.record(bytes) })
        ink.restore(drawing.messages)
    }

    /** The app is on the screen, or not any more. */
    fun show(shown: Boolean) {
        if (alone) return
        if (shown) link.start() else link.stop()
    }

    fun record(on: Boolean) = if (on) recorder.start(ink.targetAspect) else recorder.stop()

    override fun onCleared() {
        link.stop()
        recorder.close()
        kept?.close()
    }

    private fun phoneName(app: Application) =
        shortName(Settings.Global.getString(app.contentResolver, Settings.Global.DEVICE_NAME) ?: Build.MODEL)

    private companion object {
        const val TAG = "Inkline"
    }
}
