package com.h4ndr3x.inkline.ui

import androidx.annotation.DrawableRes
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.PlainTooltip
import androidx.compose.material3.Text
import androidx.compose.material3.TooltipBox
import androidx.compose.material3.TooltipDefaults
import androidx.compose.material3.rememberTooltipState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringArrayResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.R
import com.h4ndr3x.inkline.ink.InkController
import com.h4ndr3x.inkline.ink.Possible
import com.h4ndr3x.inkline.net.LinkState
import com.h4ndr3x.inkline.net.PcLink
import com.h4ndr3x.inkline.protocol.Colour
import com.h4ndr3x.inkline.protocol.Mode
import com.h4ndr3x.inkline.protocol.SaveStep

/**
 * The tools, which open below their button on the left side of the screen.
 *
 * What the PC decides (ghost ink, the overlay, the mode and the figures) is shown as
 * the PC says it is, never as it was asked for here.
 */
@Composable
fun Toolbar(
    ink: InkController,
    link: PcLink,
    state: LinkState,
    possible: Possible,
) {
    var open by rememberSaveable { mutableStateOf(false) }
    Column(
        Modifier.padding(start = PADDING, top = GAP, bottom = GAP),
        verticalArrangement = Arrangement.spacedBy(SMALL_GAP),
    ) {
        OpenOrClose(open) { open = !open }
        AnimatedVisibility(open, enter = fadeIn(motion()), exit = fadeOut(motion())) {
            Card { Tools(ink, link, state, possible) }
        }
    }
}

@Composable
private fun OpenOrClose(open: Boolean, onClick: () -> Unit) = Card {
    val text = stringResource(if (open) R.string.close_toolbar else R.string.open_toolbar)
    Box(
        Modifier.size(CELL_WIDTH, HEAD_HEIGHT).clickable(role = Role.Button, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Icon(painterResource(if (open) R.drawable.ic_close else R.drawable.ic_open), text, Modifier.size(ICON))
    }
}

/**
 * Two columns, as wide as the space beside the target. The camera
 * looks through the screen at half its height on this side, where one cell stays empty.
 */
@Composable
private fun Tools(ink: InkController, link: PcLink, state: LinkState, possible: Possible) = Column(
    // The lines between the groups would otherwise take the whole width of the screen.
    Modifier.width(SIDE_WIDTH).verticalScroll(rememberScrollState()),
) {
    val colours = stringArrayResource(R.array.colours)
    Config.COLOURS.withIndex().chunked(COLUMNS).forEach { pair ->
        Row {
            pair.forEach { (i, colour) ->
                Choice(colours[i], state.tool.colour == colour, { link.choose(state.tool.size, colour) }) { Swatch(colour) }
            }
        }
    }
    Line()
    val sizes = stringArrayResource(R.array.sizes)
    @Composable
    fun Size(size: Int) = Choice(sizes[size], state.tool.size == size, { link.choose(size, state.tool.colour) }) {
        Box(Modifier.size(DOTS[size]).background(MaterialTheme.colorScheme.onSurface, CircleShape))
    }
    Row {
        Size(0)
        Size(1)
    }
    Row {
        Box(Modifier.size(CELL_WIDTH, CELL_HEIGHT)) // The camera.
        Size(2)
    }
    Line()
    Row {
        Action(R.string.undo, R.drawable.ic_undo, possible.undo) { ink.undo() }
        Action(R.string.redo, R.drawable.ic_redo, possible.redo) { ink.redo() }
    }
    val pc = state.pc
    Row {
        Action(R.string.clear, R.drawable.ic_clear, possible.clear) { ink.clear() }
        val free = state.connected && state.picture != SaveStep.PLEASE
        Action(R.string.save_picture, R.drawable.ic_save_picture, free, onClick = link::savePng)
    }
    Line()
    Row {
        PcSwitch(R.string.ghost, R.drawable.ic_ghost, pc != null, pc?.ghost == true, link::setGhost)
        val shown = pc?.overlayShown == true
        val eye = if (shown) R.drawable.ic_overlay else R.drawable.ic_overlay_off
        PcSwitch(R.string.overlay, eye, state.connected, shown, link::showOverlay)
    }
    Row {
        PcSwitch(R.string.board, R.drawable.ic_board, state.connected, pc?.mode == Mode.BOARD) { board ->
            link.setMode(if (board) Mode.BOARD else Mode.OVERLAY)
        }
        PcSwitch(R.string.hud, R.drawable.ic_latency, state.connected, pc?.hud == true, link::showHud)
    }
}

/** One of several, such as a colour. */
@Composable
private fun Choice(name: String, chosen: Boolean, onChoose: () -> Unit, picture: @Composable () -> Unit) = Cell(
    name,
    Modifier.selectable(chosen, role = Role.RadioButton, onClick = onChoose),
) {
    val ring = if (chosen) Modifier.border(RING, MaterialTheme.colorScheme.secondary, CORNERS) else Modifier
    Box(ring.fillMaxSize(), contentAlignment = Alignment.Center) { picture() }
}

@Composable
private fun Swatch(colour: Colour) = Box(
    Modifier.size(SWATCH).background(with(colour) { Color(red, green, blue) }, CORNERS)
        .border(1.dp, MaterialTheme.colorScheme.outlineVariant, CORNERS), // The darkest one needs it.
)

@Composable
private fun Action(name: Int, @DrawableRes icon: Int, possible: Boolean, onClick: () -> Unit) = Cell(
    stringResource(name),
    Modifier.clickable(enabled = possible, role = Role.Button, onClick = onClick),
) { ToolIcon(icon, with(MaterialTheme.colorScheme) { if (possible) onSurface else outlineVariant }) }

/** Something on the PC that is on or off. All but ghost ink can't be changed while the PC is out of reach. */
@Composable
private fun PcSwitch(
    name: Int,
    @DrawableRes icon: Int,
    possible: Boolean,
    on: Boolean,
    onChange: (Boolean) -> Unit,
) = Cell(
    stringResource(name),
    Modifier.toggleable(on, enabled = possible, role = Role.Switch, onValueChange = onChange),
) {
    val colours = MaterialTheme.colorScheme
    val lit = on && possible
    Box(
        Modifier.fillMaxSize().background(if (lit) colours.primary else Color.Transparent, CORNERS),
        contentAlignment = Alignment.Center,
    ) {
        val colour = when {
            lit -> colours.onPrimary
            possible -> colours.onSurface
            else -> colours.outlineVariant
        }
        ToolIcon(icon, colour)
    }
}

@Composable
private fun ToolIcon(@DrawableRes icon: Int, colour: Color) =
    Icon(painterResource(icon), contentDescription = null, Modifier.size(ICON), tint = colour)

/** A place in the toolbar. A long press says what it is for. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Cell(name: String, control: Modifier, content: @Composable () -> Unit) = TooltipBox(
    TooltipDefaults.rememberPlainTooltipPositionProvider(SMALL_GAP),
    tooltip = { PlainTooltip { Text(name, style = MaterialTheme.typography.labelMedium) } },
    state = rememberTooltipState(),
) {
    Box(
        Modifier.size(CELL_WIDTH, CELL_HEIGHT).then(control).semantics { contentDescription = name }.padding(EDGE),
        contentAlignment = Alignment.Center,
    ) { content() }
}

private const val COLUMNS = 2
private val CELL_WIDTH = 40.dp

/** What a 16:9 target leaves free on each side of the S24 Ultra, less [PADDING]. */
internal val SIDE_WIDTH = CELL_WIDTH * COLUMNS
private val CELL_HEIGHT = 38.dp
private val HEAD_HEIGHT = 32.dp
private val EDGE = 3.dp
private val RING = 2.dp
private val SWATCH = 20.dp
private val ICON = 20.dp

/** Thin, medium and thick, as a picture of them. */
private val DOTS: List<Dp> = listOf(4.dp, 8.dp, 14.dp)
