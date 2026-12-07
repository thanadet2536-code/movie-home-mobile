package io.homestream.app.ui

import android.app.UiModeManager
import android.content.Context
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.view.View

object TvMode {
    fun isTvMode(uiModeType: Int, hasLeanbackFeature: Boolean): Boolean {
        return uiModeType == Configuration.UI_MODE_TYPE_TELEVISION || hasLeanbackFeature
    }

    fun isTv(context: Context): Boolean {
        val uiModeManager = context.getSystemService(Context.UI_MODE_SERVICE) as? UiModeManager
        val uiModeType = uiModeManager?.currentModeType
            ?: context.resources.configuration.uiMode and Configuration.UI_MODE_TYPE_MASK
        val hasLeanback = context.packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK)
        return isTvMode(uiModeType, hasLeanback)
    }

    fun applyFocusScale(
        view: View,
        focusedScale: Float = 1.03f,
        focusedElevationPx: Float = 10f
    ) {
        view.setOnFocusChangeListener { v, hasFocus ->
            val targetScale = if (hasFocus) focusedScale else 1.0f
            v.animate()
                .scaleX(targetScale)
                .scaleY(targetScale)
                .setDuration(120L)
                .start()
            v.elevation = if (hasFocus) focusedElevationPx else 0f
        }
    }
}
