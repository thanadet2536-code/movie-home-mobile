package io.homestream.app.ui

import android.content.ActivityNotFoundException
import android.content.ComponentName
import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import androidx.media3.common.MediaItem as Media3Item
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import androidx.recyclerview.widget.ConcatAdapter
import androidx.recyclerview.widget.GridLayoutManager
import androidx.recyclerview.widget.LinearLayoutManager
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.common.util.concurrent.ListenableFuture
import io.homestream.app.BuildConfig
import io.homestream.app.R
import io.homestream.app.data.LanDiscovery
import io.homestream.app.data.MediaItem
import io.homestream.app.data.MediaKind
import io.homestream.app.data.MediaLibraryCache
import io.homestream.app.data.PreferencesStore
import io.homestream.app.data.ReleaseInfo
import io.homestream.app.data.ServerClient
import io.homestream.app.databinding.ActivityMainBinding
import io.homestream.app.player.AudioPlaybackService
import io.homestream.app.player.PlayerActivity
import io.homestream.app.updater.DownloadAndVerifyResult
import io.homestream.app.updater.UpdateCheckResult
import io.homestream.app.updater.UpdateChecker
import io.homestream.app.updater.UpdateInstaller
import io.homestream.app.updater.UpdateWorkScheduler
import io.homestream.app.updater.VersionComparator
import kotlinx.coroutines.launch
import java.io.File

class MainActivity : AppCompatActivity() {

    private enum class TabFilter { VIDEO, AUDIO, ALL }

    private lateinit var binding: ActivityMainBinding
    private lateinit var prefs: PreferencesStore
    private lateinit var continueAdapter: ContinueWatchingAdapter
    private lateinit var mediaAdapter: MediaAdapter

    private var isTv: Boolean = false
    private var allItems: List<MediaItem> = emptyList()
    private var currentTab: TabFilter = TabFilter.VIDEO
    private var searchQuery: String = ""
    private var isLoading: Boolean = false
    private var lastLoadError: String? = null
    private var pendingTvFocusOnContent: Boolean = false

    private var availableRelease: ReleaseInfo? = null
    private var pendingInstallApk: File? = null

    private var controllerFuture: ListenableFuture<MediaController>? = null
    private var audioController: MediaController? = null

    private val installPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) {
        val apk = pendingInstallApk
        if (apk != null && apk.exists() && packageManager.canRequestPackageInstalls()) {
            pendingInstallApk = null
            launchApkInstaller(apk)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)

        isTv = TvMode.isTv(this)
        prefs = PreferencesStore(this)
        UpdateWorkScheduler.schedulePeriodicCheck(this)

        setupRecyclerView()
        setupTopBar()
        setupTvRail()
        setupSearchBar()
        setupBottomTabs()
        setupMiniPlayer()
        setupSwipeRefresh()
        setupTvBackHandler()
        applyPlatformModeUi()

        restoreCachedUpdate()
        refreshServerHeader()
        checkUpdatesThrottled()

        val savedUrl = prefs.getServerUrl()
        if (savedUrl.isNullOrBlank()) {
            renderState()
            showConnectPcDialog(cancelable = true)
        } else {
            pendingTvFocusOnContent = isTv
            loadLibrary(isSwipe = false)
        }
    }

    override fun onStart() {
        super.onStart()
        connectAudioController()
    }

    override fun onResume() {
        super.onResume()
        renderListAndContinue()
    }

    override fun onStop() {
        releaseAudioController()
        super.onStop()
    }

    private fun applyPlatformModeUi() {
        if (!isTv) return
        binding.tvNavRail.visibility = View.VISIBLE
        binding.layoutTopBar.visibility = View.GONE
        binding.bottomNav.visibility = View.GONE
        binding.dividerBottomNav.visibility = View.GONE
        binding.layoutSearchBar.visibility = View.GONE
        binding.swipeRefresh.isEnabled = false

        val d = resources.displayMetrics.density
        binding.mainContentColumn.setPadding(
            (12f * d).toInt(),
            (18f * d).toInt(),
            (28f * d).toInt(),
            (18f * d).toInt()
        )
        updateTvRailSelection()
    }

    private fun setupRecyclerView() {
        continueAdapter = ContinueWatchingAdapter(isTv = isTv) { item -> openMediaItem(item) }
        mediaAdapter = MediaAdapter(isTv = isTv) { item -> openMediaItem(item) }

        if (isTv) {
            val grid = GridLayoutManager(this, 2)
            grid.spanSizeLookup = object : GridLayoutManager.SpanSizeLookup() {
                override fun getSpanSize(position: Int): Int {
                    return if (continueAdapter.itemCount > 0 && position == 0) 2 else 1
                }
            }
            binding.recyclerMedia.layoutManager = grid
        } else {
            binding.recyclerMedia.layoutManager = LinearLayoutManager(this)
        }
        binding.recyclerMedia.adapter = ConcatAdapter(continueAdapter, mediaAdapter)
    }

    private fun setupTopBar() {
        binding.btnRefresh.setOnClickListener { handleRefreshAction() }
        binding.btnConnectPc.setOnClickListener { showConnectPcDialog(cancelable = true) }
        binding.btnUpdateContainer.setOnClickListener { showUpdateDialog() }
        binding.btnUpdate.setOnClickListener { showUpdateDialog() }
        binding.bannerUpdate.setOnClickListener { showUpdateDialog() }
        binding.btnDismissBanner.setOnClickListener {
            availableRelease?.let { prefs.setDismissedUpdateTag(it.tagName) }
            binding.bannerUpdate.visibility = View.GONE
        }
    }

    private fun setupTvRail() {
        binding.railVideo.setOnClickListener { selectTab(TabFilter.VIDEO) }
        binding.railAudio.setOnClickListener { selectTab(TabFilter.AUDIO) }
        binding.railAll.setOnClickListener { selectTab(TabFilter.ALL) }
        binding.railSearch.setOnClickListener { toggleTvSearchBar() }
        binding.railRefresh.setOnClickListener { handleRefreshAction() }
        binding.railConnectPc.setOnClickListener { showConnectPcDialog(cancelable = true) }
        binding.railUpdate.setOnClickListener { showUpdateDialog() }
    }

    private fun toggleTvSearchBar() {
        if (binding.layoutSearchBar.visibility == View.VISIBLE) {
            binding.etSearch.setText("")
            binding.layoutSearchBar.visibility = View.GONE
            binding.railSearch.requestFocus()
        } else {
            binding.layoutSearchBar.visibility = View.VISIBLE
            binding.etSearch.requestFocus()
        }
    }

    private fun handleRefreshAction() {
        if (prefs.getServerUrl().isNullOrBlank()) {
            showConnectPcDialog(cancelable = true)
        } else {
            if (isTv) pendingTvFocusOnContent = true
            loadLibrary(isSwipe = false)
        }
    }

    private fun selectTab(tab: TabFilter) {
        currentTab = tab
        updateTvRailSelection()
        renderListAndContinue()
    }

    private fun updateTvRailSelection() {
        binding.railVideo.isSelected = currentTab == TabFilter.VIDEO
        binding.railAudio.isSelected = currentTab == TabFilter.AUDIO
        binding.railAll.isSelected = currentTab == TabFilter.ALL
    }

    private fun setupTvBackHandler() {
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (isTv) {
                    if (binding.layoutSearchBar.visibility == View.VISIBLE) {
                        binding.etSearch.setText("")
                        binding.layoutSearchBar.visibility = View.GONE
                        binding.railSearch.requestFocus()
                        return
                    }
                    val focused = currentFocus
                    if (focused != null && !isDescendantOf(focused, binding.tvNavRail)) {
                        focusSelectedRailTab()
                        return
                    }
                }
                isEnabled = false
                onBackPressedDispatcher.onBackPressed()
            }
        })
    }

    private fun focusSelectedRailTab() {
        val target = when (currentTab) {
            TabFilter.VIDEO -> binding.railVideo
            TabFilter.AUDIO -> binding.railAudio
            TabFilter.ALL -> binding.railAll
        }
        target.requestFocus()
    }

    private fun isDescendantOf(view: View, parent: ViewGroup): Boolean {
        var curr: View? = view
        while (curr != null) {
            if (curr === parent) return true
            curr = curr.parent as? View
        }
        return false
    }

    private fun setupSearchBar() {
        binding.etSearch.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                searchQuery = s?.toString()?.trim().orEmpty()
                binding.btnClearSearch.visibility =
                    if (searchQuery.isEmpty()) View.GONE else View.VISIBLE
                renderListAndContinue()
            }

            override fun afterTextChanged(s: Editable?) {}
        })
        binding.btnClearSearch.setOnClickListener {
            binding.etSearch.setText("")
        }
    }

    private fun setupBottomTabs() {
        binding.bottomNav.selectedItemId = R.id.nav_video
        binding.bottomNav.setOnItemSelectedListener { menuItem ->
            currentTab = when (menuItem.itemId) {
                R.id.nav_audio -> TabFilter.AUDIO
                R.id.nav_all -> TabFilter.ALL
                else -> TabFilter.VIDEO
            }
            updateTvRailSelection()
            renderListAndContinue()
            true
        }
    }

    private fun setupSwipeRefresh() {
        binding.swipeRefresh.setColorSchemeResources(R.color.vlc_orange)
        binding.swipeRefresh.setProgressBackgroundColorSchemeResource(R.color.vlc_surface)
        binding.swipeRefresh.setOnRefreshListener {
            if (prefs.getServerUrl().isNullOrBlank()) {
                binding.swipeRefresh.isRefreshing = false
                showConnectPcDialog(cancelable = true)
            } else {
                loadLibrary(isSwipe = true)
            }
        }
    }

    private fun setupMiniPlayer() {
        binding.layoutMiniPlayer.setOnClickListener {
            startActivity(PlayerActivity.createAudioSessionIntent(this))
        }
        binding.btnMiniPlayPause.setOnClickListener {
            val c = audioController ?: return@setOnClickListener
            if (c.isPlaying) {
                c.pause()
            } else {
                if (c.playbackState == Player.STATE_ENDED) c.seekTo(0L)
                c.play()
            }
        }
        binding.btnMiniPrev.setOnClickListener {
            val c = audioController ?: return@setOnClickListener
            if (c.hasPreviousMediaItem()) c.seekToPreviousMediaItem() else c.seekTo(0L)
        }
        binding.btnMiniNext.setOnClickListener {
            val c = audioController ?: return@setOnClickListener
            if (c.hasNextMediaItem()) c.seekToNextMediaItem()
        }
    }

    private fun connectAudioController() {
        if (controllerFuture != null) return
        val token = SessionToken(this, ComponentName(this, AudioPlaybackService::class.java))
        val future = MediaController.Builder(this, token).buildAsync()
        controllerFuture = future
        future.addListener({
            val controller = try {
                future.get()
            } catch (_: Exception) {
                return@addListener
            }
            audioController = controller
            controller.addListener(object : Player.Listener {
                override fun onIsPlayingChanged(isPlaying: Boolean) {
                    updateMiniPlayerUi(controller)
                }

                override fun onMediaItemTransition(mediaItem: Media3Item?, reason: Int) {
                    updateMiniPlayerUi(controller)
                }

                override fun onPlaybackStateChanged(playbackState: Int) {
                    updateMiniPlayerUi(controller)
                }

                override fun onMediaMetadataChanged(mediaMetadata: MediaMetadata) {
                    updateMiniPlayerUi(controller)
                }
            })
            updateMiniPlayerUi(controller)
        }, ContextCompat.getMainExecutor(this))
    }

    private fun releaseAudioController() {
        controllerFuture?.let { MediaController.releaseFuture(it) }
        controllerFuture = null
        audioController = null
    }

    private fun updateMiniPlayerUi(controller: MediaController) {
        val current = controller.currentMediaItem
        if (current == null || controller.playbackState == Player.STATE_IDLE || controller.mediaItemCount == 0) {
            binding.layoutMiniPlayer.visibility = View.GONE
            return
        }
        binding.layoutMiniPlayer.visibility = View.VISIBLE
        binding.tvMiniTitle.text = current.mediaMetadata.title?.toString()
            ?.ifBlank { getString(R.string.app_name) } ?: getString(R.string.app_name)
        binding.tvMiniSubtitle.setText(
            if (controller.isPlaying) R.string.mini_playing else R.string.mini_paused
        )
        binding.btnMiniPlayPause.setImageResource(
            if (controller.isPlaying) R.drawable.ic_pause else R.drawable.ic_play
        )
        binding.btnMiniPrev.alpha = if (controller.hasPreviousMediaItem()) 1.0f else 0.45f
        binding.btnMiniNext.alpha = if (controller.hasNextMediaItem()) 1.0f else 0.45f
    }

    private fun refreshServerHeader() {
        val url = prefs.getServerUrl()
        val name = prefs.getServerName()
        if (url.isNullOrBlank()) {
            binding.tvServerStatus.setText(R.string.status_not_connected)
            binding.tvRailServerStatus.setText(R.string.status_not_connected)
            return
        }
        val hostPort = url.removePrefix("http://").removePrefix("https://")
        val label = if (!name.isNullOrBlank()) {
            getString(R.string.status_connected_fmt, name, hostPort)
        } else {
            getString(R.string.status_connected_simple_fmt, hostPort)
        }
        binding.tvServerStatus.text = label
        binding.tvRailServerStatus.text = label
    }

    private fun loadLibrary(isSwipe: Boolean) {
        val serverUrl = prefs.getServerUrl()
        if (serverUrl.isNullOrBlank()) {
            binding.swipeRefresh.isRefreshing = false
            renderState()
            return
        }

        isLoading = true
        lastLoadError = null
        if (!isSwipe) {
            binding.progressLoading.visibility = if (allItems.isEmpty()) View.VISIBLE else View.GONE
        }
        renderState()

        lifecycleScope.launch {
            try {
                val info = try {
                    ServerClient.fetchInfo(serverUrl)
                } catch (_: Exception) {
                    null
                }
                if (info != null) {
                    prefs.setServerName(info.name)
                    prefs.setServerFfmpeg(info.ffmpeg)
                    refreshServerHeader()
                }
                val fetched = ServerClient.fetchList(serverUrl)
                allItems = fetched
                MediaLibraryCache.update(
                    serverUrl = serverUrl,
                    ffmpegAvailable = info?.ffmpeg ?: prefs.getServerFfmpeg(),
                    items = fetched
                )
                lastLoadError = null
            } catch (e: Exception) {
                lastLoadError = e.message ?: "ติดต่อเซิร์ฟเวอร์ไม่ได้"
            } finally {
                isLoading = false
                binding.progressLoading.visibility = View.GONE
                binding.swipeRefresh.isRefreshing = false
                renderListAndContinue()
                maybeFocusFirstTvContent()
            }
        }
    }

    private fun maybeFocusFirstTvContent() {
        if (!isTv || !pendingTvFocusOnContent) return
        pendingTvFocusOnContent = false
        binding.recyclerMedia.post {
            if (binding.layoutState.visibility == View.VISIBLE) {
                binding.btnStateAction.requestFocus()
                return@post
            }
            val firstChild = binding.recyclerMedia.getChildAt(0)
            if (firstChild != null) {
                firstChild.requestFocus()
            } else {
                focusSelectedRailTab()
            }
        }
    }

    private fun renderListAndContinue() {
        val progressMap = prefs.getAllProgress()
        val tabItems = allItems.filter { item ->
            when (currentTab) {
                TabFilter.VIDEO -> item.kind == MediaKind.VIDEO
                TabFilter.AUDIO -> item.kind == MediaKind.AUDIO
                TabFilter.ALL -> true
            }
        }

        val queryLower = searchQuery.lowercase()
        val filtered = if (queryLower.isEmpty()) {
            tabItems
        } else {
            tabItems.filter { item ->
                item.title.lowercase().contains(queryLower) ||
                    item.name.lowercase().contains(queryLower) ||
                    item.folder.lowercase().contains(queryLower)
            }
        }

        // Continue Watching card shown when search is blank and an unfinished item exists
        val continueCandidate = if (queryLower.isEmpty()) {
            tabItems.mapNotNull { item ->
                val prog = progressMap[item.progressKey] ?: return@mapNotNull null
                if (!PreferencesStore.isResumable(prog.positionMs, prog.durationMs)) return@mapNotNull null
                item to prog
            }.maxByOrNull { it.second.updatedAt }
        } else {
            null
        }
        continueAdapter.submitItem(continueCandidate?.first, continueCandidate?.second)

        val rows = filtered.map { item ->
            MediaRow(item = item, progress = progressMap[item.progressKey])
        }
        mediaAdapter.submitList(rows)
        renderState(filteredCount = filtered.size)
    }

    private fun renderState(filteredCount: Int = 0) {
        val serverUrl = prefs.getServerUrl()
        when {
            isLoading && allItems.isEmpty() -> {
                binding.layoutState.visibility = View.GONE
            }
            serverUrl.isNullOrBlank() -> {
                binding.layoutState.visibility = View.VISIBLE
                binding.tvStateMessage.setText(R.string.empty_not_connected)
                binding.btnStateAction.setText(R.string.btn_connect_pc)
                binding.btnStateAction.setOnClickListener { showConnectPcDialog(cancelable = true) }
            }
            lastLoadError != null && allItems.isEmpty() -> {
                binding.layoutState.visibility = View.VISIBLE
                binding.tvStateMessage.text =
                    "${getString(R.string.error_connect_prefix)}\n($lastLoadError)"
                binding.btnStateAction.setText(R.string.btn_retry)
                binding.btnStateAction.setOnClickListener { handleRefreshAction() }
            }
            filteredCount == 0 -> {
                binding.layoutState.visibility = View.VISIBLE
                if (searchQuery.isNotEmpty()) {
                    binding.tvStateMessage.setText(R.string.empty_search)
                    binding.btnStateAction.setText(R.string.cd_clear_search)
                    binding.btnStateAction.setOnClickListener { binding.etSearch.setText("") }
                } else {
                    binding.tvStateMessage.setText(R.string.empty_no_media)
                    binding.btnStateAction.setText(R.string.btn_retry)
                    binding.btnStateAction.setOnClickListener { handleRefreshAction() }
                }
            }
            else -> {
                binding.layoutState.visibility = View.GONE
            }
        }
    }

    private fun openMediaItem(item: MediaItem) {
        val serverUrl = prefs.getServerUrl()
        if (serverUrl.isNullOrBlank()) {
            showConnectPcDialog(cancelable = true)
            return
        }
        val ffmpeg = prefs.getServerFfmpeg()
        MediaLibraryCache.update(serverUrl, ffmpeg, allItems)
        startActivity(PlayerActivity.createIntent(this, serverUrl, ffmpeg, item))
    }

    private fun showConnectPcDialog(cancelable: Boolean) {
        val dialogView = LayoutInflater.from(this).inflate(R.layout.dialog_connect_pc, null)
        val btnDiscover = dialogView.findViewById<Button>(R.id.btnDiscoverPc)
        val layoutProgress = dialogView.findViewById<View>(R.id.layoutDiscoverProgress)
        val tvDiscoverStatus = dialogView.findViewById<TextView>(R.id.tvDiscoverStatus)
        val layoutDiscoveredList = dialogView.findViewById<LinearLayout>(R.id.layoutDiscoveredList)
        val etIp = dialogView.findViewById<EditText>(R.id.etServerIp)
        val tvError = dialogView.findViewById<TextView>(R.id.tvConnectError)

        val currentSaved = prefs.getServerUrl()
        if (!currentSaved.isNullOrBlank()) {
            etIp.setText(currentSaved.removePrefix("http://"))
        }

        val dialog = MaterialAlertDialogBuilder(this)
            .setTitle(R.string.dialog_pc_title)
            .setView(dialogView)
            .setCancelable(cancelable)
            .setPositiveButton(R.string.btn_connect, null)
            .setNegativeButton(R.string.btn_cancel, null)
            .create()

        fun testAndSaveConnection(rawInput: String) {
            val normalized = ServerClient.normalizeServerUrl(rawInput)
            if (normalized == null) {
                tvError.setText(R.string.err_invalid_ip)
                tvError.visibility = View.VISIBLE
                return
            }
            tvError.visibility = View.GONE
            val positiveBtn = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
            positiveBtn.isEnabled = false
            btnDiscover.isEnabled = false

            lifecycleScope.launch {
                try {
                    val info = ServerClient.fetchInfo(normalized)
                    prefs.setServerUrl(normalized)
                    prefs.setServerName(info.name)
                    prefs.setServerFfmpeg(info.ffmpeg)
                    refreshServerHeader()
                    dialog.dismiss()
                    if (isTv) pendingTvFocusOnContent = true
                    loadLibrary(isSwipe = false)
                } catch (e: Exception) {
                    tvError.text = getString(
                        R.string.err_connect_failed_fmt,
                        e.message ?: "Timeout"
                    )
                    tvError.visibility = View.VISIBLE
                    positiveBtn.isEnabled = true
                    btnDiscover.isEnabled = true
                }
            }
        }

        fun runDiscovery() {
            tvError.visibility = View.GONE
            tvDiscoverStatus.visibility = View.GONE
            layoutDiscoveredList.removeAllViews()
            layoutProgress.visibility = View.VISIBLE
            btnDiscover.isEnabled = false

            lifecycleScope.launch {
                val found = LanDiscovery.discover(context = this@MainActivity)
                if (!dialog.isShowing) return@launch
                layoutProgress.visibility = View.GONE
                btnDiscover.isEnabled = true

                if (found.isEmpty()) {
                    tvDiscoverStatus.setText(R.string.discover_none)
                    tvDiscoverStatus.visibility = View.VISIBLE
                } else {
                    tvDiscoverStatus.text = getString(R.string.discover_found_fmt, found.size)
                    tvDiscoverStatus.visibility = View.VISIBLE
                    for (pc in found) {
                        val rowView = LayoutInflater.from(this@MainActivity)
                            .inflate(R.layout.item_discovered_pc, layoutDiscoveredList, false)
                        rowView.findViewById<TextView>(R.id.tvPcName).text = pc.name
                        rowView.findViewById<TextView>(R.id.tvPcAddress).text =
                            "${pc.ip}:${pc.port}"
                        if (isTv) {
                            TvMode.applyFocusScale(rowView, focusedScale = 1.02f)
                        }
                        rowView.setOnClickListener {
                            etIp.setText("${pc.ip}:${pc.port}")
                            testAndSaveConnection(pc.baseUrl)
                        }
                        layoutDiscoveredList.addView(rowView)
                    }
                    if (isTv && layoutDiscoveredList.childCount > 0) {
                        layoutDiscoveredList.getChildAt(0).requestFocus()
                    }
                }
            }
        }

        btnDiscover.setOnClickListener { runDiscovery() }

        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                testAndSaveConnection(etIp.text.toString())
            }
            if (isTv || currentSaved.isNullOrBlank()) {
                runDiscovery()
            }
        }
        dialog.show()
    }

    private fun restoreCachedUpdate() {
        val cached = prefs.getCachedRelease() ?: return
        if (VersionComparator.isNewer(cached.versionName, BuildConfig.VERSION_NAME)) {
            setAvailableRelease(cached)
        } else {
            prefs.saveCachedRelease(null)
            setAvailableRelease(null)
        }
    }

    private fun checkUpdatesThrottled() {
        val now = System.currentTimeMillis()
        if (now - prefs.getLastUpdateCheckMs() < UpdateWorkScheduler.LAUNCH_THROTTLE_MS) {
            return
        }
        lifecycleScope.launch {
            when (val res = UpdateChecker.checkLatestRelease(BuildConfig.VERSION_NAME)) {
                is UpdateCheckResult.UpdateAvailable -> {
                    prefs.setLastUpdateCheckMs(System.currentTimeMillis())
                    prefs.saveCachedRelease(res.release)
                    setAvailableRelease(res.release)
                }
                is UpdateCheckResult.UpToDate -> {
                    prefs.setLastUpdateCheckMs(System.currentTimeMillis())
                    prefs.saveCachedRelease(null)
                    setAvailableRelease(null)
                }
                is UpdateCheckResult.Error -> Unit
            }
        }
    }

    private fun setAvailableRelease(release: ReleaseInfo?) {
        availableRelease = release
        if (release == null) {
            binding.viewUpdateBadge.visibility = View.GONE
            binding.viewRailUpdateBadge.visibility = View.GONE
            binding.bannerUpdate.visibility = View.GONE
            return
        }
        binding.viewUpdateBadge.visibility = View.VISIBLE
        binding.viewRailUpdateBadge.visibility = View.VISIBLE
        if (prefs.getDismissedUpdateTag() != release.tagName) {
            binding.tvUpdateBanner.text = getString(R.string.update_banner_fmt, release.versionName)
            binding.bannerUpdate.visibility = View.VISIBLE
        }
    }

    private fun launchApkInstaller(apkFile: File) {
        try {
            startActivity(UpdateInstaller.buildInstallIntent(this, apkFile))
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(
                this,
                R.string.update_tv_install_perm_guide,
                Toast.LENGTH_LONG
            ).show()
        }
    }

    private fun showUpdateDialog() {
        val dialogView = LayoutInflater.from(this).inflate(R.layout.dialog_update, null)
        val tvSummary = dialogView.findViewById<TextView>(R.id.tvUpdateSummary)
        val tvNotes = dialogView.findViewById<TextView>(R.id.tvUpdateNotes)
        val progressBar = dialogView.findViewById<ProgressBar>(R.id.progressUpdateDownload)
        val tvProgress = dialogView.findViewById<TextView>(R.id.tvUpdateProgress)

        val dialog = MaterialAlertDialogBuilder(this)
            .setTitle(R.string.dialog_update_title)
            .setView(dialogView)
            .setPositiveButton(R.string.btn_update_now, null)
            .setNegativeButton(R.string.btn_later, null)
            .create()

        var activeRelease: ReleaseInfo? = availableRelease
        var activeDownloadJob: kotlinx.coroutines.Job? = null
        dialog.setOnDismissListener {
            activeDownloadJob?.cancel()
        }

        fun bindReleaseToUi(release: ReleaseInfo?) {
            val positiveBtn = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
            if (release == null) {
                tvSummary.text = getString(R.string.update_up_to_date_fmt, BuildConfig.VERSION_NAME)
                tvNotes.visibility = View.GONE
                positiveBtn.visibility = View.GONE
            } else {
                tvSummary.text = getString(
                    R.string.update_available_fmt,
                    release.versionName,
                    BuildConfig.VERSION_NAME
                )
                if (release.releaseNotes.isNotBlank()) {
                    tvNotes.text = release.releaseNotes
                    tvNotes.visibility = View.VISIBLE
                } else {
                    tvNotes.visibility = View.GONE
                }
                positiveBtn.visibility = View.VISIBLE
                positiveBtn.isEnabled = true
                positiveBtn.setText(R.string.btn_update_now)
                if (isTv) {
                    positiveBtn.requestFocus()
                }
            }
        }

        fun startDownloadAndInstall(release: ReleaseInfo) {
            val positiveBtn = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
            positiveBtn.isEnabled = false
            progressBar.visibility = View.VISIBLE
            progressBar.isIndeterminate = false
            progressBar.progress = 0
            tvProgress.visibility = View.VISIBLE
            tvProgress.text = getString(R.string.update_downloading_fmt, 0)

            activeDownloadJob?.cancel()
            activeDownloadJob = lifecycleScope.launch {
                val result = UpdateInstaller.downloadAndVerify(
                    context = this@MainActivity,
                    release = release,
                    onProgress = { pct ->
                        progressBar.progress = pct
                        tvProgress.text = getString(R.string.update_downloading_fmt, pct)
                    },
                    onVerifying = {
                        progressBar.isIndeterminate = true
                        tvProgress.setText(R.string.update_verifying)
                    }
                )
                progressBar.isIndeterminate = false
                when (result) {
                    is DownloadAndVerifyResult.ReadyToInstall -> {
                        dialog.dismiss()
                        launchApkInstaller(result.apkFile)
                    }
                    is DownloadAndVerifyResult.NeedsInstallPermission -> {
                        pendingInstallApk = result.apkFile
                        progressBar.visibility = View.GONE
                        tvProgress.setText(
                            if (isTv) R.string.update_tv_install_perm_guide
                            else R.string.update_need_install_perm
                        )
                        positiveBtn.isEnabled = true
                        positiveBtn.setText(R.string.btn_open_settings)
                        positiveBtn.setOnClickListener {
                            try {
                                installPermissionLauncher.launch(
                                    UpdateInstaller.buildUnknownSourcesSettingsIntent(this@MainActivity)
                                )
                            } catch (_: ActivityNotFoundException) {
                                tvProgress.setText(R.string.update_tv_install_perm_guide)
                                try {
                                    startActivity(android.content.Intent(android.provider.Settings.ACTION_SETTINGS))
                                } catch (_: ActivityNotFoundException) {
                                }
                            }
                        }
                    }
                    is DownloadAndVerifyResult.Failed -> {
                        progressBar.visibility = View.GONE
                        tvProgress.text = result.message
                        positiveBtn.isEnabled = true
                        Toast.makeText(this@MainActivity, result.message, Toast.LENGTH_LONG).show()
                    }
                }
            }
        }

        dialog.setOnShowListener {
            val positiveBtn = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
            positiveBtn.setOnClickListener {
                activeRelease?.let { startDownloadAndInstall(it) }
            }

            if (activeRelease != null) {
                bindReleaseToUi(activeRelease)
            } else {
                tvSummary.setText(R.string.update_checking)
                positiveBtn.visibility = View.GONE
                lifecycleScope.launch {
                    when (val res = UpdateChecker.checkLatestRelease(BuildConfig.VERSION_NAME)) {
                        is UpdateCheckResult.UpdateAvailable -> {
                            prefs.setLastUpdateCheckMs(System.currentTimeMillis())
                            prefs.saveCachedRelease(res.release)
                            setAvailableRelease(res.release)
                            activeRelease = res.release
                            bindReleaseToUi(res.release)
                        }
                        is UpdateCheckResult.UpToDate -> {
                            prefs.setLastUpdateCheckMs(System.currentTimeMillis())
                            prefs.saveCachedRelease(null)
                            setAvailableRelease(null)
                            activeRelease = null
                            bindReleaseToUi(null)
                        }
                        is UpdateCheckResult.Error -> {
                            tvSummary.text = getString(R.string.update_check_failed_fmt, res.message)
                            positiveBtn.visibility = View.GONE
                        }
                    }
                }
            }
        }
        dialog.show()
    }
}
