package io.homestream.app

import io.homestream.app.updater.ApkVerifier
import io.homestream.app.updater.VerificationOutcome
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream

class ApkVerifierTest {

    @Test
    fun parseSha256File_handlesStandardAndInvalidInputs() {
        val hex = "A1B2C3D4E5F60718293A4B5C6D7E8F90123456789ABCDEF0123456789ABCDEF0"
        val sumFile = """
            # comment
            $hex  movie-home-mobile-v0.2.0.apk
        """.trimIndent()
        assertEquals(hex.lowercase(), ApkVerifier.parseSha256File(sumFile))
        assertEquals(hex.lowercase(), ApkVerifier.parseSha256File("  $hex *app.apk "))
        assertEquals(hex.lowercase(), ApkVerifier.parseSha256File(hex))

        assertNull(ApkVerifier.parseSha256File(""))
        assertNull(ApkVerifier.parseSha256File("deadbeef  short.apk"))
        assertNull(ApkVerifier.parseSha256File("zzzz" + "0".repeat(60)))
    }

    @Test
    fun computeSha256_matchesKnownDigest() {
        // SHA-256("abc") = ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad
        val digest = ApkVerifier.computeSha256(ByteArrayInputStream("abc".toByteArray(Charsets.UTF_8)))
        assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", digest)
        assertTrue(
            ApkVerifier.verifySha256Hex(
                "BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD",
                digest
            )
        )
        assertFalse(ApkVerifier.verifySha256Hex("0".repeat(64), digest))
    }

    @Test
    fun verifyMetadata_enforcesPackageVersionAndSigningCert() {
        val certA = setOf(ApkVerifier.signatureSha256("cert-A".toByteArray()))
        val certB = setOf(ApkVerifier.signatureSha256("cert-B".toByteArray()))

        assertTrue(
            ApkVerifier.verifyMetadata(
                expectedPackageName = "io.homestream.app",
                archivePackageName = "io.homestream.app",
                installedVersionCode = 100L,
                archiveVersionCode = 200L,
                installedCertDigests = certA,
                archiveCertDigests = certA
            ) is VerificationOutcome.Valid
        )

        // Rule 2: package name mismatch
        assertTrue(
            ApkVerifier.verifyMetadata(
                expectedPackageName = "io.homestream.app",
                archivePackageName = "com.evil.app",
                installedVersionCode = 100L,
                archiveVersionCode = 200L,
                installedCertDigests = certA,
                archiveCertDigests = certA
            ) is VerificationOutcome.Invalid
        )

        // Rule 3: same or older versionCode rejected
        assertTrue(
            ApkVerifier.verifyMetadata(
                expectedPackageName = "io.homestream.app",
                archivePackageName = "io.homestream.app",
                installedVersionCode = 100L,
                archiveVersionCode = 100L,
                installedCertDigests = certA,
                archiveCertDigests = certA
            ) is VerificationOutcome.Invalid
        )
        assertTrue(
            ApkVerifier.verifyMetadata(
                expectedPackageName = "io.homestream.app",
                archivePackageName = "io.homestream.app",
                installedVersionCode = 200L,
                archiveVersionCode = 100L,
                installedCertDigests = certA,
                archiveCertDigests = certA
            ) is VerificationOutcome.Invalid
        )

        // Rule 4: signing certificate mismatch rejected
        assertTrue(
            ApkVerifier.verifyMetadata(
                expectedPackageName = "io.homestream.app",
                archivePackageName = "io.homestream.app",
                installedVersionCode = 100L,
                archiveVersionCode = 200L,
                installedCertDigests = certA,
                archiveCertDigests = certB
            ) is VerificationOutcome.Invalid
        )

        // Missing certs rejected
        assertTrue(
            ApkVerifier.verifyMetadata(
                expectedPackageName = "io.homestream.app",
                archivePackageName = "io.homestream.app",
                installedVersionCode = 100L,
                archiveVersionCode = 200L,
                installedCertDigests = certA,
                archiveCertDigests = emptySet()
            ) is VerificationOutcome.Invalid
        )
    }
}
