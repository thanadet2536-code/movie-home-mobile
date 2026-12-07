package io.homestream.app

import io.homestream.app.updater.VersionComparator
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VersionComparatorTest {

    @Test
    fun parse_handlesStandardAndVPrefixedSemver() {
        val v1 = VersionComparator.parse("v0.1.0")
        assertNotNull(v1)
        assertEquals(0, v1!!.major)
        assertEquals(1, v1.minor)
        assertEquals(0, v1.patch)
        assertNull(v1.preRelease)

        val v2 = VersionComparator.parse("1.2.3-beta.1+build42")
        assertNotNull(v2)
        assertEquals(1, v2!!.major)
        assertEquals(2, v2.minor)
        assertEquals(3, v2.patch)
        assertEquals("beta.1", v2.preRelease)

        assertNull(VersionComparator.parse(""))
        assertNull(VersionComparator.parse("invalid"))
        assertNull(VersionComparator.parse("v1.a.0"))
    }

    @Test
    fun isNewer_comparesMajorMinorPatchAndPreRelease() {
        assertTrue(VersionComparator.isNewer("0.1.1", "0.1.0"))
        assertTrue(VersionComparator.isNewer("v0.2.0", "0.1.9"))
        assertTrue(VersionComparator.isNewer("v0.10.0", "v0.2.0"))
        assertTrue(VersionComparator.isNewer("1.0.0", "0.99.99"))
        assertTrue(VersionComparator.isNewer("1.0.0", "1.0.0-rc.1"))
        assertTrue(VersionComparator.isNewer("1.0.0-beta.2", "1.0.0-beta.1"))

        assertFalse(VersionComparator.isNewer("0.1.0", "v0.1.0"))
        assertFalse(VersionComparator.isNewer("0.1.0", "0.1.1"))
        assertFalse(VersionComparator.isNewer("0.9.0", "1.0.0"))
        assertFalse(VersionComparator.isNewer("1.0.0-rc.1", "1.0.0"))
        assertFalse(VersionComparator.isNewer("not-a-version", "0.1.0"))
    }
}
