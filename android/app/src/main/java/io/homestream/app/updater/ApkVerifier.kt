package io.homestream.app.updater

import android.content.Context
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.content.pm.PackageInfoCompat
import java.io.File
import java.io.InputStream
import java.security.MessageDigest

sealed class VerificationOutcome {
    data object Valid : VerificationOutcome()
    data class Invalid(val reason: String) : VerificationOutcome()
}

object ApkVerifier {
    private val HEX_64_REGEX = Regex("^[0-9a-f]{64}$")

    /**
     * Parses a `.sha256` file content such as:
     * `<64-hex>  movie-home-mobile-v0.1.0.apk` or `<64-hex>`
     */
    fun parseSha256File(content: String): String? {
        for (line in content.lineSequence()) {
            val trimmed = line.trim()
            if (trimmed.isEmpty() || trimmed.startsWith("#")) continue
            val firstToken = trimmed.split(Regex("""\s+"""), limit = 2)
                .firstOrNull()
                ?.lowercase()
                ?: continue
            if (HEX_64_REGEX.matches(firstToken)) {
                return firstToken
            }
        }
        return null
    }

    fun computeSha256(file: File): String {
        file.inputStream().use { return computeSha256(it) }
    }

    fun computeSha256(input: InputStream): String {
        val digest = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(8192)
        while (true) {
            val read = input.read(buffer)
            if (read <= 0) break
            digest.update(buffer, 0, read)
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    fun signatureSha256(certBytes: ByteArray): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(certBytes)
        return digest.joinToString("") { "%02x".format(it) }
    }

    fun verifySha256Hex(expectedHex: String, actualHex: String): Boolean {
        val expected = expectedHex.trim().lowercase()
        val actual = actualHex.trim().lowercase()
        if (!HEX_64_REGEX.matches(expected) || !HEX_64_REGEX.matches(actual)) return false
        return MessageDigest.isEqual(
            expected.toByteArray(Charsets.US_ASCII),
            actual.toByteArray(Charsets.US_ASCII)
        )
    }

    fun verifyMetadata(
        expectedPackageName: String,
        archivePackageName: String?,
        installedVersionCode: Long,
        archiveVersionCode: Long,
        installedCertDigests: Set<String>,
        archiveCertDigests: Set<String>
    ): VerificationOutcome {
        if (archivePackageName.isNullOrBlank() || archivePackageName != expectedPackageName) {
            return VerificationOutcome.Invalid(
                "ชื่อแพ็กเกจของไฟล์ไม่ตรงกัน (${archivePackageName ?: "ไม่ทราบ"})"
            )
        }
        if (archiveVersionCode <= installedVersionCode) {
            return VerificationOutcome.Invalid(
                "เวอร์ชันของไฟล์ ($archiveVersionCode) ไม่สูงกว่าตัวที่ติดตั้งอยู่ ($installedVersionCode)"
            )
        }
        if (installedCertDigests.isEmpty() || archiveCertDigests.isEmpty()) {
            return VerificationOutcome.Invalid("ไม่พบข้อมูลใบรับรองการเซ็น APK")
        }
        if (installedCertDigests != archiveCertDigests) {
            return VerificationOutcome.Invalid(
                "ลายเซ็นของไฟล์ APK ไม่ตรงกับแอปที่ติดตั้งอยู่ (ปฏิเสธการติดตั้ง)"
            )
        }
        return VerificationOutcome.Valid
    }

    fun verifyApk(context: Context, apkFile: File, expectedSha256: String): VerificationOutcome {
        if (!apkFile.exists() || !apkFile.isFile || apkFile.length() <= 0L) {
            return VerificationOutcome.Invalid("ไม่พบไฟล์ APK ที่ดาวน์โหลดมา")
        }

        val normalizedExpected = parseSha256File(expectedSha256)
            ?: return VerificationOutcome.Invalid("ไฟล์ตรวจสอบ SHA-256 ไม่ถูกต้อง")

        val actualSha256 = try {
            computeSha256(apkFile)
        } catch (e: Exception) {
            return VerificationOutcome.Invalid("คำนวณ SHA-256 ไม่สำเร็จ: ${e.message}")
        }

        if (!verifySha256Hex(normalizedExpected, actualSha256)) {
            return VerificationOutcome.Invalid("ค่า SHA-256 ของไฟล์ APK ไม่ตรงกัน (ไฟล์อาจเสียหายหรือถูกแก้ไข)")
        }

        val pm = context.packageManager
        val installedInfo = getInstalledPackageInfo(pm, context.packageName)
            ?: return VerificationOutcome.Invalid("อ่านข้อมูลแอปที่ติดตั้งอยู่ไม่สำเร็จ")
        val archiveInfo = getArchivePackageInfo(pm, apkFile.absolutePath)
            ?: return VerificationOutcome.Invalid("ไฟล์ APK เสียหายหรือไม่สามารถอ่านข้อมูลแพ็กเกจได้")

        val installedVersionCode = PackageInfoCompat.getLongVersionCode(installedInfo)
        val archiveVersionCode = PackageInfoCompat.getLongVersionCode(archiveInfo)
        val installedCerts = extractSigningCertSha256s(installedInfo)
        val archiveCerts = extractSigningCertSha256s(archiveInfo)

        return verifyMetadata(
            expectedPackageName = context.packageName,
            archivePackageName = archiveInfo.packageName,
            installedVersionCode = installedVersionCode,
            archiveVersionCode = archiveVersionCode,
            installedCertDigests = installedCerts,
            archiveCertDigests = archiveCerts
        )
    }

    @Suppress("DEPRECATION")
    private fun getInstalledPackageInfo(pm: PackageManager, packageName: String): PackageInfo? {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                pm.getPackageInfo(packageName, PackageManager.GET_SIGNING_CERTIFICATES)
            } else {
                pm.getPackageInfo(packageName, PackageManager.GET_SIGNATURES)
            }
        } catch (_: Exception) {
            null
        }
    }

    @Suppress("DEPRECATION")
    private fun getArchivePackageInfo(pm: PackageManager, apkPath: String): PackageInfo? {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                pm.getPackageArchiveInfo(apkPath, PackageManager.GET_SIGNING_CERTIFICATES)
            } else {
                pm.getPackageArchiveInfo(apkPath, PackageManager.GET_SIGNATURES)
            }
        } catch (_: Exception) {
            null
        }
    }

    @Suppress("DEPRECATION")
    private fun extractSigningCertSha256s(packageInfo: PackageInfo): Set<String> {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            val signingInfo = packageInfo.signingInfo ?: return emptySet()
            val signatures = if (signingInfo.hasMultipleSigners()) {
                signingInfo.apkContentsSigners
            } else {
                signingInfo.apkContentsSigners?.takeIf { it.isNotEmpty() }
                    ?: signingInfo.signingCertificateHistory
            } ?: return emptySet()
            return signatures.map { signatureSha256(it.toByteArray()) }.toSet()
        } else {
            val signatures = packageInfo.signatures ?: return emptySet()
            return signatures.map { signatureSha256(it.toByteArray()) }.toSet()
        }
    }
}
