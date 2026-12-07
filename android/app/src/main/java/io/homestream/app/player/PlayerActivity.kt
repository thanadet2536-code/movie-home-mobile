package io.homestream.app.player

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Typeface
import android.media.AudioManager
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.view.GestureDetector
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.TextView
import android.widget.Toast
import androidx.annotation.OptIn
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.trackselection.DefaultTrackSelector
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.SubtitleView
import com.google.android.material.button.MaterialButton
import com.google.android.material.chip.Chip
import com.google.android.material.chip.ChipGroup
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.common.util.concurrent.ListenableFuture
import io.homestream.app.R
import io.homestream.app.data.MediaItem as AppMediaItem
import io.homestream.app.data.MediaKind
import io.homestream.app.data.MediaLibraryCache
import io.homestream.app.data.PreferencesStore
import io.homestream.app.data.PreferencesStore.SubtitleSizePreset
import io.homestream.app.data.ServerClient
import io.homestream.app.databinding.ActivityPlayerBinding
import io.homestream.app.ui.TvMode
import org.json.JSONObject
import kotlin.math.abs
import kotlin.math.roundToInt

@OptIn(UnstableApi::class)
class PlayerActivity : AppCompatActivity() {

    private lateinit var binding: ActivityPlayerBinding
    private lateinit var prefs: PreferencesStore
    private lateinit var audioManager: AudioManager

    private var isTv = false
    private var isAudioMode = false
    private var attachExistingAudio = false

    private var serverUrl: String = ""
    private var ffmpegEnabled: Boolean = false
    private var videoQueue: List<AppMediaItem> = emptyList()
    private var audioQueue: List<AppMediaItem> = emptyList()
    private var queueIndex: Int = 0
    private var hasRetriedWithTranscode = false
    private var isUsingTranscode = false

    private var videoPlayer: ExoPlayer? = null
    private var trackSelector: DefaultTrackSelector? = null
    private var controllerFuture: ListenableFuture<MediaController>? = null
    private var audioController: MediaController? = null

    private var activePlayer: Player? = null

    // Custom controller views inside vlc_player_controls.xml
    private var btnBack: ImageButton? = null
    private var tvPlayerTitle: TextView? = null
    private var btnLock: ImageButton? = null
    private var btnRotate: ImageButton? = null
    private var btnResize: ImageButton? = null
    private var btnSkipBack: ImageButton? = null
    private var btnPlayPause: ImageButton? = null
    private var btnSkipFwd: ImageButton? = null
    private var btnPrev: ImageButton? = null
    private var btnNext: ImageButton? = null
    private var tvResizeBadge: TextView? = null
    private var btnTracksSpeed: View? = null

    private var isLocked = false
    private var currentResizeIndex = 0
    private var currentSpeed = 1.0f

    private val remoteSeekHelper = RemoteSeekHelper()
    private var centerLongPressTriggered = false

    private val resizeModes = listOf(
        AspectRatioFrameLayout.RESIZE_MODE_FIT to R.string.resize_fit,
        AspectRatioFrameLayout.RESIZE_MODE_FILL to R.string.resize_fill,
        AspectRatioFrameLayout.RESIZE_MODE_ZOOM to R.string.resize_zoom
    )

    private val handler = Handler(Looper.getMainLooper())
    private val hideHudRunnable = Runnable { binding.tvGestureHud.visibility = View.GONE }
    private val hideUnlockRunnable = Runnable { binding.btnUnlockOverlay.visibility = View.GONE }

    private val progressSaverRunnable = object : Runnable {
        override fun run() {
            saveCurrentVideoProgress()
            if (videoPlayer?.isPlaying == true) {
                handler.postDelayed(this, SAVE_INTERVAL_MS)
            }
        }
    }

    private var gestureVolumeAccumulator = 0f
    private var gestureStartBrightness = -1f
    private lateinit var gestureDetector: GestureDetector

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityPlayerBinding.inflate(layoutInflater)
        setContentView(binding.root)

        isTv = TvMode.isTv(this)
        prefs = PreferencesStore(this)
        audioManager = getSystemService(Context.AUDIO_SERVICE) as AudioManager

        setupFullscreen()
        bindControllerViews()
        setupSubtitleStyle()
        setupGestures()
        setupErrorButtons()

        parseLaunchIntent(intent)
        startPlaybackForCurrentMode()
    }

    override fun onStart() {
        super.onStart()
        if (!isAudioMode && videoPlayer == null && videoQueue.isNotEmpty()) {
            pauseAnyBackgroundAudio()
            setupVideoMode()
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        saveCurrentVideoProgress()
        releaseVideoPlayer()
        releaseAudioController()
        remoteSeekHelper.reset()

        parseLaunchIntent(intent)
        startPlaybackForCurrentMode()
    }

    private fun startPlaybackForCurrentMode() {
        if (isAudioMode) {
            setupAudioSessionMode()
        } else {
            pauseAnyBackgroundAudio()
            setupVideoMode()
        }
    }

    private fun setupFullscreen() {
        WindowCompat.setDecorFitsSystemWindows(window, false)
        val insetsController = WindowInsetsControllerCompat(window, binding.root)
        insetsController.systemBarsBehavior =
            WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        insetsController.hide(WindowInsetsCompat.Type.systemBars())
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) {
            WindowInsetsControllerCompat(window, binding.root)
                .hide(WindowInsetsCompat.Type.systemBars())
        }
    }

    private fun bindControllerViews() {
        val pv = binding.playerView
        btnBack = pv.findViewById(R.id.btnBack)
        tvPlayerTitle = pv.findViewById(R.id.tvPlayerTitle)
        btnLock = pv.findViewById(R.id.btnLock)
        btnRotate = pv.findViewById(R.id.btnRotate)
        btnResize = pv.findViewById(R.id.btnResize)
        btnSkipBack = pv.findViewById(R.id.btnSkipBack)
        btnPlayPause = pv.findViewById(R.id.btnPlayPause)
        btnSkipFwd = pv.findViewById(R.id.btnSkipFwd)
        btnPrev = pv.findViewById(R.id.btnPrev)
        btnNext = pv.findViewById(R.id.btnNext)
        tvResizeBadge = pv.findViewById(R.id.tvResizeBadge)
        btnTracksSpeed = pv.findViewById(R.id.btnTracksSpeed)

        if (isTv) {
            btnLock?.visibility = View.GONE
            btnRotate?.visibility = View.GONE
            btnBack?.nextFocusRightId = R.id.btnResize
            btnResize?.nextFocusLeftId = R.id.btnBack
        }

        btnBack?.setOnClickListener { finish() }
        btnLock?.setOnClickListener { setControlsLocked(true) }
        binding.btnUnlockOverlay.setOnClickListener { setControlsLocked(false) }

        btnRotate?.setOnClickListener { toggleOrientation() }
        btnResize?.setOnClickListener { cycleResizeMode() }
        btnSkipBack?.setOnClickListener { seekBy(-10_000L) }
        btnSkipFwd?.setOnClickListener { seekBy(10_000L) }

        btnPlayPause?.setOnClickListener {
            togglePlayPauseWithHud(showHudPill = false)
        }

        btnPrev?.setOnClickListener { playPreviousItem() }
        btnNext?.setOnClickListener { playNextItem(autoAdvance = false) }
        btnTracksSpeed?.setOnClickListener { showTracksAndSpeedDialog() }

        updateResizeUi()
    }

    private fun setupSubtitleStyle() {
        val subtitleView = binding.playerView.subtitleView ?: return
        subtitleView.setStyle(
            CaptionStyleCompat(
                Color.WHITE,
                Color.argb(185, 0, 0, 0),
                Color.TRANSPARENT,
                CaptionStyleCompat.EDGE_TYPE_OUTLINE,
                Color.BLACK,
                Typeface.DEFAULT_BOLD
            )
        )
        subtitleView.setApplyEmbeddedStyles(false)
        applySubtitleSize(prefs.getSubtitleSizePreset(isTv))
    }

    private fun applySubtitleSize(preset: SubtitleSizePreset) {
        val subtitleView = binding.playerView.subtitleView ?: return
        subtitleView.setFractionalTextSize(
            SubtitleView.DEFAULT_TEXT_SIZE_FRACTION * preset.fractionMultiplier
        )
    }

    private fun setupGestures() {
        gestureDetector = GestureDetector(
            this,
            object : GestureDetector.SimpleOnGestureListener() {
                override fun onDown(e: MotionEvent): Boolean = true

                override fun onSingleTapConfirmed(e: MotionEvent): Boolean {
                    if (isLocked) {
                        toggleUnlockPill()
                        return true
                    }
                    if (binding.playerView.isControllerFullyVisible) {
                        binding.playerView.hideController()
                    } else {
                        binding.playerView.showController()
                    }
                    return true
                }

                override fun onDoubleTap(e: MotionEvent): Boolean {
                    if (isLocked || activePlayer == null) return true
                    val halfWidth = binding.playerView.width / 2f
                    if (e.x < halfWidth) {
                        seekBy(-10_000L)
                        showHud(getString(R.string.hud_seek_back))
                    } else {
                        seekBy(10_000L)
                        showHud(getString(R.string.hud_seek_fwd))
                    }
                    return true
                }

                override fun onScroll(
                    e1: MotionEvent?,
                    e2: MotionEvent,
                    distanceX: Float,
                    distanceY: Float
                ): Boolean {
                    if (isLocked || isAudioMode || e1 == null) return false
                    val viewHeight = binding.playerView.height.toFloat()
                    val viewWidth = binding.playerView.width.toFloat()
                    if (viewHeight <= 0f || viewWidth <= 0f) return false

                    // Ignore system gesture edges
                    if (e1.y < viewHeight * 0.12f || e1.y > viewHeight * 0.88f) return false
                    if (abs(distanceY) <= abs(distanceX)) return false

                    val deltaFraction = distanceY / (viewHeight * 0.7f)
                    if (e1.x < viewWidth / 2f) {
                        adjustBrightness(deltaFraction)
                    } else {
                        adjustVolume(deltaFraction)
                    }
                    return true
                }
            }
        )

        binding.playerView.setOnTouchListener { _, event ->
            gestureDetector.onTouchEvent(event)
            if (event.actionMasked == MotionEvent.ACTION_UP ||
                event.actionMasked == MotionEvent.ACTION_CANCEL
            ) {
                gestureStartBrightness = -1f
                gestureVolumeAccumulator = 0f
                handler.removeCallbacks(hideHudRunnable)
                handler.postDelayed(hideHudRunnable, 800L)
            }
            true
        }
    }

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        if (binding.layoutPlayerError.visibility == View.VISIBLE) {
            return super.dispatchKeyEvent(event)
        }

        val keyCode = event.keyCode
        val action = event.action

        // Hardware media keys work in both audio and video modes
        when (keyCode) {
            KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE -> {
                if (action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
                    togglePlayPauseWithHud(showHudPill = true)
                }
                return true
            }
            KeyEvent.KEYCODE_MEDIA_PLAY -> {
                if (action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
                    activePlayer?.let { p ->
                        if (p.playbackState == Player.STATE_ENDED) p.seekTo(0L)
                        p.play()
                        updatePlayPauseIcon()
                        showHud(getString(R.string.hud_play))
                    }
                }
                return true
            }
            KeyEvent.KEYCODE_MEDIA_PAUSE -> {
                if (action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
                    activePlayer?.pause()
                    updatePlayPauseIcon()
                    showHud(getString(R.string.hud_pause))
                }
                return true
            }
            KeyEvent.KEYCODE_MEDIA_FAST_FORWARD -> {
                if (action == KeyEvent.ACTION_DOWN) performRemoteSeek(+1)
                return true
            }
            KeyEvent.KEYCODE_MEDIA_REWIND -> {
                if (action == KeyEvent.ACTION_DOWN) performRemoteSeek(-1)
                return true
            }
            KeyEvent.KEYCODE_MEDIA_NEXT -> {
                if (action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
                    playNextItem(autoAdvance = false)
                }
                return true
            }
            KeyEvent.KEYCODE_MEDIA_PREVIOUS -> {
                if (action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
                    playPreviousItem()
                }
                return true
            }
            KeyEvent.KEYCODE_MENU, KeyEvent.KEYCODE_CAPTIONS -> {
                if (action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
                    showTracksAndSpeedDialog()
                }
                return true
            }
            KeyEvent.KEYCODE_INFO -> {
                if (action == KeyEvent.ACTION_DOWN && event.repeatCount == 0 && !isLocked) {
                    if (binding.playerView.isControllerFullyVisible) {
                        binding.playerView.hideController()
                    } else {
                        binding.playerView.showController()
                        btnPlayPause?.requestFocus()
                    }
                }
                return true
            }
        }

        if (!isAudioMode && !isLocked) {
            if (!binding.playerView.isControllerFullyVisible) {
                when (keyCode) {
                    KeyEvent.KEYCODE_DPAD_LEFT -> {
                        if (action == KeyEvent.ACTION_DOWN) performRemoteSeek(-1)
                        return true
                    }
                    KeyEvent.KEYCODE_DPAD_RIGHT -> {
                        if (action == KeyEvent.ACTION_DOWN) performRemoteSeek(+1)
                        return true
                    }
                    KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN -> {
                        if (action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
                            binding.playerView.showController()
                            btnPlayPause?.requestFocus()
                        }
                        return true
                    }
                    KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER -> {
                        if (action == KeyEvent.ACTION_DOWN) {
                            if (event.repeatCount == 0) {
                                centerLongPressTriggered = false
                            } else if (!centerLongPressTriggered) {
                                centerLongPressTriggered = true
                                showTracksAndSpeedDialog()
                            }
                        } else if (action == KeyEvent.ACTION_UP) {
                            if (!centerLongPressTriggered) {
                                togglePlayPauseWithHud(showHudPill = true)
                            }
                            centerLongPressTriggered = false
                        }
                        return true
                    }
                }
            } else {
                when (keyCode) {
                    KeyEvent.KEYCODE_BACK -> {
                        if (action == KeyEvent.ACTION_UP) {
                            binding.playerView.hideController()
                        }
                        return true
                    }
                    KeyEvent.KEYCODE_DPAD_LEFT,
                    KeyEvent.KEYCODE_DPAD_RIGHT,
                    KeyEvent.KEYCODE_DPAD_UP,
                    KeyEvent.KEYCODE_DPAD_DOWN,
                    KeyEvent.KEYCODE_DPAD_CENTER,
                    KeyEvent.KEYCODE_ENTER -> {
                        if (action == KeyEvent.ACTION_DOWN) {
                            binding.playerView.showController()
                        }
                    }
                }
            }
        }

        return super.dispatchKeyEvent(event)
    }

    private fun performRemoteSeek(direction: Int) {
        if (activePlayer == null) return
        val delta = if (direction >= 0) 10_000L else -10_000L
        seekBy(delta)
        val totalDelta = remoteSeekHelper.accumulate(direction, SystemClock.elapsedRealtime())
        showHud(RemoteSeekHelper.formatDeltaThai(totalDelta))
    }

    private fun togglePlayPauseWithHud(showHudPill: Boolean) {
        val p = activePlayer ?: return
        if (p.isPlaying) {
            p.pause()
            if (showHudPill) showHud(getString(R.string.hud_pause))
        } else {
            if (p.playbackState == Player.STATE_ENDED) {
                p.seekTo(0L)
            }
            p.play()
            if (showHudPill) showHud(getString(R.string.hud_play))
        }
        updatePlayPauseIcon()
    }

    private fun adjustBrightness(deltaFraction: Float) {
        val attrs = window.attributes
        if (gestureStartBrightness < 0f) {
            gestureStartBrightness = if (attrs.screenBrightness >= 0f) {
                attrs.screenBrightness
            } else {
                val sys = try {
                    Settings.System.getInt(contentResolver, Settings.System.SCREEN_BRIGHTNESS)
                } catch (_: Exception) {
                    128
                }
                (sys / 255f).coerceIn(0.05f, 1.0f)
            }
        }
        gestureStartBrightness = (gestureStartBrightness + deltaFraction).coerceIn(0.01f, 1.0f)
        attrs.screenBrightness = gestureStartBrightness
        window.attributes = attrs
        val pct = (gestureStartBrightness * 100f).roundToInt().coerceIn(1, 100)
        showHud(getString(R.string.hud_brightness_fmt, pct), autoHide = false)
    }

    private fun adjustVolume(deltaFraction: Float) {
        val maxVol = audioManager.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)
        val currentVol = audioManager.getStreamVolume(AudioManager.STREAM_MUSIC)
        gestureVolumeAccumulator += deltaFraction * maxVol
        val step = gestureVolumeAccumulator.toInt()
        if (step != 0) {
            gestureVolumeAccumulator -= step
            val nextVol = (currentVol + step).coerceIn(0, maxVol)
            audioManager.setStreamVolume(AudioManager.STREAM_MUSIC, nextVol, 0)
            val pct = ((nextVol.toFloat() / maxVol) * 100f).roundToInt()
            showHud(getString(R.string.hud_volume_fmt, pct), autoHide = false)
        } else {
            val pct = ((currentVol.toFloat() / maxVol) * 100f).roundToInt()
            showHud(getString(R.string.hud_volume_fmt, pct), autoHide = false)
        }
    }

    private fun showHud(text: String, autoHide: Boolean = true) {
        handler.removeCallbacks(hideHudRunnable)
        binding.tvGestureHud.text = text
        binding.tvGestureHud.visibility = View.VISIBLE
        if (autoHide) {
            handler.postDelayed(hideHudRunnable, 950L)
        }
    }

    private fun setControlsLocked(locked: Boolean) {
        isLocked = locked
        if (locked) {
            binding.playerView.hideController()
            binding.playerView.useController = false
            toggleUnlockPill()
        } else {
            handler.removeCallbacks(hideUnlockRunnable)
            binding.btnUnlockOverlay.visibility = View.GONE
            binding.playerView.useController = true
            binding.playerView.showController()
        }
    }

    private fun toggleUnlockPill() {
        handler.removeCallbacks(hideUnlockRunnable)
        if (binding.btnUnlockOverlay.visibility == View.VISIBLE) {
            binding.btnUnlockOverlay.visibility = View.GONE
        } else {
            binding.btnUnlockOverlay.visibility = View.VISIBLE
            handler.postDelayed(hideUnlockRunnable, 3000L)
        }
    }

    private fun toggleOrientation() {
        val isLandscape = resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE
        requestedOrientation = if (isLandscape) {
            ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT
        } else {
            ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        }
    }

    private fun cycleResizeMode() {
        currentResizeIndex = (currentResizeIndex + 1) % resizeModes.size
        updateResizeUi()
    }

    private fun updateResizeUi() {
        val (mode, labelRes) = resizeModes[currentResizeIndex]
        binding.playerView.resizeMode = mode
        tvResizeBadge?.setText(labelRes)
    }

    private fun showPlayerError(detail: String) {
        binding.tvPlayerErrorDetail.text = detail
        binding.btnErrorTranscode.visibility =
            if (!isAudioMode && ffmpegEnabled && !isUsingTranscode) View.VISIBLE else View.GONE
        binding.layoutPlayerError.visibility = View.VISIBLE
        if (isTv) {
            binding.btnErrorRetry.requestFocus()
        }
    }

    private fun setupErrorButtons() {
        binding.btnErrorClose.setOnClickListener { finish() }
        binding.btnErrorRetry.setOnClickListener {
            binding.layoutPlayerError.visibility = View.GONE
            if (isAudioMode) {
                audioController?.let {
                    it.prepare()
                    it.play()
                }
            } else {
                hasRetriedWithTranscode = false
                loadCurrentVideo(useTranscode = false)
            }
        }
        binding.btnErrorTranscode.setOnClickListener {
            val item = videoQueue.getOrNull(queueIndex) ?: return@setOnClickListener
            binding.layoutPlayerError.visibility = View.GONE
            val resumeAt = videoPlayer?.currentPosition?.takeIf { it > 0L }
                ?: prefs.getResumePosition(item.progressKey)
            hasRetriedWithTranscode = true
            loadVideoItem(item, useTranscode = true, explicitPosMs = resumeAt)
        }
    }

    private fun parseLaunchIntent(intent: Intent) {
        attachExistingAudio = intent.getBooleanExtra(EXTRA_ATTACH_AUDIO_SESSION, false)
        serverUrl = intent.getStringExtra(EXTRA_SERVER_URL)
            ?: MediaLibraryCache.serverUrl.ifBlank { prefs.getServerUrl().orEmpty() }
        ffmpegEnabled = intent.getBooleanExtra(EXTRA_FFMPEG, MediaLibraryCache.ffmpegAvailable)

        val fallbackItem = intent.getStringExtra(EXTRA_ITEM_JSON)?.let { json ->
            try {
                AppMediaItem.fromJson(JSONObject(json))
            } catch (_: Exception) {
                null
            }
        }

        if (attachExistingAudio) {
            isAudioMode = true
            return
        }

        val kindWire = intent.getStringExtra(EXTRA_MEDIA_KIND)
        val clickedItem = fallbackItem
        isAudioMode = if (kindWire != null) {
            MediaKind.fromWire(kindWire) == MediaKind.AUDIO
        } else {
            clickedItem?.kind == MediaKind.AUDIO
        }

        val cachedItems = MediaLibraryCache.items
        val targetKey = intent.getStringExtra(EXTRA_ITEM_KEY) ?: clickedItem?.progressKey

        if (isAudioMode) {
            val allAudio = cachedItems.filter { it.kind == MediaKind.AUDIO }
            val idx = allAudio.indexOfFirst { it.progressKey == targetKey }
            if (idx >= 0) {
                audioQueue = allAudio
                queueIndex = idx
            } else {
                audioQueue = listOfNotNull(clickedItem)
                queueIndex = 0
            }
        } else {
            val allVideo = cachedItems.filter { it.kind == MediaKind.VIDEO }
            val idx = allVideo.indexOfFirst { it.progressKey == targetKey }
            if (idx >= 0) {
                videoQueue = allVideo
                queueIndex = idx
            } else {
                videoQueue = listOfNotNull(clickedItem)
                queueIndex = 0
            }
        }
    }

    private fun pauseAnyBackgroundAudio() {
        val token = SessionToken(this, ComponentName(this, AudioPlaybackService::class.java))
        val future = MediaController.Builder(this, token).buildAsync()
        future.addListener({
            try {
                val controller = future.get()
                if (controller.isPlaying) {
                    controller.pause()
                }
                MediaController.releaseFuture(future)
            } catch (_: Exception) {
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun setupVideoMode() {
        binding.layoutAudioArtwork.visibility = View.GONE
        btnResize?.visibility = View.VISIBLE
        tvResizeBadge?.visibility = View.VISIBLE

        val selector = DefaultTrackSelector(this).apply {
            parameters = buildUponParameters()
                .setPreferredTextLanguage("th")
                .build()
        }
        trackSelector = selector

        val exo = ExoPlayer.Builder(this)
            .setTrackSelector(selector)
            .build()
        videoPlayer = exo
        activePlayer = exo
        binding.playerView.player = exo

        exo.addListener(object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) {
                updatePlayPauseIcon()
                handler.removeCallbacks(progressSaverRunnable)
                if (isPlaying) {
                    handler.postDelayed(progressSaverRunnable, SAVE_INTERVAL_MS)
                } else {
                    saveCurrentVideoProgress()
                }
            }

            override fun onPlaybackStateChanged(playbackState: Int) {
                updatePlayPauseIcon()
                if (playbackState == Player.STATE_ENDED) {
                    val item = videoQueue.getOrNull(queueIndex)
                    if (item != null) {
                        prefs.clearProgress(item.progressKey)
                    }
                    playNextItem(autoAdvance = true)
                }
            }

            override fun onPlayerError(error: PlaybackException) {
                val item = videoQueue.getOrNull(queueIndex)
                if (item != null && ffmpegEnabled && !hasRetriedWithTranscode) {
                    hasRetriedWithTranscode = true
                    val resumeAt = exo.currentPosition.takeIf { it > 0L }
                        ?: prefs.getResumePosition(item.progressKey)
                    Toast.makeText(
                        this@PlayerActivity,
                        R.string.msg_retrying_transcode,
                        Toast.LENGTH_SHORT
                    ).show()
                    loadVideoItem(item, useTranscode = true, explicitPosMs = resumeAt)
                    return
                }
                showPlayerError("${getString(R.string.err_playback_msg)}\n(${error.errorCodeName})")
            }
        })

        loadCurrentVideo(useTranscode = isUsingTranscode)
    }

    private fun loadCurrentVideo(useTranscode: Boolean) {
        val item = videoQueue.getOrNull(queueIndex)
        if (item == null || serverUrl.isBlank()) {
            showPlayerError(getString(R.string.err_playback_msg))
            return
        }
        hasRetriedWithTranscode = useTranscode
        val resumePos = prefs.getResumePosition(item.progressKey)
        loadVideoItem(item, useTranscode = useTranscode, explicitPosMs = resumePos)
    }

    private fun loadVideoItem(
        item: AppMediaItem,
        useTranscode: Boolean,
        explicitPosMs: Long
    ) {
        val exo = videoPlayer ?: return
        isUsingTranscode = useTranscode
        binding.layoutPlayerError.visibility = View.GONE
        tvPlayerTitle?.text = item.title
        updateQueueNavButtons()

        // Reset track overrides from previous item while keeping preferred Thai sub behavior
        exo.trackSelectionParameters = exo.trackSelectionParameters.buildUpon()
            .clearOverridesOfType(C.TRACK_TYPE_TEXT)
            .clearOverridesOfType(C.TRACK_TYPE_AUDIO)
            .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
            .setPreferredTextLanguage("th")
            .build()

        val streamUrl = ServerClient.buildStreamUrl(serverUrl, item.path, transcode = useTranscode)
        val preferredSubIdx = choosePreferredSubtitleIndex(item)
        val subtitleConfigs = item.subs.mapIndexed { idx, sub ->
            val subUrl = ServerClient.buildSubtitleUrl(serverUrl, sub.path)
            MediaItem.SubtitleConfiguration.Builder(Uri.parse(subUrl))
                .setMimeType(MimeTypes.TEXT_VTT)
                .setLanguage(sub.lang.takeIf { it.isNotBlank() && it != "und" } ?: "und")
                .setLabel(sub.label.ifBlank { sub.lang.uppercase() })
                .setId("ext:${sub.path}")
                .setSelectionFlags(if (idx == preferredSubIdx) C.SELECTION_FLAG_DEFAULT else 0)
                .build()
        }

        val mediaItem = MediaItem.Builder()
            .setMediaId(item.progressKey)
            .setUri(Uri.parse(streamUrl))
            .setSubtitleConfigurations(subtitleConfigs)
            .build()

        exo.setMediaItem(mediaItem, explicitPosMs.coerceAtLeast(0L))
        exo.prepare()
        exo.play()
        updatePlayPauseIcon()
    }

    private fun choosePreferredSubtitleIndex(item: AppMediaItem): Int {
        if (item.subs.isEmpty()) return -1
        val thaiIdx = item.subs.indexOfFirst { it.lang.equals("th", ignoreCase = true) }
        return if (thaiIdx >= 0) thaiIdx else 0
    }

    private fun setupAudioSessionMode() {
        binding.layoutAudioArtwork.visibility = View.VISIBLE
        btnResize?.visibility = View.GONE
        tvResizeBadge?.visibility = View.GONE
        binding.playerView.controllerShowTimeoutMs = 0
        binding.playerView.showController()

        val token = SessionToken(this, ComponentName(this, AudioPlaybackService::class.java))
        val future = MediaController.Builder(this, token).buildAsync()
        controllerFuture = future

        future.addListener({
            val controller = try {
                future.get()
            } catch (_: Exception) {
                showPlayerError(getString(R.string.err_playback_msg))
                return@addListener
            }

            audioController = controller
            activePlayer = controller
            binding.playerView.player = controller

            controller.addListener(object : Player.Listener {
                override fun onIsPlayingChanged(isPlaying: Boolean) {
                    updatePlayPauseIcon()
                }

                override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) {
                    syncAudioUiFromController(controller)
                }

                override fun onPlaybackStateChanged(playbackState: Int) {
                    updatePlayPauseIcon()
                    syncAudioUiFromController(controller)
                }

                override fun onPlayerError(error: PlaybackException) {
                    showPlayerError("${getString(R.string.err_playback_msg)}\n(${error.errorCodeName})")
                }
            })

            if (!attachExistingAudio && audioQueue.isNotEmpty() && serverUrl.isNotBlank()) {
                val mediaItems = audioQueue.map {
                    AudioPlaybackService.buildAudioMediaItem(serverUrl, it)
                }
                val startItem = audioQueue[queueIndex]
                val resumePos = prefs.getResumePosition(startItem.progressKey)
                controller.setMediaItems(mediaItems, queueIndex, resumePos)
                controller.prepare()
                controller.play()
            } else {
                syncAudioUiFromController(controller)
            }
            updatePlayPauseIcon()
            binding.playerView.showController()
            if (isTv) {
                btnPlayPause?.requestFocus()
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun syncAudioUiFromController(controller: MediaController) {
        val current = controller.currentMediaItem
        val title = current?.mediaMetadata?.title?.toString()
            ?: audioQueue.getOrNull(queueIndex)?.title
            ?: getString(R.string.app_name)
        val sub = current?.mediaMetadata?.artist?.toString()
            ?: getString(R.string.mini_playing)
        tvPlayerTitle?.text = title
        binding.tvAudioArtTitle.text = title
        binding.tvAudioArtSub.text = sub
        updateQueueNavButtons()
    }

    private fun seekBy(deltaMs: Long) {
        val p = activePlayer ?: return
        val duration = p.duration
        val rawTarget = p.currentPosition + deltaMs
        val clamped = if (duration != C.TIME_UNSET && duration > 0L) {
            rawTarget.coerceIn(0L, duration)
        } else {
            rawTarget.coerceAtLeast(0L)
        }
        p.seekTo(clamped)
    }

    private fun playPreviousItem() {
        if (isAudioMode) {
            val c = audioController ?: return
            if (c.hasPreviousMediaItem()) {
                c.seekToPreviousMediaItem()
            } else {
                c.seekTo(0L)
            }
            return
        }
        val exo = videoPlayer ?: return
        if (queueIndex > 0 && exo.currentPosition < 5_000L) {
            saveCurrentVideoProgress()
            queueIndex -= 1
            isUsingTranscode = false
            loadCurrentVideo(useTranscode = false)
        } else {
            exo.seekTo(0L)
        }
    }

    private fun playNextItem(autoAdvance: Boolean) {
        if (isAudioMode) {
            val c = audioController ?: return
            if (c.hasNextMediaItem()) {
                c.seekToNextMediaItem()
            }
            return
        }
        if (queueIndex + 1 < videoQueue.size) {
            if (!autoAdvance) {
                saveCurrentVideoProgress()
            }
            queueIndex += 1
            isUsingTranscode = false
            loadCurrentVideo(useTranscode = false)
        } else if (autoAdvance) {
            finish()
        }
    }

    private fun updateQueueNavButtons() {
        if (isAudioMode) {
            val c = audioController
            btnPrev?.alpha = if (c?.hasPreviousMediaItem() == true) 1.0f else 0.45f
            btnNext?.alpha = if (c?.hasNextMediaItem() == true) 1.0f else 0.45f
        } else {
            btnPrev?.alpha = if (queueIndex > 0) 1.0f else 0.45f
            btnNext?.alpha = if (queueIndex + 1 < videoQueue.size) 1.0f else 0.45f
        }
    }

    private fun updatePlayPauseIcon() {
        val playing = activePlayer?.isPlaying == true
        btnPlayPause?.setImageResource(if (playing) R.drawable.ic_pause else R.drawable.ic_play)
    }

    private fun showTracksAndSpeedDialog() {
        val player = activePlayer ?: return
        val dialogView = layoutInflater.inflate(R.layout.dialog_tracks_speed, null)
        val chipGroupSpeed = dialogView.findViewById<ChipGroup>(R.id.chipGroupSpeed)
        val tvSubSizeHeader = dialogView.findViewById<TextView>(R.id.tvSubSizeHeader)
        val chipGroupSubSize = dialogView.findViewById<ChipGroup>(R.id.chipGroupSubSize)
        val rgSubtitles = dialogView.findViewById<RadioGroup>(R.id.rgSubtitles)
        val rgAudio = dialogView.findViewById<RadioGroup>(R.id.rgAudio)
        val tvSubtitleHeader = dialogView.findViewById<TextView>(R.id.tvSubtitleHeader)
        val tvAudioHeader = dialogView.findViewById<TextView>(R.id.tvAudioHeader)
        val layoutTranscodeOption = dialogView.findViewById<View>(R.id.layoutTranscodeOption)
        val btnToggleTranscode = dialogView.findViewById<MaterialButton>(R.id.btnToggleTranscode)

        // 1. Speed chips
        currentSpeed = player.playbackParameters.speed
        val speeds = listOf(0.75f, 1.0f, 1.25f, 1.5f, 2.0f)
        val orangeColor = ContextCompat.getColor(this, R.color.vlc_orange)
        val cardColor = ContextCompat.getColor(this, R.color.vlc_card)
        val textPrimary = ContextCompat.getColor(this, R.color.vlc_text_primary)
        val bgDark = ContextCompat.getColor(this, R.color.vlc_bg)

        for (spd in speeds) {
            val isSelected = abs(currentSpeed - spd) < 0.05f
            val chip = Chip(this).apply {
                text = if (spd == 1.0f) "1.0x" else "${spd}x"
                isCheckable = true
                isChecked = isSelected
                isFocusable = true
                chipBackgroundColor = ColorStateList.valueOf(if (isSelected) orangeColor else cardColor)
                setTextColor(if (isSelected) bgDark else textPrimary)
                setOnClickListener {
                    currentSpeed = spd
                    player.setPlaybackSpeed(spd)
                    for (i in 0 until chipGroupSpeed.childCount) {
                        val c = chipGroupSpeed.getChildAt(i) as? Chip ?: continue
                        val active = c === this
                        c.isChecked = active
                        c.chipBackgroundColor = ColorStateList.valueOf(if (active) orangeColor else cardColor)
                        c.setTextColor(if (active) bgDark else textPrimary)
                    }
                }
            }
            chipGroupSpeed.addView(chip)
        }

        val dialog = MaterialAlertDialogBuilder(this)
            .setTitle(R.string.dialog_tracks_title)
            .setView(dialogView)
            .setPositiveButton(R.string.btn_close, null)
            .create()

        if (isAudioMode) {
            tvSubSizeHeader.visibility = View.GONE
            chipGroupSubSize.visibility = View.GONE
            tvSubtitleHeader.visibility = View.GONE
            rgSubtitles.visibility = View.GONE
            tvAudioHeader.visibility = View.GONE
            rgAudio.visibility = View.GONE
            layoutTranscodeOption.visibility = View.GONE
        } else {
            // 2. Subtitle size chips
            val currentPreset = prefs.getSubtitleSizePreset(isTv)
            val sizePresets = listOf(
                SubtitleSizePreset.SMALL to R.string.sub_size_small,
                SubtitleSizePreset.NORMAL to R.string.sub_size_normal,
                SubtitleSizePreset.LARGE to R.string.sub_size_large,
                SubtitleSizePreset.EXTRA_LARGE to R.string.sub_size_xlarge
            )
            for ((preset, labelRes) in sizePresets) {
                val isSelected = preset == currentPreset
                val chip = Chip(this).apply {
                    setText(labelRes)
                    isCheckable = true
                    isChecked = isSelected
                    isFocusable = true
                    chipBackgroundColor = ColorStateList.valueOf(if (isSelected) orangeColor else cardColor)
                    setTextColor(if (isSelected) bgDark else textPrimary)
                    setOnClickListener {
                        prefs.setSubtitleSizePreset(preset)
                        applySubtitleSize(preset)
                        for (i in 0 until chipGroupSubSize.childCount) {
                            val c = chipGroupSubSize.getChildAt(i) as? Chip ?: continue
                            val active = c === this
                            c.isChecked = active
                            c.chipBackgroundColor =
                                ColorStateList.valueOf(if (active) orangeColor else cardColor)
                            c.setTextColor(if (active) bgDark else textPrimary)
                        }
                    }
                }
                chipGroupSubSize.addView(chip)
            }

            // 3. Subtitles & audio tracks
            val tracks = player.currentTracks
            populateSubtitleGroup(player, tracks, rgSubtitles, textPrimary, orangeColor)
            populateAudioGroup(player, tracks, rgAudio, textPrimary, orangeColor)

            // 4. Optional PC FFmpeg stream mode toggle
            if (ffmpegEnabled) {
                layoutTranscodeOption.visibility = View.VISIBLE
                btnToggleTranscode.setText(
                    if (isUsingTranscode) R.string.stream_mode_ffmpeg else R.string.stream_mode_direct
                )
                btnToggleTranscode.setOnClickListener {
                    val item = videoQueue.getOrNull(queueIndex) ?: return@setOnClickListener
                    val nextTranscode = !isUsingTranscode
                    val resumeAt = videoPlayer?.currentPosition?.takeIf { it > 0L }
                        ?: prefs.getResumePosition(item.progressKey)
                    dialog.dismiss()
                    hasRetriedWithTranscode = nextTranscode
                    loadVideoItem(item, useTranscode = nextTranscode, explicitPosMs = resumeAt)
                }
            } else {
                layoutTranscodeOption.visibility = View.GONE
            }
        }

        dialog.show()
    }

    private fun populateSubtitleGroup(
        player: Player,
        tracks: Tracks,
        rgSubtitles: RadioGroup,
        textColor: Int,
        accentColor: Int
    ) {
        val textDisabled = player.trackSelectionParameters.disabledTrackTypes.contains(C.TRACK_TYPE_TEXT)
        val textGroups = tracks.groups.filter { it.type == C.TRACK_TYPE_TEXT }

        var anyTextSelected = false
        val subChoices = mutableListOf<Triple<String, Tracks.Group, Int>>()
        var counter = 1
        for (group in textGroups) {
            for (idx in 0 until group.length) {
                if (!group.isTrackSupported(idx)) continue
                val fmt = group.getTrackFormat(idx)
                val label = formatTrackLabel(fmt.label, fmt.language, "ซับ #$counter")
                counter++
                if (!textDisabled && group.isTrackSelected(idx)) {
                    anyTextSelected = true
                }
                subChoices.add(Triple(label, group, idx))
            }
        }

        val offRadio = createTrackRadioButton(getString(R.string.sub_off), textColor, accentColor)
        offRadio.id = View.generateViewId()
        rgSubtitles.addView(offRadio)
        if (textDisabled || !anyTextSelected) {
            offRadio.isChecked = true
        }
        offRadio.setOnClickListener {
            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                .clearOverridesOfType(C.TRACK_TYPE_TEXT)
                .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
                .build()
        }

        for ((label, group, idx) in subChoices) {
            val rb = createTrackRadioButton(label, textColor, accentColor)
            rb.id = View.generateViewId()
            rgSubtitles.addView(rb)
            if (!textDisabled && group.isTrackSelected(idx)) {
                rb.isChecked = true
            }
            rb.setOnClickListener {
                player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                    .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
                    .setOverrideForType(TrackSelectionOverride(group.mediaTrackGroup, listOf(idx)))
                    .build()
            }
        }
    }

    private fun populateAudioGroup(
        player: Player,
        tracks: Tracks,
        rgAudio: RadioGroup,
        textColor: Int,
        accentColor: Int
    ) {
        val audioGroups = tracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO }
        var counter = 1
        var added = 0
        for (group in audioGroups) {
            for (idx in 0 until group.length) {
                if (!group.isTrackSupported(idx)) continue
                val fmt = group.getTrackFormat(idx)
                val baseLabel = formatTrackLabel(fmt.label, fmt.language, "แทร็กเสียง #$counter")
                val chSuffix = if (fmt.channelCount > 0) {
                    when (fmt.channelCount) {
                        6 -> " • 5.1"
                        8 -> " • 7.1"
                        2 -> " • 2.0"
                        1 -> " • Mono"
                        else -> " • ${fmt.channelCount}ch"
                    }
                } else ""
                val rb = createTrackRadioButton("$baseLabel$chSuffix", textColor, accentColor)
                rb.id = View.generateViewId()
                rgAudio.addView(rb)
                if (group.isTrackSelected(idx)) {
                    rb.isChecked = true
                }
                rb.setOnClickListener {
                    player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                        .setTrackTypeDisabled(C.TRACK_TYPE_AUDIO, false)
                        .setOverrideForType(TrackSelectionOverride(group.mediaTrackGroup, listOf(idx)))
                        .build()
                }
                counter++
                added++
            }
        }
        if (added == 0) {
            val emptyTv = TextView(this).apply {
                text = getString(R.string.no_audio_tracks)
                setTextColor(ContextCompat.getColor(context, R.color.vlc_text_secondary))
                textSize = 13.5f
                setPadding(8, 8, 8, 8)
            }
            rgAudio.addView(emptyTv)
        }
    }

    private fun createTrackRadioButton(label: String, textColor: Int, accentColor: Int): RadioButton {
        return RadioButton(this).apply {
            text = label
            setTextColor(textColor)
            buttonTintList = ColorStateList.valueOf(accentColor)
            textSize = 14.5f
            isFocusable = true
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply {
                topMargin = 4
                bottomMargin = 4
            }
        }
    }

    private fun formatTrackLabel(rawLabel: String?, lang: String?, fallback: String): String {
        val cleanLang = lang?.takeIf { it.isNotBlank() && it != "und" }
        val langName = when (cleanLang?.lowercase()) {
            "th", "tha" -> "ไทย"
            "en", "eng" -> "อังกฤษ"
            "ja", "jpn" -> "ญี่ปุ่น"
            "ko", "kor" -> "เกาหลี"
            "zh", "zho", "chi" -> "จีน"
            else -> cleanLang?.uppercase()
        }
        return when {
            !rawLabel.isNullOrBlank() && langName != null && !rawLabel.contains(langName, true) ->
                "$rawLabel ($langName)"
            !rawLabel.isNullOrBlank() -> rawLabel
            langName != null -> "$fallback ($langName)"
            else -> fallback
        }
    }

    private fun saveCurrentVideoProgress() {
        if (isAudioMode) return
        val exo = videoPlayer ?: return
        val item = videoQueue.getOrNull(queueIndex) ?: return
        val pos = exo.currentPosition.coerceAtLeast(0L)
        val dur = exo.duration.let { if (it != C.TIME_UNSET && it > 0L) it else 0L }
        prefs.saveProgress(item.progressKey, pos, dur)
    }

    override fun onPause() {
        super.onPause()
        saveCurrentVideoProgress()
        if (!isAudioMode) {
            videoPlayer?.pause()
        }
    }

    override fun onStop() {
        super.onStop()
        saveCurrentVideoProgress()
        if (!isAudioMode) {
            releaseVideoPlayer()
        }
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        saveCurrentVideoProgress()
        releaseVideoPlayer()
        releaseAudioController()
        super.onDestroy()
    }

    private fun releaseVideoPlayer() {
        handler.removeCallbacks(progressSaverRunnable)
        binding.playerView.player = null
        videoPlayer?.release()
        videoPlayer = null
        trackSelector = null
        if (!isAudioMode) {
            activePlayer = null
        }
    }

    private fun releaseAudioController() {
        binding.playerView.player = null
        controllerFuture?.let { MediaController.releaseFuture(it) }
        controllerFuture = null
        audioController = null
        if (isAudioMode) {
            activePlayer = null
        }
    }

    companion object {
        private const val SAVE_INTERVAL_MS = 3000L

        const val EXTRA_SERVER_URL = "extra_server_url"
        const val EXTRA_FFMPEG = "extra_ffmpeg"
        const val EXTRA_MEDIA_KIND = "extra_media_kind"
        const val EXTRA_ITEM_KEY = "extra_item_key"
        const val EXTRA_ITEM_JSON = "extra_item_json"
        const val EXTRA_ATTACH_AUDIO_SESSION = "extra_attach_audio_session"

        fun createIntent(
            context: Context,
            serverUrl: String,
            ffmpegEnabled: Boolean,
            item: AppMediaItem
        ): Intent {
            return Intent(context, PlayerActivity::class.java).apply {
                putExtra(EXTRA_SERVER_URL, serverUrl)
                putExtra(EXTRA_FFMPEG, ffmpegEnabled)
                putExtra(EXTRA_MEDIA_KIND, if (item.kind == MediaKind.AUDIO) "audio" else "video")
                putExtra(EXTRA_ITEM_KEY, item.progressKey)
                putExtra(EXTRA_ITEM_JSON, item.toJson().toString())
            }
        }

        fun createAudioSessionIntent(context: Context): Intent {
            return Intent(context, PlayerActivity::class.java).apply {
                putExtra(EXTRA_ATTACH_AUDIO_SESSION, true)
            }
        }
    }
}
