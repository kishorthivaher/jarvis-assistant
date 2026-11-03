package com.jarvis.assistant

/**
 * Shared Android-side validation for the coordinated device-token rotation flow.
 * Kept pure so expiry boundaries and nonce syntax can be unit-tested without Android.
 */
internal object JarvisDeviceTokenRotationPolicy {
    const val ROTATE_BEFORE_SECONDS: Long = 14L * 24L * 60L * 60L

    private val noncePattern = Regex("^[A-Za-z0-9_-]{22,128}$")

    fun shouldRotate(credentialExpiresAt: Long?, now: Long): Boolean {
        if (now < 0L) return false
        if (credentialExpiresAt == null) return true
        if (credentialExpiresAt <= now) return true
        return credentialExpiresAt - now <= ROTATE_BEFORE_SECONDS
    }

    fun isValidCredentialExpiry(expiry: Long?, now: Long): Boolean =\n        expiry != null && now >= 0L && expiry > now\n\n    fun isValidNonce(nonce: String): Boolean = noncePattern.matches(nonce)
}