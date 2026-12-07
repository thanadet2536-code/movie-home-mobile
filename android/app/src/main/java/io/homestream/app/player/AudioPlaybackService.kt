package io.homestream.app.player

import android.app.PendingIntent
import android.content.Intent
import android.net.Uri
import android.os.Handler
import android.os.Looper
import androidx.annotation.OptIn
import androidx.core.os.bundleOf
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import com.google.common.util.concurrent.ListenableFuture
import io.homestream.app.data.MediaItem as AppMediaItem
import io.homestream.app.data.PreferencesStore
import io.homestream.app.data.ServerClient
import java.util.concurrent.Executor
import java.util.concurrent.TimeUnit

@OptIn(UnstableApi::class)
class AudioPlaybackService : MediaSessionService() {

    private var player: ExoPlayer? = null
    private var mediaSession: MediaSession? = null
    private lateinit var prefs: PreferencesStore

    private val handler = Handler(Looper.getMainLooper())
    private var trackedKey: String? = null
    private var trackedPosMs: Long = 0L
    private var trackedDurMs: Long = 0L

    private val saveRunnable = object : Runnable {
        override fun run() {
            saveTrackedProgress(completed = false)
            if (player?.isPlaying == true) {
                handler.postDelayed(this, SAVE_INTERVAL_MS)
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        prefs = PreferencesStore(this)

        val audioAttributes = AudioAttributes.Builder()
            .setContentType(C.AUDIO_CONTENT_TYPE_MUSIC)
            .setUsage(C.USAGE_MEDIA)
            .build()

        val exo = ExoPlayer.Builder(this)
            .setAudioAttributes(audioAttributes, true)
            .setHandleAudioBecomingNoisy(true)
            .build()

        exo.addListener(object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) {
                handler.removeCallbacks(saveRunnable)
                if (isPlaying) {
                    updateTrackedSnapshot(exo)
                    handler.postDelayed(saveRunnable, SAVE_INTERVAL_MS)
                } else {
                    saveTrackedProgress(completed = false)
                }
            }

            override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) {
                if (reason == Player.MEDIA_ITEM_TRANSITION_REASON_AUTO) {
                    val prevKey = trackedKey
                    if (!prevKey.isNullOrBlank()) {
                        prefs.clearProgress(prevKey)
                    }
                } else {
                    saveTrackedProgress(completed = false)
                }
                updateTrackedSnapshot(exo)
            }

            override fun onPlaybackStateChanged(playbackState: Int) {
                if (playbackState == Player.STATE_ENDED) {
                    val key = currentItemKey(exo) ?: trackedKey
                    if (!key.isNullOrBlank()) {
                        prefs.clearProgress(key)
                    }
                    handler.removeCallbacks(saveRunnable)
                } else if (playbackState == Player.STATE_READY) {
                    updateTrackedSnapshot(exo)
                }
            }
        })

        val openPlayerIntent = Intent(this, PlayerActivity::class.java).apply {
            putExtra(PlayerActivity.EXTRA_ATTACH_AUDIO_SESSION, true)
            addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
        }
        val sessionPendingIntent = PendingIntent.getActivity(
            this,
            1001,
            openPlayerIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        player = exo
        mediaSession = MediaSession.Builder(this, exo)
            .setSessionActivity(sessionPendingIntent)
            .setCallback(SessionCallback())
            .build()
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? {
        return mediaSession
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        saveTrackedProgress(completed = false)
        val p = player
        if (p == null || !p.playWhenReady || p.mediaItemCount == 0) {
            stopSelf()
        }
    }

    override fun onDestroy() {
        handler.removeCallbacks(saveRunnable)
        saveTrackedProgress(completed = false)
        mediaSession?.run {
            player.release()
            release()
            mediaSession = null
        }
        player = null
        super.onDestroy()
    }

    private fun currentItemKey(exo: ExoPlayer): String? {
        val current = exo.currentMediaItem ?: return null
        val extraId = current.mediaMetadata.extras?.getString(EXTRA_ITEM_KEY)
        return extraId?.takeIf { it.isNotBlank() } ?: current.mediaId.takeIf { it.isNotBlank() }
    }

    private fun updateTrackedSnapshot(exo: ExoPlayer) {
        val key = currentItemKey(exo)
        trackedKey = key
        trackedPosMs = exo.currentPosition.coerceAtLeast(0L)
        val dur = exo.duration
        trackedDurMs = if (dur != C.TIME_UNSET && dur > 0L) dur else 0L
    }

    private fun saveTrackedProgress(completed: Boolean) {
        val exo = player ?: return
        val key = currentItemKey(exo) ?: trackedKey ?: return
        if (completed) {
            prefs.clearProgress(key)
            return
        }
        val currentKey = currentItemKey(exo)
        if (currentKey == key) {
            val pos = exo.currentPosition.coerceAtLeast(0L)
            val dur = exo.duration.let { if (it != C.TIME_UNSET && it > 0L) it else 0L }
            trackedPosMs = pos
            trackedDurMs = dur
            prefs.saveProgress(key, pos, dur)
        } else {
            prefs.saveProgress(key, trackedPosMs, trackedDurMs)
        }
    }

    private inner class SessionCallback : MediaSession.Callback {
        override fun onAddMediaItems(
            mediaSession: MediaSession,
            controller: MediaSession.ControllerInfo,
            mediaItems: MutableList<MediaItem>
        ): ListenableFuture<MutableList<MediaItem>> {
            val resolved = mediaItems.map { item ->
                val uri = item.localConfiguration?.uri ?: item.requestMetadata.mediaUri
                if (uri != null) {
                    item.buildUpon().setUri(uri).build()
                } else {
                    item
                }
            }.toMutableList()
            return ImmediateFuture(resolved)
        }
    }

    private class ImmediateFuture<V>(private val value: V) : ListenableFuture<V> {
        override fun addListener(listener: Runnable, executor: Executor) {
            executor.execute(listener)
        }

        override fun cancel(mayInterruptIfRunning: Boolean): Boolean = false
        override fun isCancelled(): Boolean = false
        override fun isDone(): Boolean = true
        override fun get(): V = value
        override fun get(timeout: Long, unit: TimeUnit): V = value
    }

    companion object {
        private const val SAVE_INTERVAL_MS = 3000L
        const val EXTRA_ITEM_KEY = "item_key"

        fun buildAudioMediaItem(serverUrl: String, item: AppMediaItem): MediaItem {
            val streamUri = Uri.parse(ServerClient.buildStreamUrl(serverUrl, item.path, transcode = false))
            val folderLabel = item.folder.takeIf { it.isNotBlank() && it != "." } ?: "HomeStream"
            val extras = bundleOf(
                EXTRA_ITEM_KEY to item.progressKey
            )
            val metadata = MediaMetadata.Builder()
                .setTitle(item.title)
                .setArtist(folderLabel)
                .setExtras(extras)
                .build()

            return MediaItem.Builder()
                .setMediaId(item.progressKey)
                .setUri(streamUri)
                .setRequestMetadata(
                    MediaItem.RequestMetadata.Builder()
                        .setMediaUri(streamUri)
                        .build()
                )
                .setMediaMetadata(metadata)
                .build()
        }
    }
}
