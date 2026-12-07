package io.homestream.app.ui

import java.util.Locale

object Formatters {
    fun formatFileSize(bytes: Long): String {
        if (bytes < 1024L) return "$bytes B"
        val kb = bytes / 1024.0
        if (kb < 1024.0) return String.format(Locale.US, "%.0f KB", kb)
        val mb = kb / 1024.0
        if (mb < 1024.0) return String.format(Locale.US, "%.1f MB", mb)
        val gb = mb / 1024.0
        return String.format(Locale.US, "%.2f GB", gb)
    }

    fun formatRemainingThai(remainingMs: Long): String {
        if (remainingMs <= 0L) return ""
        val totalSeconds = remainingMs / 1000L
        val hours = totalSeconds / 3600L
        val minutes = (totalSeconds % 3600L) / 60L
        return when {
            hours > 0 && minutes > 0 -> "เหลือ $hours ชม. $minutes นาที"
            hours > 0 -> "เหลือ $hours ชม."
            minutes > 0 -> "เหลือ $minutes นาที"
            else -> "เหลือ ${totalSeconds.coerceAtLeast(1)} วิ"
        }
    }

    fun progressFractionPermille(positionMs: Long, durationMs: Long): Int {
        if (durationMs <= 0L || positionMs <= 0L) return 0
        return ((positionMs.toDouble() / durationMs.toDouble()) * 1000.0)
            .toInt()
            .coerceIn(1, 1000)
    }
}
