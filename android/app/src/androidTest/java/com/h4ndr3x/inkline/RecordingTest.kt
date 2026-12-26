package com.h4ndr3x.inkline

import android.content.ContentUris
import android.provider.MediaStore
import android.view.MotionEvent
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.h4ndr3x.inkline.protocol.Erase
import com.h4ndr3x.inkline.protocol.HoverExit
import com.h4ndr3x.inkline.record.InkFile
import com.h4ndr3x.inkline.record.Recording
import com.h4ndr3x.inkline.record.SharedStorage
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Starting and stopping a recording from the panel, and the file that comes out. */
@RunWith(AndroidJUnit4::class)
class RecordingTest {
    @Test
    fun thePanelRecordsWhatIsDrawn() = onCanvas {
        draw(*line(0.3f, 0.2f, 0.7f, 0.2f)) // Before the recording, so not in it.
        tap(activity.getString(R.string.not_connected))
        tap(activity.getString(R.string.record))
        find(activity.getString(R.string.recording))
        val name = (activity.model.recorder.state.value as Recording.On).name
        val before = messages.size

        draw(*line(0.4f, 0.5f, 0.8f, 0.6f))
        val erased = draw(*line(0.4f, 0.8f, 0.8f, 0.7f))
        inject(MotionEvent.ACTION_HOVER_ENTER, at(0.5f, 0.5f, pressure = 0f))
        inject(MotionEvent.ACTION_HOVER_EXIT, at(0.5f, 0.5f, pressure = 0f))
        draw(*line(0.6f, 0.7f, 0.6f, 0.8f, steps = 3, tool = MotionEvent.TOOL_TYPE_ERASER))
        val recorded = messages.drop(before)

        tap(activity.getString(R.string.record))
        find(activity.getString(R.string.record_saved, "${Config.RECORDINGS_FOLDER}/$name"))
        assertEquals(Recording.Saved(name), activity.model.recorder.state.value)
        draw(*line(0.3f, 0.9f, 0.7f, 0.9f)) // After it.

        val file = InkFile.read(readAndDelete(name))
        assertNull(file.problem)
        assertEquals(Config.DEFAULT_TARGET_ASPECT, file.header.aspect)
        assertEquals(recorded, file.records.map { it.message })
        assertTrue(recorded.any { it is HoverExit })
        assertEquals(listOf(erased), recorded.filterIsInstance<Erase>().flatMap { it.strokeIds })
    }

    /** For `evidence.py`, which paints the recording on the PC and compares it with the screen. */
    @Test
    fun aRecordingHoldsTheWholeDrawing() = onCanvas {
        tap(activity.getString(R.string.not_connected))
        tap(activity.getString(R.string.record))
        val name = (activity.model.recorder.state.value as Recording.On).name
        draw(*wave(0.35f, 0.95f, 0.35f, 0.15f))
        draw(*wave(0.1f, 0.7f, 0.75f, 0.1f))
        val erased = draw(*line(0.4f, 0.9f, 0.9f, 0.6f))
        val dot = at(0.85f, 0.8f, pressure = 1f)
        inject(MotionEvent.ACTION_DOWN, dot)
        inject(MotionEvent.ACTION_UP, dot)
        draw(*line(0.75f, 0.62f, 0.78f, 0.75f, steps = 3), buttons = MotionEvent.BUTTON_STYLUS_PRIMARY)
        assertEquals(3, visible.size)
        assertTrue(erased !in visible)
        tap(activity.getString(R.string.record))
        find(activity.getString(R.string.record_saved, "${Config.RECORDINGS_FOLDER}/$name"))
        keep("panel.png", look())
        tap(activity.getString(R.string.not_connected)) // Closes the panel.
        keep("recording.png", look())
        val bytes = readAndDelete(name)
        assertNull(InkFile.read(bytes).problem)
        keep("recording.ink", bytes)
    }

    /** What Android has under that name in `Documents/Inkline`. The test's own file does not stay there. */
    private fun CanvasRobot.readAndDelete(name: String): ByteArray {
        val resolver = activity.contentResolver
        val columns = arrayOf(MediaStore.MediaColumns._ID, MediaStore.MediaColumns.RELATIVE_PATH)
        val id = resolver.query(
            SharedStorage.FILES, columns, "${MediaStore.MediaColumns.DISPLAY_NAME} = ?", arrayOf(name), null,
        )!!.use { rows ->
            assertEquals("files called $name", 1, rows.count)
            rows.moveToFirst()
            assertEquals("${Config.RECORDINGS_FOLDER}/", rows.getString(1))
            rows.getLong(0)
        }
        val uri = ContentUris.withAppendedId(SharedStorage.FILES, id)
        return resolver.openInputStream(uri)!!.use { it.readBytes() }.also { resolver.delete(uri, null, null) }
    }
}
