package com.h4ndr3x.inkline.record

import android.content.ContentResolver
import android.content.ContentValues
import android.provider.MediaStore
import com.h4ndr3x.inkline.Config
import java.io.IOException
import java.io.OutputStream

/**
 * Makes files in `Documents/Inkline`, where any file app and a USB cable reach
 * them. It needs no permission for files of its own.
 */
class SharedStorage(private val resolver: ContentResolver) {
    fun create(name: String): OutputStream {
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            // Android keeps the name's own ending only for a type it knows nothing about.
            put(MediaStore.MediaColumns.MIME_TYPE, "application/octet-stream")
            put(MediaStore.MediaColumns.RELATIVE_PATH, Config.RECORDINGS_FOLDER)
        }
        try {
            val uri = resolver.insert(FILES, values) ?: throw IOException("no file could be made")
            return resolver.openOutputStream(uri) ?: throw IOException("the new file can't be opened")
        } catch (error: RuntimeException) {
            // Such as IllegalStateException when the storage is not there.
            throw IOException(error)
        }
    }

    companion object {
        val FILES = MediaStore.Files.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)!!
    }
}
