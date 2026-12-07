package io.homestream.app.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.net.URLEncoder
import java.security.MessageDigest

object ServerClient {
    const val DEFAULT_PORT = 8765
    private const val CONNECT_TIMEOUT_MS = 6000
    private const val READ_TIMEOUT_MS = 12000

    fun normalizeServerUrl(raw: String): String? {
        val trimmed = raw.trim().trimEnd('/')
        if (trimmed.isEmpty()) return null
        if (trimmed.any { it.isWhitespace() }) return null

        val withScheme = when {
            trimmed.startsWith("http://", ignoreCase = true) ->
                "http://" + trimmed.substring(7)
            trimmed.startsWith("https://", ignoreCase = true) ->
                "https://" + trimmed.substring(8)
            trimmed.contains("://") -> return null
            else -> "http://$trimmed"
        }

        val uri = try {
            URI(withScheme)
        } catch (_: Exception) {
            return null
        }

        val scheme = uri.scheme?.lowercase() ?: return null
        if (scheme != "http" && scheme != "https") return null

        val host = uri.host ?: return null
        if (host.isBlank()) return null

        // Check if an explicit invalid port was given in authority
        val authority = uri.rawAuthority ?: return null
        if (authority.contains("@")) return null

        val portFromAuthority = extractExplicitPort(authority)
        if (portFromAuthority == INVALID_PORT) return null

        val effectivePort = when {
            uri.port > 0 -> uri.port
            portFromAuthority > 0 -> portFromAuthority
            else -> DEFAULT_PORT
        }

        if (effectivePort !in 1..65535) return null
        val formattedHost = if (host.contains(":") && !host.startsWith("[")) "[$host]" else host
        return "$scheme://$formattedHost:$effectivePort"
    }

    private const val NO_PORT = -1
    private const val INVALID_PORT = -2

    private fun extractExplicitPort(authority: String): Int {
        val afterBracket = if (authority.startsWith("[")) {
            val endBracket = authority.indexOf(']')
            if (endBracket < 0) return INVALID_PORT
            authority.substring(endBracket + 1)
        } else {
            val colonCount = authority.count { it == ':' }
            if (colonCount == 0) return NO_PORT
            if (colonCount > 1) return INVALID_PORT
            authority.substring(authority.indexOf(':'))
        }
        if (afterBracket.isEmpty()) return NO_PORT
        if (!afterBracket.startsWith(":")) return INVALID_PORT
        val portStr = afterBracket.substring(1)
        val parsed = portStr.toIntOrNull() ?: return INVALID_PORT
        return if (parsed in 1..65535) parsed else INVALID_PORT
    }

    fun buildInfoUrl(baseUrl: String): String = "${baseUrl.trimEnd('/')}/api/info"

    fun buildListUrl(baseUrl: String): String = "${baseUrl.trimEnd('/')}/api/list"

    fun buildStreamUrl(baseUrl: String, mediaPath: String, transcode: Boolean = false): String {
        val encoded = encodeQueryParam(mediaPath)
        val suffix = if (transcode) "&transcode=1" else ""
        return "${baseUrl.trimEnd('/')}/stream?path=$encoded$suffix"
    }

    fun buildSubtitleUrl(baseUrl: String, subtitlePath: String): String {
        val encoded = encodeQueryParam(subtitlePath)
        return "${baseUrl.trimEnd('/')}/subtitle?path=$encoded"
    }

    fun encodeQueryParam(value: String): String {
        return URLEncoder.encode(value, "UTF-8").replace("+", "%20")
    }

    fun parseInfoJson(jsonString: String): ServerInfo {
        val obj = JSONObject(jsonString)
        val counts = obj.optJSONObject("counts")
        return ServerInfo(
            name = obj.optString("name", "HomeStream PC"),
            version = obj.optString("version", "0.1.0"),
            port = obj.optInt("port", DEFAULT_PORT),
            folders = obj.optInt("folders", 0),
            videoCount = counts?.optInt("video", 0) ?: 0,
            audioCount = counts?.optInt("audio", 0) ?: 0,
            ffmpeg = obj.optBoolean("ffmpeg", false)
        )
    }

    fun parseListJson(jsonString: String): List<MediaItem> {
        val arr = JSONArray(jsonString)
        val result = ArrayList<MediaItem>(arr.length())
        for (i in 0 until arr.length()) {
            val obj = arr.optJSONObject(i) ?: continue
            val parsed = MediaItem.fromJson(obj)
            if (parsed.path.isBlank()) continue
            val itemWithId = if (parsed.id.isBlank()) {
                parsed.copy(id = sha1Hex(parsed.path))
            } else {
                parsed
            }
            result.add(itemWithId)
        }
        return result
    }

    suspend fun fetchInfo(baseUrl: String): ServerInfo = withContext(Dispatchers.IO) {
        val body = httpGet(buildInfoUrl(baseUrl))
        parseInfoJson(body)
    }

    suspend fun fetchList(baseUrl: String): List<MediaItem> = withContext(Dispatchers.IO) {
        val body = httpGet(buildListUrl(baseUrl))
        parseListJson(body)
    }

    private fun httpGet(urlString: String): String {
        val conn = (URL(urlString).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = CONNECT_TIMEOUT_MS
            readTimeout = READ_TIMEOUT_MS
            setRequestProperty("Accept", "application/json")
        }
        return try {
            val code = conn.responseCode
            if (code !in 200..299) {
                throw IOException("HTTP $code")
            }
            conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
        } finally {
            conn.disconnect()
        }
    }

    private fun sha1Hex(input: String): String {
        val digest = MessageDigest.getInstance("SHA-1").digest(input.toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }
}
