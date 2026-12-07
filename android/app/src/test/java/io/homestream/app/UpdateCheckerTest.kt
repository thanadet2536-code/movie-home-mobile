package io.homestream.app

import io.homestream.app.updater.UpdateCheckResult
import io.homestream.app.updater.UpdateChecker
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class UpdateCheckerTest {

    @Test
    fun parseLatestReleaseJson_findsMatchingApkAndSha256() {
        val json = """
            {
              "tag_name": "v0.2.0",
              "draft": false,
              "prerelease": false,
              "body": "เพิ่มรองรับเสียง 5.1",
              "html_url": "https://github.com/thanadet2536-code/movie-home-mobile/releases/tag/v0.2.0",
              "assets": [
                {
                  "name": "movie-home-mobile-v0.2.0.apk",
                  "size": 12345678,
                  "browser_download_url": "https://github.com/thanadet2536-code/movie-home-mobile/releases/download/v0.2.0/movie-home-mobile-v0.2.0.apk"
                },
                {
                  "name": "movie-home-mobile-v0.2.0.apk.sha256",
                  "size": 98,
                  "browser_download_url": "https://github.com/thanadet2536-code/movie-home-mobile/releases/download/v0.2.0/movie-home-mobile-v0.2.0.apk.sha256"
                }
              ]
            }
        """.trimIndent()

        val result = UpdateChecker.parseLatestReleaseJson(json, "0.1.0")
        assertTrue(result is UpdateCheckResult.UpdateAvailable)
        val release = (result as UpdateCheckResult.UpdateAvailable).release
        assertEquals("v0.2.0", release.tagName)
        assertEquals("0.2.0", release.versionName)
        assertEquals("movie-home-mobile-v0.2.0.apk", release.apkName)
        assertEquals("movie-home-mobile-v0.2.0.apk.sha256", release.sha256Name)
    }

    @Test
    fun parseLatestReleaseJson_skipsPrereleaseAndMissingSha256() {
        val prereleaseJson = """
            {
              "tag_name": "v0.3.0",
              "draft": false,
              "prerelease": true,
              "assets": []
            }
        """.trimIndent()
        assertTrue(
            UpdateChecker.parseLatestReleaseJson(prereleaseJson, "0.1.0") is UpdateCheckResult.UpToDate
        )

        val missingShaJson = """
            {
              "tag_name": "v0.2.0",
              "draft": false,
              "prerelease": false,
              "assets": [
                {
                  "name": "app.apk",
                  "size": 1000,
                  "browser_download_url": "https://github.com/example/app.apk"
                }
              ]
            }
        """.trimIndent()
        assertTrue(
            UpdateChecker.parseLatestReleaseJson(missingShaJson, "0.1.0") is UpdateCheckResult.Error
        )
    }
}
