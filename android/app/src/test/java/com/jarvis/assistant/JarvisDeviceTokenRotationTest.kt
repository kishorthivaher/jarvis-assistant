package com.jarvis.assistant

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class JarvisDeviceTokenRotationTest {
    @Test
    fun legacyCredentialWithoutExpiryRotatesImmediately() {
        assertTrue(JarvisDeviceTokenRotationPolicy.shouldRotate(null, 1_000L))
    }

    @Test
    fun credentialRotatesAtFourteenDayBoundary() {
        val now = 1_000L
        assertFalse(
            JarvisDeviceTokenRotationPolicy.shouldRotate(
                now + JarvisDeviceTokenRotationPolicy.ROTATE_BEFORE_SECONDS + 1L,
                now
            )
        )
        assertTrue(
            JarvisDeviceTokenRotationPolicy.shouldRotate(
                now + JarvisDeviceTokenRotationPolicy.ROTATE_BEFORE_SECONDS,
                now
            )
        )
    }

    @Test
    fun credentialRotatesAfterExpiry() {
        assertTrue(JarvisDeviceTokenRotationPolicy.shouldRotate(999L, 1_000L))
    }

    @Test
    fun credentialExpiryMustBePresentAndStrictlyInTheFuture() {
        assertTrue(JarvisDeviceTokenRotationPolicy.isValidCredentialExpiry(1_001L, 1_000L))
        assertFalse(JarvisDeviceTokenRotationPolicy.isValidCredentialExpiry(1_000L, 1_000L))
        assertFalse(JarvisDeviceTokenRotationPolicy.isValidCredentialExpiry(999L, 1_000L))
        assertFalse(JarvisDeviceTokenRotationPolicy.isValidCredentialExpiry(null, 1_000L))
        assertFalse(JarvisDeviceTokenRotationPolicy.isValidCredentialExpiry(2_000L, -1L))
    }

    @Test
    fun acceptsBase64UrlNonceAndRejectsWeakOrMalformedNonce() {
        assertTrue(JarvisDeviceTokenRotationPolicy.isValidNonce("A".repeat(43)))
        assertFalse(JarvisDeviceTokenRotationPolicy.isValidNonce("short"))
        assertFalse(JarvisDeviceTokenRotationPolicy.isValidNonce("A".repeat(22) + "!"))
        assertFalse(JarvisDeviceTokenRotationPolicy.isValidNonce("A".repeat(129)))
    }
}