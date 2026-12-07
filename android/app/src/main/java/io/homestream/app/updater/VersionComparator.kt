package io.homestream.app.updater

data class SemVer(
    val major: Int,
    val minor: Int,
    val patch: Int,
    val preRelease: String? = null
) : Comparable<SemVer> {

    override fun compareTo(other: SemVer): Int {
        if (major != other.major) return major.compareTo(other.major)
        if (minor != other.minor) return minor.compareTo(other.minor)
        if (patch != other.patch) return patch.compareTo(other.patch)

        // SemVer 2.0.0: normal version has higher precedence than a pre-release version.
        val aPre = preRelease
        val bPre = other.preRelease
        if (aPre == null && bPre == null) return 0
        if (aPre == null) return 1
        if (bPre == null) return -1

        val aParts = aPre.split('.')
        val bParts = bPre.split('.')
        val minLen = minOf(aParts.size, bParts.size)
        for (i in 0 until minLen) {
            val ap = aParts[i]
            val bp = bParts[i]
            val aNum = ap.toIntOrNull()
            val bNum = bp.toIntOrNull()
            val cmp = when {
                aNum != null && bNum != null -> aNum.compareTo(bNum)
                aNum != null -> -1 // Numeric identifiers have lower precedence than non-numeric
                bNum != null -> 1
                else -> ap.compareTo(bp)
            }
            if (cmp != 0) return cmp
        }
        return aParts.size.compareTo(bParts.size)
    }
}

object VersionComparator {
    private val SEMVER_REGEX = Regex(
        """^[vV]?(\d+)\.(\d+)(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"""
    )

    fun parse(raw: String): SemVer? {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return null
        val match = SEMVER_REGEX.matchEntire(trimmed) ?: return null
        val major = match.groupValues[1].toIntOrNull() ?: return null
        val minor = match.groupValues[2].toIntOrNull() ?: return null
        val patchStr = match.groupValues[3]
        val patch = if (patchStr.isEmpty()) 0 else (patchStr.toIntOrNull() ?: return null)
        val pre = match.groupValues[4].takeIf { it.isNotEmpty() }
        return SemVer(major, minor, patch, pre)
    }

    fun compare(candidate: String, current: String): Int? {
        val a = parse(candidate) ?: return null
        val b = parse(current) ?: return null
        return a.compareTo(b)
    }

    fun isNewer(candidate: String, current: String): Boolean {
        val cmp = compare(candidate, current) ?: return false
        return cmp > 0
    }
}
