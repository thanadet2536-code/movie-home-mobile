package io.homestream.app.updater

import io.homestream.app.BuildConfig
import io.homestream.app.data.ReleaseInfo
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

sealed class UpdateCheckResult {
    data class UpdateAvailable(val release: ReleaseInfo) : UpdateCheckResult()
    data class UpToDate(val currentVersion: String) : UpdateCheckResult()
    data class Error(val message: String) : UpdateCheckResult()
}

object UpdateChecker {
    private const val TIMEOUT_MS = 10_000

    fun latestReleaseApiUrl(repo: String = BuildConfig.GITHUB_REPO): String {
        return "https://api.github.com/repos/$repo/releases/latest"
    }

    suspend fun checkLatestRelease(
        currentVersionName: String = BuildConfig.VERSION_NAME,
        repo: String = BuildConfig.GITHUB_REPO
    ): UpdateCheckResult = withContext(Dispatchers.IO) {
        try {
            val url = URL(latestReleaseApiUrl(repo))
            val conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = TIMEOUT_MS
                readTimeout = TIMEOUT_MS
                setRequestProperty("Accept", "application/vnd.github+json")
                setRequestProperty("User-Agent", "HomeStream-Android/$currentVersionName")
            }
            val body = try {
                val code = conn.responseCode
                if (code == 404) {
                    return@withContext UpdateCheckResult.UpToDate(currentVersionName)
                }
                if (code !in 200..299) {
                    throw IOException("HTTP $code")
                }
                conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            } finally {
                conn.disconnect()
            }
            parseLatestReleaseJson(body, currentVersionName)
        } catch (e: Exception) {
            UpdateCheckResult.Error(e.message ?: "ไม่สามารถเชื่อมต่อ GitHub ได้")
        }
    }

    fun parseLatestReleaseJson(
        jsonString: String,
        currentVersionName: String
    ): UpdateCheckResult {
        return try {
            val obj = JSONObject(jsonString)
            if (obj.optBoolean("draft", false) || obj.optBoolean("prerelease", false)) {
                return UpdateCheckResult.UpToDate(currentVersionName)
            }
            val tagName = obj.optString("tag_name", "").trim()
            if (tagName.isEmpty()) {
                return UpdateCheckResult.UpToDate(currentVersionName)
            }
            val versionName = tagName.removePrefix("v").removePrefix("V")
            if (!VersionComparator.isNewer(versionName, currentVersionName)) {
                return UpdateCheckResult.UpToDate(currentVersionName)
            }

            val assets = obj.optJSONArray("assets")
                ?: return UpdateCheckResult.Error("ไม่พบไฟล์ใน Release ล่าสุด")

            var apkName = ""
            var apkUrl = ""
            var apkSize = 0L
            val shaAssets = mutableListOf<Pair<String, String>>()

            for (i in 0 until assets.length()) {
                val asset = assets.optJSONObject(i) ?: continue
                val name = asset.optString("name", "")
                val downloadUrl = asset.optString("browser_download_url", "")
                if (name.isBlank() || !downloadUrl.startsWith("https://", ignoreCase = true)) continue

                if (name.endsWith(".apk", ignoreCase = true) && apkUrl.isEmpty()) {
                    apkName = name
                    apkUrl = downloadUrl
                    apkSize = asset.optLong("size", 0L)
                } else if (name.endsWith(".sha256", ignoreCase = true)) {
                    shaAssets.add(name to downloadUrl)
                }
            }

            if (apkUrl.isEmpty()) {
                return UpdateCheckResult.Error("ไม่พบไฟล์ .apk ใน Release ล่าสุด")
            }

            val matchingSha = shaAssets.firstOrNull { (name, _) ->
                name.equals("$apkName.sha256", ignoreCase = true)
            } ?: shaAssets.firstOrNull { (name, _) ->
                name.endsWith(".apk.sha256", ignoreCase = true)
            } ?: shaAssets.firstOrNull()

            if (matchingSha == null) {
                return UpdateCheckResult.Error("ไม่พบไฟล์ .sha256 สำหรับตรวจสอบความปลอดภัย")
            }

            UpdateCheckResult.UpdateAvailable(
                ReleaseInfo(
                    tagName = tagName,
                    versionName = versionName,
                    releaseNotes = obj.optString("body", "").trim(),
                    htmlUrl = obj.optString("html_url", ""),
                    apkUrl = apkUrl,
                    apkName = apkName,
                    apkSize = apkSize,
                    sha256Url = matchingSha.second,
                    sha256Name = matchingSha.first
                )
            )
        } catch (e: Exception) {
            UpdateCheckResult.Error(e.message ?: "ข้อมูล Release ไม่ถูกต้อง")
        }
    }
}
