package io.homestream.app.updater

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import io.homestream.app.BuildConfig
import io.homestream.app.data.PreferencesStore

class UpdateCheckWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val prefs = PreferencesStore(applicationContext)
        return when (val result = UpdateChecker.checkLatestRelease(BuildConfig.VERSION_NAME)) {
            is UpdateCheckResult.UpdateAvailable -> {
                prefs.setLastUpdateCheckMs(System.currentTimeMillis())
                prefs.saveCachedRelease(result.release)
                Result.success()
            }
            is UpdateCheckResult.UpToDate -> {
                prefs.setLastUpdateCheckMs(System.currentTimeMillis())
                prefs.saveCachedRelease(null)
                Result.success()
            }
            is UpdateCheckResult.Error -> {
                Result.retry()
            }
        }
    }
}
