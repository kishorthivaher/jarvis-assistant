package com.jarvis.assistant

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class JarvisOriginPolicyTest {
    private val trustedBase = "https://jarvis.example.com"

    @Test
    fun acceptsSameOriginUrlsIncludingPaths() {
        assertTrue(
            JarvisOriginPolicy.isTrusted(
                trustedBase,
                "https://jarvis.example.com/auth/app-launch"
            )
        )
    }

    @Test
    fun treatsDefaultHttpsPortAsSameOrigin() {
        assertTrue(
            JarvisOriginPolicy.isTrusted(
                trustedBase,
                "https://jarvis.example.com:443/devices"
            )
        )
    }

    @Test
    fun rejectsDifferentSchemeHostAndPort() {
        assertFalse(JarvisOriginPolicy.isTrusted(trustedBase, "http://jarvis.example.com"))
        assertFalse(JarvisOriginPolicy.isTrusted(trustedBase, "https://evil.example.com"))
        assertFalse(JarvisOriginPolicy.isTrusted(trustedBase, "https://jarvis.example.com:444"))
    }

    @Test
    fun rejectsLookalikeAndUserInfoUrls() {
        assertFalse(
            JarvisOriginPolicy.isTrusted(
                trustedBase,
                "https://jarvis.example.com.evil.test/path"
            )
        )
        assertFalse(
            JarvisOriginPolicy.isTrusted(
                trustedBase,
                "https://user@jarvis.example.com/path"
            )
        )
    }

    @Test
    fun rejectsNullBlankAndMalformedUrls() {
        assertFalse(JarvisOriginPolicy.isTrusted(trustedBase, null))
        assertFalse(JarvisOriginPolicy.isTrusted(trustedBase, "  "))
        assertFalse(JarvisOriginPolicy.isTrusted(trustedBase, "https://[invalid"))
    }
}
