package io.homestream.app.updater

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import androidx.core.content.FileProvider
import io.homestream.app.data.ReleaseInfo
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

sealed class DownloadAndVerifyResult {
    data class ReadyToInstall(val apkFile: File) : DownloadAndVerifyResult()
    data class NeedsInstallPermission(val apkFile: File) : DownloadAndVerifyResult()
    data class Failed(val message: String) : DownloadAndVerifyResult()
}

object UpdateInstaller {
    private const val CONNECT_TIMEOUT_MS = 12_000
    private const val READ_TIMEOUT_MS = 30_000
    private const val MAX_SHA_FILE_BYTES = 64 * 1024

    suspend fun downloadAndVerify(
        context: Context,
        release: ReleaseInfo,
        onProgress: (percent: Int) -> Unit,
        onVerifying: () -> Unit
    ): DownloadAndVerifyResult = withContext(Dispatchers.IO) {
        val updatesDir = File(context.cacheDir, "updates").apply { mkdirs() }
        // Clean stale APKs from previous attempts
        updatesDir.listFiles()?.forEach { old ->
            if (old.isFile) old.delete()
        }

        val safeFileName = release.apkName
            .replace(Regex("[^A-Za-z0-9._-]"), "_")
            .ifBlank { "HomeStream-update.apk" }
        val targetApk = File(updatesDir, safeFileName)

        try {
            val shaContent = fetchText(release.sha256Url, MAX_SHA_FILE_BYTES)
            val expectedSha256 = ApkVerifier.parseSha256File(shaContent)
                ?: return@withContext DownloadAndVerifyResult.Failed(
                    "ไฟล์ .sha256 จาก GitHub ไม่ถูกต้อง"
                )

            val mainHandler = Handler(Looper.getMainLooper())
            downloadFile(release.apkUrl, targetApk, release.apkSize) { pct ->
                mainHandler.post { onProgress(pct) }
            }

            withContext(Dispatchers.Main) {
                onVerifying()
            }

            when (val outcome = ApkVerifier.verifyApk(context, targetApk, expectedSha256)) {
                is VerificationOutcome.Valid -> {
                    if (context.packageManager.canRequestPackageInstalls()) {
                        DownloadAndVerifyResult.ReadyToInstall(targetApk)
                    } else {
                        DownloadAndVerifyResult.NeedsInstallPermission(targetApk)
                    }
                }
                is VerificationOutcome.Invalid -> {
                    targetApk.delete()
                    DownloadAndVerifyResult.Failed(outcome.reason)
                }
            }
        } catch (e: Exception) {
            targetApk.delete()
            DownloadAndVerifyResult.Failed(e.message ?: "ดาวน์โหลดไฟล์อัปเดตไม่สำเร็จ")
        }
    }

    fun buildInstallIntent(context: Context, apkFile: File): Intent {
        val uri = FileProvider.getUriForFile(
            context,
            "${context.packageName}.fileprovider",
            apkFile
        )
        return Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
    }

    fun buildUnknownSourcesSettingsIntent(context: Context): Intent {
        return Intent(
            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
            Uri.parse("package:${context.packageName}")
        )
    }

    private fun fetchText(urlString: String, maxBytes: Int): String {
        val conn = openConnection(urlString)
        return try {
            val code = conn.responseCode
            if (code !in 200..299) {
                throw IOException("ดาวน์โหลด SHA-256 ไม่สำเร็จ (HTTP $code)")
            }
            val bytes = conn.inputStream.use { input ->
                val out = ByteArray(maxBytes)
                var total = 0
                while (total < maxBytes) {
                    val read = input.read(out, total, maxBytes - total)
                    if (read <= 0) break
                    total += read
                }
                out.copyOf(total)
            }
            String(bytes, Charsets.UTF_8)
        } finally {
            conn.disconnect()
        }
    }

    private fun downloadFile(
        urlString: String,
        target: File,
        fallbackLength: Long,
        onProgress: (Int) -> Unit
    ) {
        val conn = openConnection(urlString)
        try {
            val code = conn.responseCode
            if (code !in 200..299) {
                throw IOException("ดาวน์โหลด APK ไม่สำเร็จ (HTTP $code)")
            }
            val totalBytes = conn.contentLengthLong.takeIf { it > 0L } ?: fallbackLength
            var downloaded = 0L
            var lastReportedPct = -1

            conn.inputStream.use { input ->
                target.outputStream().use { output ->
                    val buf = ByteArray(16 * 1024)
                    while (true) {
                        val read = input.read(buf)
                        if (read <= 0) break
                        output.write(buf, 0, read)
                        downloaded += read
                        if (totalBytes > 0L) {
                            val pct = ((downloaded * 100L) / totalBytes).toInt().coerceIn(0, 100)
                            if (pct != lastReportedPct) {
                                lastReportedPct = pct
                                onProgress(pct)
                            }
                        }
                    }
                    output.flush()
                }
            }
            onProgress(100)
        } finally {
            conn.disconnect()
        }
    }

    private fun openConnection(urlString: String): HttpURLConnection {
        return (URL(urlString).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            instanceFollowRedirects = true
            connectTimeout = CONNECT_TIMEOUT_MS
            readTimeout = READ_TIMEOUT_MS
            setRequestProperty("User-Agent", "HomeStream-Android")
        }
    }
}
