package com.oversold.screener.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

// A-share convention: green indicates price decline.
val DropGreenLight = Color(0xFF0E8A4E)
val DropGreenDark = Color(0xFF34D399)

val StreakBadgeBgLight = Color(0xFFFFF3E0)
val StreakBadgeFgLight = Color(0xFFC25E00)
val StreakBadgeBgDark = Color(0xFF3D2608)
val StreakBadgeFgDark = Color(0xFFFFB74D)

val LimitDownBadgeBgLight = Color(0xFFFFEBEE)
val LimitDownBadgeFgLight = Color(0xFFC62828)
val LimitDownBadgeBgDark = Color(0xFF421216)
val LimitDownBadgeFgDark = Color(0xFFFF8A80)

val ReviewBannerBgLight = Color(0xFFE8F0FE)
val ReviewBannerFgLight = Color(0xFF1A56DB)
val ReviewBannerBgDark = Color(0xFF172542)
val ReviewBannerFgDark = Color(0xFF93C5FD)

private val LightColors = lightColorScheme(
    primary = Color(0xFF1E3A5F),
    onPrimary = Color.White,
    secondary = Color(0xFF475569),
    background = Color(0xFFF5F7FA),
    surface = Color.White,
    surfaceVariant = Color(0xFFECEFF4),
    onBackground = Color(0xFF0F172A),
    onSurface = Color(0xFF0F172A),
    onSurfaceVariant = Color(0xFF64748B),
)

private val DarkColors = darkColorScheme(
    primary = Color(0xFF93C5FD),
    onPrimary = Color(0xFF0F172A),
    secondary = Color(0xFF94A3B8),
    background = Color(0xFF0B1120),
    surface = Color(0xFF111827),
    surfaceVariant = Color(0xFF1E293B),
    onBackground = Color(0xFFF1F5F9),
    onSurface = Color(0xFFF1F5F9),
    onSurfaceVariant = Color(0xFF94A3B8),
)

@Composable
fun OversoldScreenerTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit,
) {
    MaterialTheme(
        colorScheme = if (darkTheme) DarkColors else LightColors,
        content = content,
    )
}
