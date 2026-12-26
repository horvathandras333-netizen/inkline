package com.h4ndr3x.inkline.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.R
import com.h4ndr3x.inkline.net.LinkState
import com.h4ndr3x.inkline.net.PcLink
import com.h4ndr3x.inkline.protocol.Reason
import com.h4ndr3x.inkline.protocol.SaveStep
import com.h4ndr3x.inkline.protocol.Stats
import com.h4ndr3x.inkline.record.Recording
import kotlinx.coroutines.delay

/**
 * The right side of the screen, beside the target: the connection with its latency
 *, and below it what the user should know now. The panel opens from it.
 */
@Composable
fun Status(
    link: PcLink,
    state: LinkState,
    recording: Recording,
    kept: Boolean,
    lostDrawing: Boolean,
    onRecord: (Boolean) -> Unit,
) {
    var panel by rememberSaveable { mutableStateOf(false) }
    Row(
        Modifier.padding(end = PADDING, top = GAP, bottom = GAP),
        horizontalArrangement = Arrangement.spacedBy(SMALL_GAP),
    ) {
        if (panel) ConnectionPanel(link, state, recording, onRecord)
        Column(Modifier.width(SIDE_WIDTH), verticalArrangement = Arrangement.spacedBy(SMALL_GAP)) {
            Connection(state, recording) { panel = !panel }
            if (!kept) Notice(stringResource(R.string.not_kept))
            if (lostDrawing) LostDrawing()
            Picture(state.picture, onRead = link::forgetPicture)
        }
    }
}

/** Which PC is connected and how fast it is, or why none is, and a dot while a recording runs. */
@Composable
private fun Connection(state: LinkState, recording: Recording, onClick: () -> Unit) = Card(
    Modifier.fillMaxWidth().clip(CORNERS).clickable(role = Role.Button, onClick = onClick),
) {
    Column(Modifier.padding(GAP), verticalArrangement = Arrangement.spacedBy(SMALL_GAP)) {
        if (recording is Recording.On) RecordingDot()
        Text(
            words(state),
            maxLines = NAME_LINES,
            overflow = TextOverflow.Ellipsis,
            style = MaterialTheme.typography.labelMedium,
        )
        if (state.connected) {
            Text(
                latency(state.stats, detailed = state.pc?.hud == true),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.labelSmall,
            )
        }
    }
}

@Composable
private fun words(state: LinkState): String {
    val name = state.pcName
    return when {
        state.connected && state.address?.isCable == true -> stringResource(R.string.connected_by_cable, name.orEmpty())
        state.connected -> stringResource(R.string.connected, name.orEmpty())
        state.stopped == Reason.REPLACED -> stringResource(R.string.replaced)
        state.stopped == Reason.VERSION -> stringResource(R.string.other_version)
        name != null -> stringResource(R.string.looking_for, name)
        else -> stringResource(R.string.not_connected)
    }
}

/** The PC measures it, from the pen on the phone to its screen. The HUD's switch adds the rest. */
@Composable
private fun latency(stats: Stats?, detailed: Boolean) = when {
    stats == null || stats.count == 0L -> stringResource(R.string.hud_empty)
    detailed -> with(stats) { stringResource(R.string.hud_figures, requestP50, requestP95, paintP50, paintP95) }
    else -> stringResource(R.string.latency, stats.requestP50)
}

/** What became of the picture that the PC was asked to save. */
@Composable
private fun Picture(step: SaveStep?, onRead: () -> Unit) {
    if (step == null) return
    val text = when (step) {
        SaveStep.PLEASE -> R.string.saving_picture
        SaveStep.SAVED -> R.string.picture_saved
        SaveStep.FAILED -> R.string.picture_failed
    }
    Notice(stringResource(text))
    LaunchedEffect(step) {
        if (step == SaveStep.PLEASE) return@LaunchedEffect
        delay(Config.NOTICE_MS)
        onRead()
    }
}

/** For a while after the start. */
@Composable
private fun LostDrawing() {
    var isRead by rememberSaveable { mutableStateOf(false) }
    if (isRead) return
    Notice(stringResource(R.string.lost_drawing))
    LaunchedEffect(Unit) {
        delay(Config.LOST_NOTICE_MS)
        isRead = true
    }
}

@Composable
private fun Notice(text: String) = Card(Modifier.fillMaxWidth()) {
    Text(text, Modifier.padding(GAP), style = MaterialTheme.typography.labelMedium)
}

@Composable
private fun RecordingDot() {
    val label = stringResource(R.string.recording)
    Box(
        Modifier.size(GAP).background(MaterialTheme.colorScheme.error, CircleShape)
            .semantics { contentDescription = label },
    )
}

/** A long name must not push the figures out of the screen. */
private const val NAME_LINES = 4
