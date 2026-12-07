package io.homestream.app

import io.homestream.app.data.LanDiscovery
import io.homestream.app.data.MediaKind
import io.homestream.app.data.PreferencesStore
import io.homestream.app.data.ServerClient
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ServerClientTest {

    @Test
    fun normalizeServerUrl_acceptsBareIpAndPortVariants() {
        assertEquals("http://192.168.1.10:8765", ServerClient.normalizeServerUrl("192.168.1.10"))
        assertEquals("http://192.168.1.10:8765", ServerClient.normalizeServerUrl("  192.168.1.10  "))
        assertEquals("http://192.168.1.10:8765", ServerClient.normalizeServerUrl("192.168.1.10:8765"))
        assertEquals("http://192.168.1.10:9000", ServerClient.normalizeServerUrl("192.168.1.10:9000"))
        assertEquals("http://192.168.1.10:8765", ServerClient.normalizeServerUrl("http://192.168.1.10/"))
        assertEquals("http://192.168.1.10:8080", ServerClient.normalizeServerUrl("HTTP://192.168.1.10:8080/"))
        assertEquals("https://media.local:8443", ServerClient.normalizeServerUrl("https://media.local:8443"))
        assertEquals("http://[::1]:8765", ServerClient.normalizeServerUrl("[::1]"))
        assertEquals("http://[::1]:9123", ServerClient.normalizeServerUrl("[::1]:9123"))
    }

    @Test
    fun normalizeServerUrl_rejectsInvalidInputs() {
        assertNull(ServerClient.normalizeServerUrl(""))
        assertNull(ServerClient.normalizeServerUrl("   "))
        assertNull(ServerClient.normalizeServerUrl("http://"))
        assertNull(ServerClient.normalizeServerUrl("ftp://192.168.1.10:8765"))
        assertNull(ServerClient.normalizeServerUrl("192.168.1.10:0"))
        assertNull(ServerClient.normalizeServerUrl("192.168.1.10:99999"))
        assertNull(ServerClient.normalizeServerUrl("192.168.1.10:abc"))
        assertNull(ServerClient.normalizeServerUrl("192.168.1.10 extra"))
    }

    @Test
    fun buildStreamAndSubtitleUrls_encodePathsSafely() {
        val base = "http://192.168.1.10:8765"
        val streamUrl = ServerClient.buildStreamUrl(base, "D:\\หนัง\\My Movie + 1.mkv")
        assertTrue(streamUrl.startsWith("http://192.168.1.10:8765/stream?path="))
        assertFalse(streamUrl.contains(" "))
        assertTrue(streamUrl.contains("%2B"))
        assertFalse(streamUrl.contains("&transcode=1"))

        val transcodeUrl = ServerClient.buildStreamUrl(base, "/movies/a.mkv", transcode = true)
        assertEquals(
            "http://192.168.1.10:8765/stream?path=%2Fmovies%2Fa.mkv&transcode=1",
            transcodeUrl
        )

        val subUrl = ServerClient.buildSubtitleUrl(base, "/movies/a.th.srt")
        assertEquals(
            "http://192.168.1.10:8765/subtitle?path=%2Fmovies%2Fa.th.srt",
            subUrl
        )
    }

    @Test
    fun parseInfoJson_parsesCountsAndFfmpeg() {
        val raw = """
            {
              "name": "LIVING-ROOM-PC",
              "version": "0.1.0",
              "port": 8765,
              "folders": 2,
              "counts": {"video": 14, "audio": 29},
              "ffmpeg": true
            }
        """.trimIndent()

        val info = ServerClient.parseInfoJson(raw)
        assertEquals("LIVING-ROOM-PC", info.name)
        assertEquals("0.1.0", info.version)
        assertEquals(8765, info.port)
        assertEquals(2, info.folders)
        assertEquals(14, info.videoCount)
        assertEquals(29, info.audioCount)
        assertTrue(info.ffmpeg)
    }

    @Test
    fun parseListJson_parsesVideosAudioAndSubtitles() {
        val raw = """
            [
              {
                "id": "abc123",
                "name": "Dune.2021.mkv",
                "title": "Dune.2021",
                "path": "D:\\Movies\\Dune.2021.mkv",
                "kind": "video",
                "ext": ".mkv",
                "size": 4500000000,
                "mtime": 1700000100,
                "folder": "Sci-Fi",
                "root": "D:\\Movies",
                "subs": [
                  {"path": "D:\\Movies\\Dune.2021.th.srt", "label": "ไทย (.srt)", "lang": "th", "ext": ".srt"},
                  {"path": "D:\\Movies\\Dune.2021.en.vtt", "label": "EN (.vtt)", "lang": "en", "ext": ".vtt"}
                ]
              },
              {
                "id": "",
                "name": "Track01.flac",
                "title": "",
                "path": "D:\\Music\\Track01.flac",
                "kind": "audio",
                "ext": ".flac",
                "size": 32000000,
                "mtime": 1700000200,
                "folder": ".",
                "root": "D:\\Music",
                "subs": []
              }
            ]
        """.trimIndent()

        val items = ServerClient.parseListJson(raw)
        assertEquals(2, items.size)

        val movie = items[0]
        assertEquals("abc123", movie.id)
        assertEquals(MediaKind.VIDEO, movie.kind)
        assertEquals("Dune.2021", movie.title)
        assertEquals(4500000000L, movie.size)
        assertEquals("Sci-Fi", movie.folder)
        assertEquals(2, movie.subs.size)
        assertEquals("th", movie.subs[0].lang)
        assertEquals(".srt", movie.subs[0].ext)

        val song = items[1]
        assertEquals(MediaKind.AUDIO, song.kind)
        assertEquals("Track01", song.title)
        assertTrue(song.id.isNotBlank())
    }

    @Test
    fun parseDiscoveryResponse_parsesValidHomeStreamPayload() {
        val raw = """{"service":"homestream","name":"HOME-PC","port":8765,"version":"0.1.0"}"""
        val server = LanDiscovery.parseDiscoveryResponse(raw, "192.168.1.42")
        assertNotNull(server)
        assertEquals("HOME-PC", server!!.name)
        assertEquals("192.168.1.42", server.ip)
        assertEquals(8765, server.port)
        assertEquals("http://192.168.1.42:8765", server.baseUrl)

        val other = LanDiscovery.parseDiscoveryResponse("""{"service":"other"}""", "192.168.1.99")
        assertNull(other)
    }

    @Test
    fun resumeRules_respectMinThresholdAndFinishedRatio() {
        assertFalse(PreferencesStore.isResumable(4_000L, 120_000L))
        assertTrue(PreferencesStore.isResumable(6_000L, 120_000L))
        assertTrue(PreferencesStore.isResumable(100_000L, 120_000L))
        assertFalse(PreferencesStore.isResumable(115_000L, 120_000L)) // >95% & <10s left
        assertTrue(PreferencesStore.shouldClearAsFinished(96_000L, 100_000L))
        assertFalse(PreferencesStore.shouldClearAsFinished(50_000L, 100_000L))
    }

    @Test
    fun buildBrowseUrl_encodesOptionalPathSafely() {
        val base = "http://192.168.1.10:8765/"
        assertEquals("http://192.168.1.10:8765/api/browse", ServerClient.buildBrowseUrl(base, null))
        assertEquals("http://192.168.1.10:8765/api/browse", ServerClient.buildBrowseUrl(base, ""))
        val encoded = ServerClient.buildBrowseUrl(base, "E:\\หนัง\\My Movie")
        assertTrue(encoded.startsWith("http://192.168.1.10:8765/api/browse?path="))
        assertFalse(encoded.contains(" "))
    }

    @Test
    fun parseBrowseJson_parsesHomeAndDirectoryModes() {
        val homeRaw = """
            {
              "mode": "home",
              "allow_pc_browse": true,
              "path": "",
              "parent": null,
              "folders": [
                {"path": "E:\\nung", "name": "nung", "enabled": true, "exists": true, "excluded": ["E:\\nung\\sub"], "excludedCount": 1},
                {"path": "C:\\Users\\Admin\\Videos", "name": "Videos", "enabled": false, "exists": true, "excluded": [], "excludedCount": 0}
              ],
              "drives": [
                {"name": "C:", "path": "C:\\", "label": "ไดรฟ์ C:"},
                {"name": "E:", "path": "E:\\", "label": "ไดรฟ์ E: (Data)"}
              ],
              "dirs": [],
              "items": []
            }
        """.trimIndent()

        val home = ServerClient.parseBrowseJson(homeRaw)
        assertEquals("home", home.mode)
        assertTrue(home.allowPcBrowse)
        assertNull(home.parent)
        assertEquals(2, home.folders.size)
        assertTrue(home.folders[0].enabled)
        assertEquals(1, home.folders[0].excludedCount)
        assertFalse(home.folders[1].enabled)
        assertEquals(2, home.drives.size)
        assertEquals("E:\\", home.drives[1].path)

        val dirRaw = """
            {
              "mode": "dir",
              "allow_pc_browse": true,
              "path": "E:\\nung\\หนังโหลด",
              "parent": "E:\\nung",
              "isShared": false,
              "isEnabled": false,
              "isExcluded": true,
              "sharedRoot": "E:\\nung",
              "folders": [],
              "drives": [],
              "dirs": [
                {"name": "Sub1", "path": "E:\\nung\\หนังโหลด\\Sub1", "isShared": false, "isEnabled": false, "isExcluded": false}
              ],
              "items": [
                {
                  "id": "",
                  "name": "Clip.mp4",
                  "title": "Clip",
                  "path": "E:\\nung\\หนังโหลด\\Clip.mp4",
                  "kind": "video",
                  "ext": ".mp4",
                  "size": 12345,
                  "mtime": 1700000000,
                  "folder": "หนังโหลด",
                  "root": "E:\\nung",
                  "subs": []
                }
              ]
            }
        """.trimIndent()

        val dir = ServerClient.parseBrowseJson(dirRaw)
        assertEquals("dir", dir.mode)
        assertEquals("E:\\nung", dir.parent)
        assertFalse(dir.isShared)
        assertTrue(dir.isExcluded)
        assertEquals("E:\\nung", dir.sharedRoot)
        assertEquals(1, dir.dirs.size)
        assertEquals(1, dir.items.size)
        assertEquals("Clip", dir.items[0].title)
        assertTrue(dir.items[0].id.isNotBlank())
    }
}
