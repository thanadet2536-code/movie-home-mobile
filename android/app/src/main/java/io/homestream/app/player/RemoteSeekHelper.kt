package io.homestream.app.player

import kotlin.math.abs

class RemoteSeekHelper(
    private val stepMs: Long = 10_000L,
    private val windowMs: Long = 1_500L
) {
    private var accumulatedDeltaMs: Long = 0L
    private var lastDirection: Int = 0
    private var lastEventMs: Long = 0L

    fun accumulate(direction: Int, nowMs: Long): Long {
        if (direction == 0) return 0L
        val normalizedDir = if (direction > 0) 1 else -1
        if (normalizedDir != lastDirection || (nowMs - lastEventMs) > windowMs) {
            accumulatedDeltaMs = 0L
        }
        lastDirection = normalizedDir
        lastEventMs = nowMs
        accumulatedDeltaMs += normalizedDir * stepMs
        return accumulatedDeltaMs
    }

    fun reset() {
        accumulatedDeltaMs = 0L
        lastDirection = 0
        lastEventMs = 0L
    }

    companion object {
        fun formatDeltaThai(deltaMs: Long): String {
            val sign = if (deltaMs >= 0L) "+" else "-"
            val totalSeconds = (abs(deltaMs) / 1000L).coerceAtLeast(1L)
            return if (totalSeconds >= 60L) {
                val mins = totalSeconds / 60L
                val secs = totalSeconds % 60L
                "$sign$mins:${secs.toString().padStart(2, '0')}"
            } else {
                "$sign$totalSeconds วินาที"
            }
        }
    }
}
