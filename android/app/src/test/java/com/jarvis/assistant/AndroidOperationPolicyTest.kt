package com.jarvis.assistant

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidOperationPolicyTest {
    @Test
    fun allowsOnlyReadOnlyStatusAndAppListing() {
        assertTrue(AndroidOperationPolicy.isAllowed("device.status", 0))
        assertTrue(AndroidOperationPolicy.isAllowed("apps.list", 0))
    }

    @Test
    fun rejectsAppLaunchAndOtherMutatingOperations() {
        assertFalse(AndroidOperationPolicy.isAllowed("apps.launch", 0))
        assertFalse(AndroidOperationPolicy.isAllowed("system.restart", 0))
        assertFalse(AndroidOperationPolicy.isAllowed("notifications.list", 0))
    }

    @Test
    fun rejectsUnknownActionsAndUnexpectedArguments() {
        assertFalse(AndroidOperationPolicy.isAllowed("shell.execute", 0))
        assertFalse(
            AndroidOperationPolicy.isAllowed("device.status", 1)
        )
    }
}


class JarvisOriginPolicyTest {
    @Test
    fun allowsPagesOnExactConfiguredOrigin() {
        assertTrue(
            JarvisOriginPolicy.isTrusted(
                "https://jarvis.example.com",
                "https://jarvis.example.com/dashboard"
            )
        )
    }

    @Test
    fun rejectsLookalikeHostsAndDifferentPorts() {
        assertFalse(
            JarvisOriginPolicy.isTrusted(
                "https://jarvis.example.com",
                "https://jarvis.example.com.attacker.test/"
            )
        )
        assertFalse(
            JarvisOriginPolicy.isTrusted(
                "https://jarvis.example.com:8443",
                "https://jarvis.example.com:9443/"
            )
        )
    }

    @Test
    fun rejectsSchemeDowngradeAndUserInfoUrls() {
        assertFalse(
            JarvisOriginPolicy.isTrusted(
                "https://jarvis.example.com",
                "http://jarvis.example.com/"
            )
        )
        assertFalse(
            JarvisOriginPolicy.isTrusted(
                "https://jarvis.example.com",
                "https://attacker@jarvis.example.com/"
            )
        )
    }

    @Test
    fun permitsConfiguredLocalDevelopmentOriginOnly() {
        assertTrue(
            JarvisOriginPolicy.isTrusted(
                "http://10.0.2.2:5000",
                "http://10.0.2.2:5000/"
            )
        )
        assertFalse(
            JarvisOriginPolicy.isTrusted(
                "http://10.0.2.2:5000",
                "https://10.0.2.2:5000/"
            )
        )
    }
}
