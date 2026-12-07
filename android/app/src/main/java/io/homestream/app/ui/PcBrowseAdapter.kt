package io.homestream.app.ui

import android.util.TypedValue
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.core.content.ContextCompat
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import io.homestream.app.R
import io.homestream.app.data.BrowseDirEntry
import io.homestream.app.data.MediaItem
import io.homestream.app.data.MediaKind
import io.homestream.app.data.PcDriveEntry
import io.homestream.app.data.PlaybackProgress
import io.homestream.app.data.PreferencesStore
import io.homestream.app.data.SharedFolderEntry
import io.homestream.app.databinding.ItemBrowseFolderBinding
import io.homestream.app.databinding.ItemBrowseHeaderBinding
import io.homestream.app.databinding.ItemBrowseNoticeBinding
import io.homestream.app.databinding.ItemMediaBinding

sealed class PcBrowseRow {
    abstract val stableId: String

    data class SectionHeader(val id: String, val title: String) : PcBrowseRow() {
        override val stableId: String get() = "hdr:$id"
    }

    data class NoticeRow(val id: String, val message: String) : PcBrowseRow() {
        override val stableId: String get() = "notice:$id"
    }

    data class UpRow(val parentPath: String?) : PcBrowseRow() {
        override val stableId: String get() = "up:${parentPath.orEmpty()}"
    }

    data class SharedFolderRow(val folder: SharedFolderEntry) : PcBrowseRow() {
        override val stableId: String get() = "shared:${folder.path}"
    }

    data class DriveRow(val drive: PcDriveEntry) : PcBrowseRow() {
        override val stableId: String get() = "drive:${drive.path}"
    }

    data class SubDirRow(val dir: BrowseDirEntry) : PcBrowseRow() {
        override val stableId: String get() = "dir:${dir.path}"
    }

    data class MediaFileRow(val item: MediaItem, val progress: PlaybackProgress?) : PcBrowseRow() {
        override val stableId: String get() = "media:${item.progressKey}"
    }
}

class PcBrowseAdapter(
    private val isTv: Boolean = false,
    private val onNavigateUp: (String?) -> Unit,
    private val onOpenPath: (String) -> Unit,
    private val onSharedFolderLongClick: (SharedFolderEntry) -> Unit,
    private val onMediaClick: (MediaItem) -> Unit
) : ListAdapter<PcBrowseRow, RecyclerView.ViewHolder>(DiffCallback) {

    fun isFullSpan(position: Int): Boolean {
        if (position < 0 || position >= itemCount) return false
        return when (getItem(position)) {
            is PcBrowseRow.SectionHeader,
            is PcBrowseRow.NoticeRow,
            is PcBrowseRow.UpRow -> true
            else -> false
        }
    }

    override fun getItemViewType(position: Int): Int {
        return when (getItem(position)) {
            is PcBrowseRow.SectionHeader -> VIEW_HEADER
            is PcBrowseRow.NoticeRow -> VIEW_NOTICE
            is PcBrowseRow.UpRow,
            is PcBrowseRow.SharedFolderRow,
            is PcBrowseRow.DriveRow,
            is PcBrowseRow.SubDirRow -> VIEW_FOLDER
            is PcBrowseRow.MediaFileRow -> VIEW_MEDIA
        }
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): RecyclerView.ViewHolder {
        val inflater = LayoutInflater.from(parent.context)
        return when (viewType) {
            VIEW_HEADER -> HeaderViewHolder(
                ItemBrowseHeaderBinding.inflate(inflater, parent, false),
                isTv
            )
            VIEW_NOTICE -> NoticeViewHolder(
                ItemBrowseNoticeBinding.inflate(inflater, parent, false)
            )
            VIEW_FOLDER -> FolderViewHolder(
                ItemBrowseFolderBinding.inflate(inflater, parent, false),
                isTv,
                onNavigateUp,
                onOpenPath,
                onSharedFolderLongClick
            )
            else -> MediaViewHolder(
                ItemMediaBinding.inflate(inflater, parent, false),
                isTv,
                onMediaClick
            )
        }
    }

    override fun onBindViewHolder(holder: RecyclerView.ViewHolder, position: Int) {
        when (val row = getItem(position)) {
            is PcBrowseRow.SectionHeader -> (holder as HeaderViewHolder).bind(row)
            is PcBrowseRow.NoticeRow -> (holder as NoticeViewHolder).bind(row)
            is PcBrowseRow.UpRow,
            is PcBrowseRow.SharedFolderRow,
            is PcBrowseRow.DriveRow,
            is PcBrowseRow.SubDirRow -> (holder as FolderViewHolder).bind(row)
            is PcBrowseRow.MediaFileRow -> (holder as MediaViewHolder).bind(row)
        }
    }

    class HeaderViewHolder(
        private val binding: ItemBrowseHeaderBinding,
        isTv: Boolean
    ) : RecyclerView.ViewHolder(binding.root) {
        init {
            if (isTv) {
                binding.tvSectionTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
            }
        }

        fun bind(row: PcBrowseRow.SectionHeader) {
            binding.tvSectionTitle.text = row.title
        }
    }

    class NoticeViewHolder(
        private val binding: ItemBrowseNoticeBinding
    ) : RecyclerView.ViewHolder(binding.root) {
        fun bind(row: PcBrowseRow.NoticeRow) {
            binding.tvNoticeMessage.text = row.message
        }
    }

    class FolderViewHolder(
        private val binding: ItemBrowseFolderBinding,
        isTv: Boolean,
        private val onNavigateUp: (String?) -> Unit,
        private val onOpenPath: (String) -> Unit,
        private val onSharedFolderLongClick: (SharedFolderEntry) -> Unit
    ) : RecyclerView.ViewHolder(binding.root) {

        private var currentRow: PcBrowseRow? = null

        init {
            binding.root.setOnClickListener {
                when (val row = currentRow) {
                    is PcBrowseRow.UpRow -> onNavigateUp(row.parentPath)
                    is PcBrowseRow.SharedFolderRow -> onOpenPath(row.folder.path)
                    is PcBrowseRow.DriveRow -> onOpenPath(row.drive.path)
                    is PcBrowseRow.SubDirRow -> onOpenPath(row.dir.path)
                    else -> Unit
                }
            }
            binding.root.setOnLongClickListener {
                val row = currentRow
                if (row is PcBrowseRow.SharedFolderRow) {
                    onSharedFolderLongClick(row.folder)
                    true
                } else {
                    false
                }
            }
            if (isTv) {
                val density = binding.root.resources.displayMetrics.density
                binding.root.minimumHeight = (82f * density).toInt()
                binding.tvFolderTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16.5f)
                binding.tvFolderSubtitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
                TvMode.applyFocusScale(binding.root)
            }
        }

        fun bind(row: PcBrowseRow) {
            currentRow = row
            val ctx = binding.root.context
            val orange = ContextCompat.getColor(ctx, R.color.vlc_orange)
            val muted = ContextCompat.getColor(ctx, R.color.vlc_text_secondary)

            when (row) {
                is PcBrowseRow.UpRow -> {
                    binding.ivFolderIcon.setImageResource(R.drawable.ic_back)
                    binding.ivFolderIcon.setColorFilter(orange)
                    binding.tvFolderTitle.text = ctx.getString(R.string.browse_up_label)
                    binding.tvFolderSubtitle.text =
                        row.parentPath?.takeIf { it.isNotBlank() } ?: ctx.getString(R.string.browse_root_home)
                    binding.tvFolderBadge.visibility = View.GONE
                }
                is PcBrowseRow.SharedFolderRow -> {
                    val f = row.folder
                    binding.ivFolderIcon.setImageResource(R.drawable.ic_folder)
                    binding.ivFolderIcon.setColorFilter(if (f.enabled) orange else muted)
                    binding.tvFolderTitle.text = f.name
                    val exclText = if (f.excludedCount > 0) {
                        " • " + ctx.getString(R.string.browse_excluded_count_fmt, f.excludedCount)
                    } else {
                        ""
                    }
                    binding.tvFolderSubtitle.text = f.path + exclText
                    binding.tvFolderBadge.visibility = View.VISIBLE
                    binding.tvFolderBadge.setText(
                        if (f.enabled) R.string.browse_status_shown else R.string.browse_status_hidden
                    )
                    binding.tvFolderBadge.setTextColor(if (f.enabled) orange else muted)
                }
                is PcBrowseRow.DriveRow -> {
                    binding.ivFolderIcon.setImageResource(R.drawable.ic_drive)
                    binding.ivFolderIcon.setColorFilter(orange)
                    binding.tvFolderTitle.text = row.drive.label
                    binding.tvFolderSubtitle.text = row.drive.path
                    binding.tvFolderBadge.visibility = View.GONE
                }
                is PcBrowseRow.SubDirRow -> {
                    val d = row.dir
                    binding.ivFolderIcon.setImageResource(R.drawable.ic_folder)
                    binding.ivFolderIcon.setColorFilter(if (d.isExcluded) muted else orange)
                    binding.tvFolderTitle.text = d.name
                    binding.tvFolderSubtitle.text = d.path
                    when {
                        d.isExcluded -> {
                            binding.tvFolderBadge.visibility = View.VISIBLE
                            binding.tvFolderBadge.setText(R.string.browse_badge_excluded)
                            binding.tvFolderBadge.setTextColor(muted)
                        }
                        d.isShared -> {
                            binding.tvFolderBadge.visibility = View.VISIBLE
                            binding.tvFolderBadge.setText(
                                if (d.isEnabled) R.string.browse_badge_in_library else R.string.browse_status_hidden
                            )
                            binding.tvFolderBadge.setTextColor(if (d.isEnabled) orange else muted)
                        }
                        else -> {
                            binding.tvFolderBadge.visibility = View.GONE
                        }
                    }
                }
                else -> Unit
            }
        }
    }

    class MediaViewHolder(
        private val binding: ItemMediaBinding,
        isTv: Boolean,
        private val onMediaClick: (MediaItem) -> Unit
    ) : RecyclerView.ViewHolder(binding.root) {

        private var currentItem: MediaItem? = null

        init {
            binding.root.setOnClickListener {
                currentItem?.let(onMediaClick)
            }
            if (isTv) {
                val density = binding.root.resources.displayMetrics.density
                binding.root.minimumHeight = (88f * density).toInt()
                binding.tvTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
                binding.tvSubtitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13.5f)
                TvMode.applyFocusScale(binding.root)
            }
        }

        fun bind(row: PcBrowseRow.MediaFileRow) {
            val item = row.item
            currentItem = item

            binding.ivKind.setImageResource(
                if (item.kind == MediaKind.AUDIO) R.drawable.ic_music else R.drawable.ic_video
            )
            binding.tvTitle.text = item.title

            val extLabel = item.ext.removePrefix(".").uppercase()
            val sizeLabel = Formatters.formatFileSize(item.size)
            val parts = buildList {
                add(sizeLabel)
                if (extLabel.isNotBlank()) add(extLabel)
            }
            binding.tvSubtitle.text = parts.joinToString(" • ")

            binding.tvBadgeCc.visibility =
                if (item.subs.isNotEmpty()) View.VISIBLE else View.GONE

            val prog = row.progress
            if (prog != null &&
                prog.durationMs > 0L &&
                PreferencesStore.isResumable(prog.positionMs, prog.durationMs)
            ) {
                binding.progressResume.visibility = View.VISIBLE
                binding.progressResume.progress =
                    Formatters.progressFractionPermille(prog.positionMs, prog.durationMs)
            } else {
                binding.progressResume.visibility = View.GONE
            }
        }
    }

    private object DiffCallback : DiffUtil.ItemCallback<PcBrowseRow>() {
        override fun areItemsTheSame(oldItem: PcBrowseRow, newItem: PcBrowseRow): Boolean {
            return oldItem.stableId == newItem.stableId
        }

        override fun areContentsTheSame(oldItem: PcBrowseRow, newItem: PcBrowseRow): Boolean {
            return oldItem == newItem
        }
    }

    companion object {
        private const val VIEW_HEADER = 0
        private const val VIEW_NOTICE = 1
        private const val VIEW_FOLDER = 2
        private const val VIEW_MEDIA = 3
    }
}
