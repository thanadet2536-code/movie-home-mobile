package io.homestream.app.ui

import android.util.TypedValue
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.recyclerview.widget.RecyclerView
import io.homestream.app.R
import io.homestream.app.data.MediaItem
import io.homestream.app.data.MediaKind
import io.homestream.app.data.PlaybackProgress
import io.homestream.app.databinding.ItemContinueWatchingBinding

class ContinueWatchingAdapter(
    private val isTv: Boolean = false,
    private val onResumeClick: (MediaItem) -> Unit
) : RecyclerView.Adapter<ContinueWatchingAdapter.ViewHolder>() {

    private var entry: Pair<MediaItem, PlaybackProgress>? = null

    fun submitItem(item: MediaItem?, progress: PlaybackProgress?) {
        val next = if (item != null && progress != null) item to progress else null
        if (next == entry) return
        val hadItem = entry != null
        entry = next
        when {
            hadItem && next == null -> notifyItemRemoved(0)
            !hadItem && next != null -> notifyItemInserted(0)
            hadItem && next != null -> notifyItemChanged(0)
        }
    }

    override fun getItemCount(): Int = if (entry != null) 1 else 0

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): ViewHolder {
        val binding = ItemContinueWatchingBinding.inflate(
            LayoutInflater.from(parent.context),
            parent,
            false
        )
        return ViewHolder(binding, isTv, onResumeClick)
    }

    override fun onBindViewHolder(holder: ViewHolder, position: Int) {
        val (item, progress) = entry ?: return
        holder.bind(item, progress)
    }

    class ViewHolder(
        private val binding: ItemContinueWatchingBinding,
        isTv: Boolean,
        private val onResumeClick: (MediaItem) -> Unit
    ) : RecyclerView.ViewHolder(binding.root) {

        private var boundItem: MediaItem? = null

        init {
            binding.root.setOnClickListener {
                boundItem?.let(onResumeClick)
            }
            if (isTv) {
                binding.tvContinueTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 19f)
                binding.tvContinueSubtitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
                TvMode.applyFocusScale(binding.root, focusedScale = 1.02f)
            }
        }

        fun bind(item: MediaItem, progress: PlaybackProgress) {
            boundItem = item
            binding.tvContinueBadge.setText(
                if (item.kind == MediaKind.AUDIO) {
                    R.string.continue_listening_label
                } else {
                    R.string.continue_watching_label
                }
            )
            binding.tvContinueTitle.text = item.title

            val extLabel = item.ext.removePrefix(".").uppercase()
            val folderPart = item.folder.takeIf { it.isNotBlank() && it != "." }
            binding.tvContinueSubtitle.text = listOfNotNull(folderPart, extLabel.ifBlank { null })
                .joinToString(" • ")

            val remaining = if (progress.durationMs > progress.positionMs) {
                Formatters.formatRemainingThai(progress.durationMs - progress.positionMs)
            } else {
                ""
            }
            binding.tvContinueRemaining.text = remaining
            binding.tvContinueRemaining.visibility =
                if (remaining.isNotEmpty()) View.VISIBLE else View.GONE

            if (progress.durationMs > 0L) {
                binding.progressContinue.visibility = View.VISIBLE
                binding.progressContinue.progress =
                    Formatters.progressFractionPermille(progress.positionMs, progress.durationMs)
            } else {
                binding.progressContinue.visibility = View.GONE
            }
        }
    }
}
