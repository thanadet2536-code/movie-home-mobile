package io.homestream.app.data

import android.content.Context
import org.json.JSONObject

class PreferencesStore(context: Context) {
    private val appContext = context.applicationContext
    private val prefs = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    private val progressPrefs = appContext.getSharedPreferences(PROGRESS_PREFS_NAME, Context.MODE_PRIVATE)

    fun getServerUrl(): String? = prefs.getString(KEY_SERVER_URL, null)

    fun setServerUrl(url: String?) {
        prefs.edit().putString(KEY_SERVER_URL, url).apply()
    }

    fun getServerName(): String? = prefs.getString(KEY_SERVER_NAME, null)

    fun setServerName(name: String?) {
        prefs.edit().putString(KEY_SERVER_NAME, name).apply()
    }

    fun getServerFfmpeg(): Boolean = prefs.getBoolean(KEY_SERVER_FFMPEG, false)

    fun setServerFfmpeg(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_SERVER_FFMPEG, enabled).apply()
    }

    fun getLastUpdateCheckMs(): Long = prefs.getLong(KEY_LAST_UPDATE_CHECK, 0L)

    fun setLastUpdateCheckMs(timestampMs: Long) {
        prefs.edit().putLong(KEY_LAST_UPDATE_CHECK, timestampMs).apply()
    }

    fun getCachedRelease(): ReleaseInfo? {
        val raw = prefs.getString(KEY_CACHED_RELEASE, null) ?: return null
        return try {
            ReleaseInfo.fromJson(JSONObject(raw))
        } catch (_: Exception) {
            null
        }
    }

    fun saveCachedRelease(release: ReleaseInfo?) {
        val editor = prefs.edit()
        if (release == null) {
            editor.remove(KEY_CACHED_RELEASE)
        } else {
            editor.putString(KEY_CACHED_RELEASE, release.toJson().toString())
        }
        editor.apply()
    }

    fun getDismissedUpdateTag(): String? = prefs.getString(KEY_DISMISSED_UPDATE_TAG, null)

    fun setDismissedUpdateTag(tag: String?) {
        prefs.edit().putString(KEY_DISMISSED_UPDATE_TAG, tag).apply()
    }

    fun saveProgress(key: String, positionMs: Long, durationMs: Long) {
        if (key.isBlank()) return
        if (shouldClearAsFinished(positionMs, durationMs)) {
            progressPrefs.edit().remove(key).apply()
            return
        }
        if (positionMs <= MIN_RESUME_MS) {
            progressPrefs.edit().remove(key).apply()
            return
        }
        val payload = JSONObject().apply {
            put("p", positionMs)
            put("d", durationMs.coerceAtLeast(0L))
            put("t", System.currentTimeMillis())
        }.toString()
        progressPrefs.edit().putString(key, payload).apply()
    }

    fun clearProgress(key: String) {
        if (key.isBlank()) return
        progressPrefs.edit().remove(key).apply()
    }

    fun getProgress(key: String): PlaybackProgress? {
        if (key.isBlank()) return null
        val raw = progressPrefs.getString(key, null) ?: return null
        return parseProgressEntry(key, raw)
    }

    fun getResumePosition(key: String): Long {
        val progress = getProgress(key) ?: return 0L
        return if (isResumable(progress.positionMs, progress.durationMs)) {
            progress.positionMs
        } else {
            0L
        }
    }

    fun getAllProgress(): Map<String, PlaybackProgress> {
        val all = progressPrefs.all
        if (all.isEmpty()) return emptyMap()
        val map = HashMap<String, PlaybackProgress>(all.size)
        for ((key, value) in all) {
            val raw = value as? String ?: continue
            val parsed = parseProgressEntry(key, raw) ?: continue
            map[key] = parsed
        }
        return map
    }

    fun getSubtitleSizePreset(isTv: Boolean): SubtitleSizePreset {
        val raw = prefs.getString(KEY_SUBTITLE_SIZE, null)
        return SubtitleSizePreset.fromWire(raw, isTv)
    }

    fun setSubtitleSizePreset(preset: SubtitleSizePreset) {
        prefs.edit().putString(KEY_SUBTITLE_SIZE, preset.wireName).apply()
    }

    private fun parseProgressEntry(key: String, raw: String): PlaybackProgress? {
        return try {
            val obj = JSONObject(raw)
            PlaybackProgress(
                key = key,
                positionMs = obj.optLong("p", 0L),
                durationMs = obj.optLong("d", 0L),
                updatedAt = obj.optLong("t", 0L)
            )
        } catch (_: Exception) {
            null
        }
    }

    enum class SubtitleSizePreset(val wireName: String, val fractionMultiplier: Float) {
        SMALL("small", 0.85f),
        NORMAL("normal", 1.10f),
        LARGE("large", 1.35f),
        EXTRA_LARGE("xlarge", 1.65f);

        companion object {
            fun fromWire(value: String?, isTv: Boolean): SubtitleSizePreset {
                val found = values().firstOrNull { it.wireName.equals(value, ignoreCase = true) }
                return found ?: if (isTv) LARGE else NORMAL
            }
        }
    }

    companion object {
        private const val PREFS_NAME = "homestream_prefs"
        private const val PROGRESS_PREFS_NAME = "homestream_progress"

        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_SERVER_NAME = "server_name"
        private const val KEY_SERVER_FFMPEG = "server_ffmpeg"
        private const val KEY_LAST_UPDATE_CHECK = "last_update_check_ms"
        private const val KEY_CACHED_RELEASE = "cached_release_json"
        private const val KEY_DISMISSED_UPDATE_TAG = "dismissed_update_tag"
        private const val KEY_SUBTITLE_SIZE = "subtitle_size_preset"

        const val MIN_RESUME_MS = 5_000L
        const val END_MARGIN_MS = 10_000L
        const val FINISHED_RATIO = 0.95

        fun shouldClearAsFinished(positionMs: Long, durationMs: Long): Boolean {
            if (durationMs <= 0L) return false
            return positionMs.toDouble() / durationMs.toDouble() > FINISHED_RATIO
        }

        fun isResumable(positionMs: Long, durationMs: Long): Boolean {
            if (positionMs <= MIN_RESUME_MS) return false
            if (durationMs <= 0L) return true
            if (positionMs.toDouble() / durationMs.toDouble() > FINISHED_RATIO) return false
            return durationMs <= END_MARGIN_MS || positionMs < durationMs - END_MARGIN_MS
        }
    }
}
