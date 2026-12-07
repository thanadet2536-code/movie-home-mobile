package io.homestream.app

import android.content.res.Configuration
import io.homestream.app.data.PreferencesStore.SubtitleSizePreset
import io.homestream.app.player.RemoteSeekHelper
import io.homestream.app.ui.TvMode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TvSupportTest {

    @Test
    fun tvModeDetection() {
        assertTrue(TvMode.isTvMode(Configuration.UI_MODE_TYPE_TELEVISION, false))
        assertTrue(TvMode.isTvMode(Configuration.UI_MODE_TYPE_NORMAL, true))
        assertFalse(TvMode.isTvMode(Configuration.UI_MODE_TYPE_NORMAL, false))
    }

    @Test
    fun subtitleSizePresetDefaultsAndParsing() {
        assertEquals(SubtitleSizePreset.NORMAL, SubtitleSizePreset.fromWire(null, isTv = false))
        assertEquals(SubtitleSizePreset.LARGE, SubtitleSizePreset.fromWire(null, isTv = true))
        assertEquals(SubtitleSizePreset.LARGE, SubtitleSizePreset.fromWire("unknown", isTv = true))
        assertEquals(SubtitleSizePreset.EXTRA_LARGE, SubtitleSizePreset.fromWire("xlarge", isTv = false))
        assertEquals(SubtitleSizePreset.SMALL, SubtitleSizePreset.fromWire("SMALL", isTv = true))

        assertTrue(
            SubtitleSizePreset.SMALL.fractionMultiplier < SubtitleSizePreset.NORMAL.fractionMultiplier
        )
        assertTrue(
            SubtitleSizePreset.NORMAL.fractionMultiplier < SubtitleSizePreset.LARGE.fractionMultiplier
        )
        assertTrue(
            SubtitleSizePreset.LARGE.fractionMultiplier < SubtitleSizePreset.EXTRA_LARGE.fractionMultiplier
        )
    }

    @Test
    fun remoteSeekAccumulatesAndResetsProperly() {
        val helper = RemoteSeekHelper(stepMs = 10_000L, windowMs = 1_500L)

        assertEquals(10_000L, helper.accumulate(+1, nowMs = 1_000L))
        assertEquals(20_000L, helper.accumulate(+1, nowMs = 1_400L))
        assertEquals(30_000L, helper.accumulate(+1, nowMs = 2_000L))

        // Direction flip resets accumulation
        assertEquals(-10_000L, helper.accumulate(-1, nowMs = 2_300L))
        assertEquals(-20_000L, helper.accumulate(-1, nowMs = 2_800L))

        // Idle past windowMs resets accumulation
        assertEquals(-10_000L, helper.accumulate(-1, nowMs = 5_000L))

        helper.reset()
        assertEquals(10_000L, helper.accumulate(+1, nowMs = 5_100L))
    }

    @Test
    fun remoteSeekFormatsThaiHudText() {
        assertEquals("+10 วินาที", RemoteSeekHelper.formatDeltaThai(10_000L))
        assertEquals("-20 วินาที", RemoteSeekHelper.formatDeltaThai(-20_000L))
        assertEquals("+1:10", RemoteSeekHelper.formatDeltaThai(70_000L))
        assertEquals("-2:00", RemoteSeekHelper.formatDeltaThai(-120_000L))
    }
}
