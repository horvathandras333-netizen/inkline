package com.h4ndr3x.inkline.net

import android.content.SharedPreferences
import androidx.core.content.edit
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.ProtocolException
import com.h4ndr3x.inkline.protocol.State

/** In the app's own storage, which isn't part of any backup (see the manifest). */
class PreferencesMemory(private val store: SharedPreferences) : Memory {
    override val phoneId = store.getString(PHONE_ID, null)
        ?: randomHex(PHONE_ID_BYTES).also { store.edit { putString(PHONE_ID, it) } }

    override var pc: PairedPc?
        get() {
            val fingerprint = store.getString(FINGERPRINT, null) ?: return null
            val token = store.getString(TOKEN, null) ?: return null
            return PairedPc(store.getString(PC_NAME, null).orEmpty(), fingerprint, token)
        }
        set(value) = store.edit {
            putString(PC_NAME, value?.name)
            putString(FINGERPRINT, value?.fingerprint)
            putString(TOKEN, value?.token)
        }

    override var lanAddress: PcAddress?
        get() = store.getString(LAN_ADDRESS, null)?.let(PcAddress::parse)
        set(value) = store.edit { putString(LAN_ADDRESS, value?.toString()) }

    override var aspect: Float?
        get() = store.getFloat(ASPECT, 0f).takeIf { it > 0f }
        set(value) = store.edit { putFloat(ASPECT, value ?: 0f) }

    @OptIn(ExperimentalStdlibApi::class)
    override var state: State?
        get() = store.getString(STATE, null)?.let {
            try {
                Protocol.decode(it.hexToByteArray()) as? State
            } catch (_: ProtocolException) {
                null // An older version of the app kept it.
            }
        }
        set(value) = store.edit { putString(STATE, value?.let { Protocol.encode(it).toHexString() }) }

    private companion object {
        const val PHONE_ID = "phone_id"
        const val PC_NAME = "pc_name"
        const val FINGERPRINT = "pc_fingerprint"
        const val TOKEN = "pc_token"
        const val LAN_ADDRESS = "pc_lan_address"
        const val ASPECT = "target_aspect"
        const val STATE = "pc_state"
    }
}
