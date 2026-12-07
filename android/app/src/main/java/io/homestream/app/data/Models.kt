package io.homestream.app.data

import org.json.JSONArray
import org.json.JSONObject

enum class MediaKind {
    VIDEO,
    AUDIO;

    companion object {
        fun fromWire(value: String): MediaKind {
            return if (value.equals("audio", ignoreCase = true)) AUDIO else VIDEO
        }
    }
}

data class SubtitleTrack(
    val path: String,
    val label: String,
    val lang: String,
    val ext: String
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("path", path)
        put("label", label)
        put("lang", lang)
        put("ext", ext)
    }

    companion object {
        fun fromJson(obj: JSONObject): SubtitleTrack {
            return SubtitleTrack(
                path = obj.optString("path", ""),
                label = obj.optString("label", obj.optString("name", "Sub")),
                lang = obj.optString("lang", "und"),
                ext = obj.optString("ext", ".srt")
            )
        }
    }
}

data class MediaItem(
    val id: String,
    val name: String,
    val title: String,
    val path: String,
    val kind: MediaKind,
    val ext: String,
    val size: Long,
    val mtime: Long,
    val folder: String,
    val root: String,
    val subs: List<SubtitleTrack>
) {
    val progressKey: String
        get() = id.ifBlank { path }

    fun toJson(): JSONObject = JSONObject().apply {
        put("id", id)
        put("name", name)
        put("title", title)
        put("path", path)
        put("kind", if (kind == MediaKind.AUDIO) "audio" else "video")
        put("ext", ext)
        put("size", size)
        put("mtime", mtime)
        put("folder", folder)
        put("root", root)
        put("subs", JSONArray().apply { subs.forEach { put(it.toJson()) } })
    }

    companion object {
        fun fromJson(obj: JSONObject): MediaItem {
            val name = obj.optString("name", "")
            val rawTitle = obj.optString("title", "")
            val title = rawTitle.ifBlank { name.substringBeforeLast('.', name) }
            val path = obj.optString("path", "")
            val ext = obj.optString("ext", "").ifBlank {
                val dot = name.lastIndexOf('.')
                if (dot >= 0) name.substring(dot).lowercase() else ""
            }
            val subsArray = obj.optJSONArray("subs")
            val subsList = buildList {
                if (subsArray != null) {
                    for (i in 0 until subsArray.length()) {
                        val subObj = subsArray.optJSONObject(i) ?: continue
                        val subPath = subObj.optString("path", "")
                        if (subPath.isNotBlank()) {
                            add(SubtitleTrack.fromJson(subObj))
                        }
                    }
                }
            }
            return MediaItem(
                id = obj.optString("id", ""),
                name = name,
                title = title,
                path = path,
                kind = MediaKind.fromWire(obj.optString("kind", "video")),
                ext = ext,
                size = obj.optLong("size", 0L),
                mtime = obj.optLong("mtime", 0L),
                folder = obj.optString("folder", "."),
                root = obj.optString("root", ""),
                subs = subsList
            )
        }
    }
}

data class ServerInfo(
    val name: String,
    val version: String,
    val port: Int,
    val folders: Int,
    val videoCount: Int,
    val audioCount: Int,
    val ffmpeg: Boolean,
    val allowPcBrowse: Boolean = false
)

data class SharedFolderEntry(
    val path: String,
    val name: String,
    val enabled: Boolean,
    val exists: Boolean = true,
    val excluded: List<String> = emptyList(),
    val excludedCount: Int = 0
) {
    companion object {
        fun fromJson(obj: JSONObject): SharedFolderEntry {
            val path = obj.optString("path", "")
            val rawName = obj.optString("name", "")
            val name = rawName.ifBlank {
                path.trimEnd('\\', '/').substringAfterLast('\\').substringAfterLast('/').ifBlank { path }
            }
            val exclArr = obj.optJSONArray("excluded")
            val exclList = buildList {
                if (exclArr != null) {
                    for (i in 0 until exclArr.length()) {
                        val s = exclArr.optString(i, "")
                        if (s.isNotBlank()) add(s)
                    }
                }
            }
            val count = if (obj.has("excludedCount")) obj.optInt("excludedCount", exclList.size) else exclList.size
            return SharedFolderEntry(
                path = path,
                name = name,
                enabled = obj.optBoolean("enabled", true),
                exists = obj.optBoolean("exists", true),
                excluded = exclList,
                excludedCount = count
            )
        }
    }
}

data class PcDriveEntry(
    val name: String,
    val path: String,
    val label: String
) {
    companion object {
        fun fromJson(obj: JSONObject): PcDriveEntry {
            val path = obj.optString("path", "")
            val name = obj.optString("name", path)
            val label = obj.optString("label", name).ifBlank { path }
            return PcDriveEntry(name = name, path = path, label = label)
        }
    }
}

data class BrowseDirEntry(
    val name: String,
    val path: String,
    val isShared: Boolean = false,
    val isEnabled: Boolean = false,
    val isExcluded: Boolean = false
) {
    companion object {
        fun fromJson(obj: JSONObject): BrowseDirEntry {
            val path = obj.optString("path", "")
            val name = obj.optString("name", path)
            return BrowseDirEntry(
                name = name,
                path = path,
                isShared = obj.optBoolean("isShared", false),
                isEnabled = obj.optBoolean("isEnabled", false),
                isExcluded = obj.optBoolean("isExcluded", false)
            )
        }
    }
}

data class BrowseResponse(
    val mode: String,
    val allowPcBrowse: Boolean,
    val path: String,
    val parent: String?,
    val isShared: Boolean,
    val isEnabled: Boolean,
    val isExcluded: Boolean,
    val sharedRoot: String?,
    val folders: List<SharedFolderEntry>,
    val drives: List<PcDriveEntry>,
    val dirs: List<BrowseDirEntry>,
    val items: List<MediaItem>
) {
    companion object {
        fun fromJson(obj: JSONObject): BrowseResponse {
            val foldersArr = obj.optJSONArray("folders")
            val folders = buildList {
                if (foldersArr != null) {
                    for (i in 0 until foldersArr.length()) {
                        val entryObj = foldersArr.optJSONObject(i) ?: continue
                        val parsed = SharedFolderEntry.fromJson(entryObj)
                        if (parsed.path.isNotBlank()) add(parsed)
                    }
                }
            }
            val drivesArr = obj.optJSONArray("drives")
            val drives = buildList {
                if (drivesArr != null) {
                    for (i in 0 until drivesArr.length()) {
                        val entryObj = drivesArr.optJSONObject(i) ?: continue
                        val parsed = PcDriveEntry.fromJson(entryObj)
                        if (parsed.path.isNotBlank()) add(parsed)
                    }
                }
            }
            val dirsArr = obj.optJSONArray("dirs")
            val dirs = buildList {
                if (dirsArr != null) {
                    for (i in 0 until dirsArr.length()) {
                        val entryObj = dirsArr.optJSONObject(i) ?: continue
                        val parsed = BrowseDirEntry.fromJson(entryObj)
                        if (parsed.path.isNotBlank()) add(parsed)
                    }
                }
            }
            val itemsArr = obj.optJSONArray("items")
            val items = buildList {
                if (itemsArr != null) {
                    for (i in 0 until itemsArr.length()) {
                        val itemObj = itemsArr.optJSONObject(i) ?: continue
                        val parsed = MediaItem.fromJson(itemObj)
                        if (parsed.path.isNotBlank()) add(parsed)
                    }
                }
            }
            val rawParent = if (obj.isNull("parent")) null else obj.optString("parent", "").ifBlank { null }
            val rawSharedRoot = if (obj.isNull("sharedRoot")) null else obj.optString("sharedRoot", "").ifBlank { null }
            return BrowseResponse(
                mode = obj.optString("mode", "home"),
                allowPcBrowse = obj.optBoolean("allow_pc_browse", false),
                path = obj.optString("path", ""),
                parent = rawParent,
                isShared = obj.optBoolean("isShared", false),
                isEnabled = obj.optBoolean("isEnabled", false),
                isExcluded = obj.optBoolean("isExcluded", false),
                sharedRoot = rawSharedRoot,
                folders = folders,
                drives = drives,
                dirs = dirs,
                items = items
            )
        }
    }
}

data class DiscoveredServer(
    val name: String,
    val ip: String,
    val port: Int,
    val version: String,
    val baseUrl: String
)

data class PlaybackProgress(
    val key: String,
    val positionMs: Long,
    val durationMs: Long,
    val updatedAt: Long
)

data class ReleaseInfo(
    val tagName: String,
    val versionName: String,
    val releaseNotes: String,
    val htmlUrl: String,
    val apkUrl: String,
    val apkName: String,
    val apkSize: Long,
    val sha256Url: String,
    val sha256Name: String
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("tagName", tagName)
        put("versionName", versionName)
        put("releaseNotes", releaseNotes)
        put("htmlUrl", htmlUrl)
        put("apkUrl", apkUrl)
        put("apkName", apkName)
        put("apkSize", apkSize)
        put("sha256Url", sha256Url)
        put("sha256Name", sha256Name)
    }

    companion object {
        fun fromJson(obj: JSONObject): ReleaseInfo? {
            val tagName = obj.optString("tagName", "")
            val versionName = obj.optString("versionName", "")
            val apkUrl = obj.optString("apkUrl", "")
            val sha256Url = obj.optString("sha256Url", "")
            if (tagName.isBlank() || versionName.isBlank() || apkUrl.isBlank() || sha256Url.isBlank()) {
                return null
            }
            return ReleaseInfo(
                tagName = tagName,
                versionName = versionName,
                releaseNotes = obj.optString("releaseNotes", ""),
                htmlUrl = obj.optString("htmlUrl", ""),
                apkUrl = apkUrl,
                apkName = obj.optString("apkName", "HomeStream.apk"),
                apkSize = obj.optLong("apkSize", 0L),
                sha256Url = sha256Url,
                sha256Name = obj.optString("sha256Name", "HomeStream.apk.sha256")
            )
        }
    }
}

/**
 * In-memory holder for the active media list so large playlists do not exceed Binder Intent limits.
 */
object MediaLibraryCache {
    @Volatile
    var serverUrl: String = ""
        private set

    @Volatile
    var ffmpegAvailable: Boolean = false
        private set

    @Volatile
    var items: List<MediaItem> = emptyList()
        private set

    fun update(serverUrl: String, ffmpegAvailable: Boolean, items: List<MediaItem>) {
        this.serverUrl = serverUrl
        this.ffmpegAvailable = ffmpegAvailable
        this.items = items
    }
}
