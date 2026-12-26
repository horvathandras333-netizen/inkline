package com.h4ndr3x.inkline.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.R
import com.h4ndr3x.inkline.net.LinkState
import com.h4ndr3x.inkline.net.PcAddress
import com.h4ndr3x.inkline.net.PcLink
import com.h4ndr3x.inkline.protocol.Reason
import com.h4ndr3x.inkline.record.Recording

/** Which PC, how to reach it, and the recording. It opens from the connection status. */
@Composable
fun ConnectionPanel(link: PcLink, state: LinkState, recording: Recording, onRecord: (Boolean) -> Unit) {
    var typing by rememberSaveable { mutableStateOf(false) }
    val pairing = state.pairing
    when {
        pairing != null -> Card { PairingPane(pairing, link::typeCode, link::cancelPairing) }
        typing -> Card {
            AddressPane(onCancel = { typing = false }) { address ->
                typing = false
                if (state.pcName == null) link.pair(address) else link.connectTo(address)
            }
        }
        else -> Card(Modifier.width(PANEL_WIDTH)) {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                if (state.pcName == null) {
                    ChoosePc(state, link::pair)
                } else {
                    ThisPc(state, link)
                }
                Entry(stringResource(R.string.type_address)) { typing = true }
                Line()
                RecordSwitch(recording, onRecord)
            }
        }
    }
}

/** Nothing is paired yet: which PC should it be? */
@Composable
private fun ColumnScope.ChoosePc(state: LinkState, onPair: (PcAddress) -> Unit) {
    Explained(
        stringResource(R.string.pair),
        stringResource(if (state.stopped == Reason.NOT_PAIRED) R.string.forgotten_by_pc else R.string.pair_explained),
    )
    state.found.forEach { pc -> Entry(pc.name) { onPair(pc.address) } }
    Entry(stringResource(R.string.usb_cable)) { onPair(PcAddress.CABLE) }
}

@Composable
private fun ColumnScope.ThisPc(state: LinkState, link: PcLink) {
    Explained(
        state.pcName.orEmpty(),
        stringResource(
            when {
                state.connected -> R.string.connected_explained
                state.stopped == Reason.REPLACED -> R.string.replaced_explained
                state.stopped == Reason.VERSION -> R.string.other_version_explained
                state.otherPc -> R.string.other_pc_explained
                else -> R.string.looking_explained
            },
        ),
    )
    if (state.stopped != null) Entry(stringResource(R.string.connect_again), onClick = link::connect)
    Entry(stringResource(R.string.forget), onClick = link::forgetPc)
}

@Composable
private fun RecordSwitch(recording: Recording, onRecord: (Boolean) -> Unit) = Row(
    Modifier.toggleable(value = recording is Recording.On, role = Role.Switch, onValueChange = onRecord).padding(PADDING),
    horizontalArrangement = Arrangement.spacedBy(PADDING),
    verticalAlignment = Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(SMALL_GAP)) {
        Text(stringResource(R.string.record), style = MaterialTheme.typography.bodyLarge)
        Secondary(
            when (recording) {
                Recording.Off -> stringResource(R.string.record_explained, Config.RECORDINGS_FOLDER)
                is Recording.On -> stringResource(R.string.record_on, recording.name)
                is Recording.Saved -> stringResource(R.string.record_saved, "${Config.RECORDINGS_FOLDER}/${recording.name}")
                is Recording.Failed -> stringResource(R.string.record_failed)
            },
        )
    }
    val thumb = MaterialTheme.colorScheme.onSurfaceVariant
    val colours = SwitchDefaults.colors(uncheckedThumbColor = thumb)
    Switch(checked = recording is Recording.On, onCheckedChange = null, colors = colours)
}

@Composable
private fun Explained(title: String, text: String) = Column(
    Modifier.padding(PADDING),
    verticalArrangement = Arrangement.spacedBy(SMALL_GAP),
) {
    Title(title)
    Secondary(text)
}

@Composable
private fun Entry(text: String, onClick: () -> Unit) = Text(
    text,
    Modifier.fillMaxWidth().clickable(role = Role.Button, onClick = onClick).padding(PADDING),
    style = MaterialTheme.typography.bodyLarge,
)

@Composable
internal fun Line() = HorizontalDivider(color = MaterialTheme.colorScheme.outline)

@Composable
internal fun Secondary(text: String) =
    Text(text, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)

@Composable
internal fun Card(modifier: Modifier = Modifier, content: @Composable () -> Unit) = Surface(
    modifier,
    shape = CORNERS,
    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline),
    content = content,
)

private val PANEL_WIDTH = 320.dp
