package com.h4ndr3x.inkline.ui

import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.colorResource
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.R

/** The Artifex Works look for Compose. The colours come from `theme.xml` and nowhere else. */
@Composable
fun InklineTheme(content: @Composable () -> Unit) = MaterialTheme(
    colorScheme = darkColorScheme(
        primary = colorResource(R.color.ultramarine),
        onPrimary = colorResource(R.color.white),
        secondary = colorResource(R.color.highlight),
        background = colorResource(R.color.ink),
        onBackground = colorResource(R.color.bone),
        surface = colorResource(R.color.graphite),
        onSurface = colorResource(R.color.bone),
        onSurfaceVariant = colorResource(R.color.mist),
        outline = colorResource(R.color.iron),
        outlineVariant = colorResource(R.color.disabled),
        surfaceContainerHighest = colorResource(R.color.ink), // A switch that is off.
        inverseSurface = colorResource(R.color.graphite), // A tooltip.
        inverseOnSurface = colorResource(R.color.bone),
        error = colorResource(R.color.vermilion),
    ),
    typography = TYPE,
    shapes = Shapes(CORNERS, CORNERS, CORNERS, CORNERS, CORNERS),
    content = content,
)

internal val CORNERS = RoundedCornerShape(4.dp)
internal val GAP = 8.dp
internal val SMALL_GAP = 4.dp
internal val PADDING = 12.dp

private val EASING = CubicBezierEasing(0.2f, 0f, 0f, 1f)
internal fun <T> motion() = tween<T>(Config.MOTION_MS, easing = EASING)

@OptIn(ExperimentalTextApi::class)
private fun font(file: Int, weight: Int, width: Float? = null) = Font(
    file,
    FontWeight(weight),
    variationSettings = FontVariation.Settings(
        *listOfNotNull(FontVariation.weight(weight), width?.let(FontVariation::width)).toTypedArray(),
    ),
)

private val INTER = FontFamily(font(R.font.inter, 400), font(R.font.inter, 500), font(R.font.inter, 600))
private val MONO = FontFamily(font(R.font.jetbrains_mono, 400), font(R.font.jetbrains_mono, 500))
private val EXPANDED = FontFamily(font(R.font.archivo, 700, width = 125f))

private fun style(family: FontFamily, weight: Int, size: Int, line: Int) =
    TextStyle(fontFamily = family, fontWeight = FontWeight(weight), fontSize = size.sp, lineHeight = line.sp)

private val TYPE = Typography(
    titleMedium = style(EXPANDED, 700, 16, 20), // One for each view.
    bodyLarge = style(INTER, 500, 14, 20),
    bodySmall = style(INTER, 400, 12, 18),
    labelLarge = style(INTER, 600, 14, 20),
    labelMedium = style(INTER, 500, 12, 16),
    // Numbers: what is typed, the keys, and the figures.
    headlineSmall = style(MONO, 500, 22, 28),
    titleSmall = style(MONO, 500, 16, 20),
    labelSmall = style(MONO, 400, 11, 14),
)
