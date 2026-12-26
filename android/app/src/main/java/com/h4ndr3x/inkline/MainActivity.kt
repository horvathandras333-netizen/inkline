package com.h4ndr3x.inkline

import android.net.wifi.WifiManager
import android.os.Bundle
import android.view.Gravity
import android.view.MotionEvent
import android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
import android.view.WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
import android.widget.FrameLayout
import android.widget.FrameLayout.LayoutParams
import android.widget.FrameLayout.LayoutParams.MATCH_PARENT
import android.widget.FrameLayout.LayoutParams.WRAP_CONTENT
import androidx.activity.ComponentActivity
import androidx.activity.viewModels
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.platform.ComposeView
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import com.h4ndr3x.inkline.input.PenEventReader
import com.h4ndr3x.inkline.ui.InkView
import com.h4ndr3x.inkline.ui.InklineTheme
import com.h4ndr3x.inkline.ui.Status
import com.h4ndr3x.inkline.ui.Toolbar

class MainActivity : ComponentActivity() {
    val model: InkViewModel by viewModels()
    lateinit var canvas: InkView
        private set
    private val wifi by lazy {
        getSystemService(WifiManager::class.java)
            .createWifiLock(WifiManager.WIFI_MODE_FULL_LOW_LATENCY, "Inkline")
            .apply { setReferenceCounted(false) }
    }
    private var awake = false

    override fun onCreate(savedInstanceState: Bundle?) {
        // Before the model is made: it reads the extras too.
        if (intent.component?.className != FOR_TESTS) intent.replaceExtras(Bundle.EMPTY)
        super.onCreate(savedInstanceState)
        if (intent.getBooleanExtra(EXTRA_OVER_LOCK_SCREEN, false)) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        }
        window.attributes = window.attributes.apply {
            layoutInDisplayCutoutMode = LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
        }
        canvas = InkView(this, model.ink)
        // One on each side of the target. The pen reaches the canvas without passing through them.
        val toolbar = controls(R.id.toolbar) {
            val state by model.link.state.collectAsState()
            val possible by model.ink.possible.collectAsState()
            Toolbar(model.ink, model.link, state, possible)
        }
        val status = controls(R.id.status) {
            val state by model.link.state.collectAsState()
            val recording by model.recorder.state.collectAsState()
            val kept by model.isKept.collectAsState()
            Status(model.link, state, recording, kept, model.lostDrawing, onRecord = model::record)
            LaunchedEffect(state.connected) { stayAwake(state.connected) }
        }
        setContentView(
            FrameLayout(this).apply {
                addView(canvas, LayoutParams(MATCH_PARENT, MATCH_PARENT))
                addView(toolbar, LayoutParams(WRAP_CONTENT, WRAP_CONTENT, Gravity.TOP or Gravity.LEFT))
                addView(status, LayoutParams(WRAP_CONTENT, WRAP_CONTENT, Gravity.TOP or Gravity.RIGHT))
            },
        )
        hideSystemBars()
    }

    /** With an ID, because Compose saves what is open under it. */
    private fun controls(id: Int, content: @Composable () -> Unit) = ComposeView(this).apply {
        this.id = id
        setContent { InklineTheme(content) }
    }

    override fun onStart() {
        super.onStart()
        model.show(true)
    }

    override fun onStop() {
        model.show(false)
        stayAwake(false)
        super.onStop()
    }

    /** While a PC is connected the screen stays on, and Wi-Fi doesn't doze between two strokes. */
    private fun stayAwake(on: Boolean) {
        if (on == awake) return
        awake = on
        if (on) {
            window.addFlags(FLAG_KEEP_SCREEN_ON)
            wifi.acquire()
        } else {
            window.clearFlags(FLAG_KEEP_SCREEN_ON)
            wifi.release()
        }
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) hideSystemBars()
    }

    override fun dispatchTouchEvent(event: MotionEvent): Boolean {
        PenEventReader.standardise(event)
        return super.dispatchTouchEvent(event)
    }

    /** A swipe from the edge still shows the bars for a moment. */
    private fun hideSystemBars() = WindowCompat.getInsetsController(window, canvas).run {
        systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        hide(WindowInsetsCompat.Type.systemBars())
    }

    companion object {
        /** The other name of this activity in the manifest. Only there the extras below count. */
        const val FOR_TESTS = "com.h4ndr3x.inkline.ForTests"

        /**
         * Shows Inkline over the lock screen, for tests on a phone that nobody can
         * unlock. It unlocks nothing. Off unless a launch sets it.
         */
        const val EXTRA_OVER_LOCK_SCREEN = "over_lock_screen"

        /** An empty drawing that isn't kept, and no PC, for tests. Off unless a launch sets it. */
        const val EXTRA_ALONE = "alone"
    }
}
