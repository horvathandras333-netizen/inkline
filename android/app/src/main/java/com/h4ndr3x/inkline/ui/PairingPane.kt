package com.h4ndr3x.inkline.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.key.utf16CodePoint
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.R
import com.h4ndr3x.inkline.net.Pairing
import com.h4ndr3x.inkline.net.PairingStep
import com.h4ndr3x.inkline.net.PcAddress
import com.h4ndr3x.inkline.protocol.Reason

/** Pairing, from the call to the PC until it says yes (PROTOCOL.md 11). */
@Composable
fun PairingPane(step: PairingStep, onCode: (String) -> Boolean, onCancel: () -> Unit) = when (step) {
    is PairingStep.Code -> CodePane(step.triesLeft, onCode, onCancel)
    else -> Column(
        Modifier.width(TEXT_WIDTH).padding(PADDING),
        verticalArrangement = Arrangement.spacedBy(PADDING),
    ) {
        val (title, text) = when (step) {
            PairingStep.Matches -> R.string.code_matches to R.string.code_matches_explained
            is PairingStep.Failed -> R.string.pairing_failed to why(step.why)
            else -> R.string.calling to R.string.calling_explained
        }
        Title(stringResource(title))
        Secondary(stringResource(text))
        TextButton(stringResource(if (step is PairingStep.Failed) R.string.close else R.string.cancel), onClick = onCancel)
    }
}

private fun why(reason: Reason?) = when (reason) {
    null -> R.string.no_answer
    Reason.PAIRING_CLOSED -> R.string.pairing_closed
    Reason.PAIRING_BUSY -> R.string.pairing_busy
    Reason.PAIRING_DENIED -> R.string.pairing_denied
    Reason.TOO_MANY_CODES -> R.string.too_many_codes
    Reason.VERSION -> R.string.other_version_explained
    else -> R.string.pairing_broke_off
}

@Composable
private fun CodePane(triesLeft: Int, onCode: (String) -> Boolean, onCancel: () -> Unit) {
    var code by rememberSaveable { mutableStateOf("") }
    TypingPane(
        shown = code.padEnd(Pairing.DIGITS, '\u2013').chunked(Pairing.DIGITS / 2).joinToString(" "),
        keys = DIGITS + listOf(null, '0', ERASE),
        onKey = { key ->
            code = code.with(key).take(Pairing.DIGITS)
            if (code.length == Pairing.DIGITS && !onCode(code)) code = ""
        },
    ) {
        Title(stringResource(R.string.type_code))
        Secondary(
            if (triesLeft == Config.CODE_TRIES) {
                stringResource(R.string.type_code_explained)
            } else {
                pluralStringResource(R.plurals.wrong_code, triesLeft, triesLeft)
            },
        )
        TextButton(stringResource(R.string.cancel), onClick = onCancel)
    }
}

/** An address by hand, for when the PC isn't found by itself. */
@Composable
fun AddressPane(onCancel: () -> Unit, onAddress: (PcAddress) -> Unit) {
    var typed by rememberSaveable { mutableStateOf("") }
    fun connect() = PcAddress.parse(typed)?.let(onAddress)
    TypingPane(
        shown = typed.ifEmpty { "\u2013" },
        keys = DIGITS + listOf('.', '0', ':') + listOf(null, null, ERASE),
        onKey = { key -> typed = typed.with(key).take(LONGEST_ADDRESS) },
        onEnter = { connect() },
    ) {
        Title(stringResource(R.string.type_address))
        Secondary(stringResource(R.string.type_address_explained))
        Row(horizontalArrangement = Arrangement.spacedBy(GAP)) {
            TextButton(stringResource(R.string.cancel), onClick = onCancel)
            TextButton(stringResource(R.string.connect), main = true, enabled = PcAddress.parse(typed) != null) { connect() }
        }
    }
}

/**
 * What is typed, beside a keypad of our own. Android's keyboard would cover half of
 * the screen. A real keyboard works too. [onKey] has to look up the text it changes:
 * several keys can come before the next frame, when [shown] is still the old one.
 */
@Composable
private fun TypingPane(
    shown: String,
    keys: List<Char?>,
    onKey: (Char) -> Unit,
    onEnter: () -> Unit = {},
    explained: @Composable ColumnScope.() -> Unit,
) {
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { focus.requestFocus() }
    Row(
        Modifier.focusRequester(focus)
            .onKeyEvent { event ->
                val key = if (event.key == Key.Backspace) ERASE else event.utf16CodePoint.toChar()
                when {
                    event.type != KeyEventType.KeyDown -> false
                    event.key == Key.Enter -> true.also { onEnter() }
                    key in keys -> true.also { onKey(key) }
                    else -> false
                }
            }
            .focusable()
            .padding(PADDING),
        horizontalArrangement = Arrangement.spacedBy(PADDING),
    ) {
        Column(Modifier.width(TEXT_WIDTH), verticalArrangement = Arrangement.spacedBy(PADDING)) {
            explained()
            Box(
                Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.background, CORNERS)
                    .border(1.dp, MaterialTheme.colorScheme.outline, CORNERS).padding(PADDING),
            ) {
                Text(shown, style = MaterialTheme.typography.headlineSmall)
            }
        }
        Column(verticalArrangement = Arrangement.spacedBy(KEY_GAP)) {
            keys.chunked(KEYS_IN_A_ROW).forEach { row ->
                Row(horizontalArrangement = Arrangement.spacedBy(KEY_GAP)) {
                    row.forEach { key -> if (key == null) Box(Modifier.size(KEY_WIDTH, KEY_HEIGHT)) else KeyButton(key) { onKey(key) } }
                }
            }
        }
    }
}

private fun String.with(key: Char) = if (key == ERASE) dropLast(1) else this + key

@Composable
private fun KeyButton(key: Char, onPress: () -> Unit) {
    val label = if (key == ERASE) stringResource(R.string.erase_digit) else key.toString()
    Box(
        Modifier.size(KEY_WIDTH, KEY_HEIGHT).clip(CORNERS).border(1.dp, MaterialTheme.colorScheme.outline, CORNERS)
            .clickable(role = Role.Button, onClick = onPress).semantics { contentDescription = label },
        contentAlignment = Alignment.Center,
    ) {
        Text(if (key == ERASE) "\u2190" else label, style = MaterialTheme.typography.titleSmall)
    }
}

@Composable
internal fun Title(text: String) = Text(text, style = MaterialTheme.typography.titleMedium)

@Composable
private fun TextButton(text: String, main: Boolean = false, enabled: Boolean = true, onClick: () -> Unit) {
    val colours = MaterialTheme.colorScheme
    val filled = main && enabled
    Text(
        text,
        Modifier.background(if (filled) colours.primary else colours.surface, CORNERS)
            .border(1.dp, if (filled) colours.primary else colours.outline, CORNERS)
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .padding(horizontal = PADDING, vertical = GAP),
        color = when {
            filled -> colours.onPrimary
            enabled -> colours.onSurface
            else -> colours.outlineVariant
        },
        style = MaterialTheme.typography.labelLarge,
    )
}

private const val ERASE = '\b'
private val DIGITS = ('1'..'9').toList()
private const val KEYS_IN_A_ROW = 3

/** "255.255.255.255:65535" */
private const val LONGEST_ADDRESS = 21
private val KEY_GAP = 4.dp
private val KEY_WIDTH = 56.dp
private val KEY_HEIGHT = 44.dp
private val TEXT_WIDTH = 240.dp
