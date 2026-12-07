package io.homestream.app.ui

import android.util.TypedValue
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import io.homestream.app.R
import io.homestream.app.data.MediaItem
import io.homestream.app.data.MediaKind
import io.homestream.app.data.PlaybackProgress
import io.homestream.app.data.PreferencesStore
import io.homestream.app.databinding.ItemMediaBinding

data class MediaRow(
    val item: MediaItem,
    val progress: PlaybackProgress?
)

class MediaAdapter(
    private val isTv: Boolean = false,
    private val onClick: (MediaItem) -> Unit
) : ListAdapter<MediaRow, MediaAdapter.ViewHolder>(DiffCallback) {

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): ViewHolder {
        val binding = ItemMediaBinding.inflate(
            LayoutInflater.from(parent.context),
            parent,
            false
        )
        return ViewHolder(binding, isTv, onClick)
    }

    override fun onBindViewHolder(holder: ViewHolder, position: Int) {
        holder.bind(getItem(position))
    }

    class ViewHolder(
        private val binding: ItemMediaBinding,
        isTv: Boolean,
        private val onClick: (MediaItem) -> Unit
    ) : RecyclerView.ViewHolder(binding.root) {

        private var currentItem: MediaItem? = null

        init {
            binding.root.setOnClickListener {
                currentItem?.let(onClick)
            }
            if (isTv) {
                val density = binding.root.resources.displayMetrics.density
                binding.root.minimumHeight = (88f * density).toInt()
                binding.tvTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
                binding.tvSubtitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13.5f)
                TvMode.applyFocusScale(binding.root)
            }
        }

        fun bind(row: MediaRow) {
            val item = row.item
            currentItem = item

            binding.ivKind.setImageResource(
                if (item.kind == MediaKind.AUDIO) R.drawable.ic_music else R.drawable.ic_video
            )
            binding.tvTitle.text = item.title

            val extLabel = item.ext.removePrefix(".").uppercase()
            val sizeLabel = Formatters.formatFileSize(item.size)
            val parts = buildList {
                if (item.folder.isNotBlank() && item.folder != ".") add(item.folder)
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

    private object DiffCallback : DiffUtil.ItemCallback<MediaRow>() {
        override fun areItemsTheSame(oldItem: MediaRow, newItem: MediaRow): Boolean {
            return oldItem.item.progressKey == newItem.item.progressKey
        }

        override fun areContentsTheSame(oldItem: MediaRow, newItem: MediaRow): Boolean {
            return oldItem == newItem
        }
    }
}
