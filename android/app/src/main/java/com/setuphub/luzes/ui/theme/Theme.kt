package com.setuphub.luzes.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

object SetupHubColors {
    val Background = Color(0xFF0F0F12)
    val Card = Color(0xFF18181D)
    val CardElevated = Color(0xFF202027)
    val Muted = Color(0xFF23232B)
    val Border = Color(0x1CFFFFFF)
    val BorderStrong = Color(0x33FFFFFF)

    val TextPrimary = Color(0xFFF4F4F5)
    val TextSecondary = Color(0xFFA1A1AA)
    val TextTertiary = Color(0xFF71717A)

    val AccentBlue = Color(0xFF3291FF)
    val AccentBlueSoft = Color(0x263291FF)
    val AccentGreen = Color(0xFF34D399)
    val AccentGreenSoft = Color(0x2434D399)
    val AccentAmber = Color(0xFFF59E0B)
    val AccentAmberSoft = Color(0x26F59E0B)
    val AccentPurple = Color(0xFFA855F7)
    val AccentPurpleSoft = Color(0x26A855F7)
    val DangerRed = Color(0xFFEF4444)
    val DangerRedSoft = Color(0x29EF4444)
    val DangerRedText = Color(0xFFFECACA)
}

private val SetupHubDarkScheme = darkColorScheme(
    primary = SetupHubColors.AccentBlue,
    onPrimary = Color.White,
    primaryContainer = SetupHubColors.AccentBlueSoft,
    onPrimaryContainer = SetupHubColors.TextPrimary,
    secondary = SetupHubColors.AccentGreen,
    onSecondary = Color(0xFF052E16),
    tertiary = SetupHubColors.AccentAmber,
    onTertiary = Color(0xFF271700),
    background = SetupHubColors.Background,
    onBackground = SetupHubColors.TextPrimary,
    surface = SetupHubColors.Card,
    onSurface = SetupHubColors.TextPrimary,
    surfaceVariant = SetupHubColors.Muted,
    onSurfaceVariant = SetupHubColors.TextSecondary,
    outline = SetupHubColors.BorderStrong,
    outlineVariant = SetupHubColors.Border,
    error = SetupHubColors.DangerRed,
    onError = Color.White,
)

private val SetupHubTypography = Typography(
    titleLarge = TextStyle(
        fontWeight = FontWeight.Bold,
        fontSize = 20.sp,
        letterSpacing = (-0.4).sp,
    ),
    titleMedium = TextStyle(
        fontWeight = FontWeight.SemiBold,
        fontSize = 16.sp,
        letterSpacing = (-0.2).sp,
    ),
    titleSmall = TextStyle(
        fontWeight = FontWeight.SemiBold,
        fontSize = 14.sp,
    ),
    bodyMedium = TextStyle(
        fontWeight = FontWeight.Normal,
        fontSize = 14.sp,
    ),
    bodySmall = TextStyle(
        fontWeight = FontWeight.Normal,
        fontSize = 12.sp,
    ),
    labelMedium = TextStyle(
        fontWeight = FontWeight.SemiBold,
        fontSize = 12.sp,
        letterSpacing = 0.4.sp,
    ),
)

@Composable
fun SetupHubTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = SetupHubDarkScheme,
        typography = SetupHubTypography,
        content = content,
    )
}

fun parseAccentColor(hex: String?, fallback: Color = SetupHubColors.AccentBlue): Color {
    val cleaned = hex?.trim()?.removePrefix("#") ?: return fallback
    if (cleaned.length != 6) return fallback
    return runCatching {
        Color(android.graphics.Color.parseColor("#$cleaned"))
    }.getOrDefault(fallback)
}
