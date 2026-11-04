package com.jarvis.assistant

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.suspendCancellableCoroutine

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

    @Test
    fun originRuleIsExactAndNormalized() {
        assertEquals(
            "https://jarvis.example.com",
            JarvisOriginPolicy.originRule("https://JARVIS.example.com:443/")
        )
        assertEquals(
            "http://10.0.2.2:5000",
            JarvisOriginPolicy.originRule("http://10.0.2.2:5000")
        )
        assertFalse(
            JarvisOriginPolicy.originRule("javascript:alert(1)") != null
        )
    }

    @Test
    fun webPermissionRequiresTrustedOriginAndAudioOnly() {
        val audio = android.webkit.PermissionRequest.RESOURCE_AUDIO_CAPTURE
        assertTrue(
            JarvisOriginPolicy.allowsWebPermission(
                "https://jarvis.example.com",
                "https://jarvis.example.com/",
                setOf(audio),
                audio
            )
        )
        assertFalse(
            JarvisOriginPolicy.allowsWebPermission(
                "https://jarvis.example.com",
                "https://attacker.example/",
                setOf(audio),
                audio
            )
        )
        assertFalse(
            JarvisOriginPolicy.allowsWebPermission(
                "https://jarvis.example.com",
                "https://jarvis.example.com/",
                setOf(audio, android.webkit.PermissionRequest.RESOURCE_VIDEO_CAPTURE),
                audio
            )
        )
    }
}

class JarvisAdminApiBridgeTest {
    @Test
    fun consumesAdminApiResponsesWithoutForwardingThemAsVoiceCommands() {
        assertTrue(
            JarvisAdminApiBridge.complete(JarvisAdminApiBridge.beginSession(), 
                """{"type":"jarvis_admin_api_result","id":"unknown-request","status":200,"payload":{"success":true}}"""
            )
        )
    }

    @Test
    fun leavesVoiceMessagesForTheExistingVoiceCommandHandler() {
        assertFalse(
            JarvisAdminApiBridge.complete(JarvisAdminApiBridge.beginSession(), 
                """{"type":"voice_command","command":"what time is it"}"""
            )
        )
    }

    @Test
    fun consumesMalformedJsonBridgeMessagesWithoutForwardingThem() {
        assertTrue(JarvisAdminApiBridge.complete(JarvisAdminApiBridge.beginSession(), "{"))
        assertTrue(JarvisAdminApiBridge.complete(JarvisAdminApiBridge.beginSession(), "["))
    }

    @Test
    fun leavesPlainTextVoiceMessagesForTheExistingVoiceCommandHandler() {
        assertFalse(JarvisAdminApiBridge.complete(JarvisAdminApiBridge.beginSession(), "what time is it"))
    }
}


class JarvisAdminApiBridgeLifecycleTest {
    @Test
    fun requestFromDestroyedActivityIsRejectedAfterItsSessionCloses() = runBlocking {
        val oldSession = JarvisAdminApiBridge.beginSession()
        JarvisAdminApiBridge.failAll(oldSession)

        val result = suspendCancellableCoroutine<WebApiResult> { continuation ->
            JarvisAdminApiBridge.register(oldSession, "late-old-request", continuation)
        }

        assertEquals(0, result.status)
        assertTrue(result.payload == null)
    }

    @Test
    fun activityTeardownCompletesAlreadyRegisteredRequests() = runBlocking {
        val session = JarvisAdminApiBridge.beginSession()
        val result = suspendCancellableCoroutine<WebApiResult> { continuation ->
            JarvisAdminApiBridge.register(session, "pending-at-teardown", continuation)
            JarvisAdminApiBridge.failAll(session)
        }

        assertEquals(0, result.status)
        assertTrue(result.payload == null)
    }

    @Test
    fun staleActivityCannotFailANewerActivityRequest() = runBlocking {
        val oldSession = JarvisAdminApiBridge.beginSession()
        val newSession = JarvisAdminApiBridge.beginSession()
        val result = suspendCancellableCoroutine<WebApiResult> { continuation ->
            JarvisAdminApiBridge.register(newSession, "new-request-survives-old-fail", continuation)
            JarvisAdminApiBridge.fail(oldSession, "new-request-survives-old-fail")
            JarvisAdminApiBridge.complete(newSession,
                """{"type":"jarvis_admin_api_result","id":"new-request-survives-old-fail","status":204,"payload":{"success":true}}"""
            )
        }
        assertEquals(204, result.status)
        assertTrue(result.payload?.optBoolean("success") == true)
        JarvisAdminApiBridge.failAll(newSession)
    }

    @Test
    fun staleActivityCannotCompleteANewerActivityRequest() = runBlocking {
        val oldSession = JarvisAdminApiBridge.beginSession()
        val newSession = JarvisAdminApiBridge.beginSession()
        val result = suspendCancellableCoroutine<WebApiResult> { continuation ->
            JarvisAdminApiBridge.register(newSession, "new-request-stale-response", continuation)
            JarvisAdminApiBridge.complete(oldSession,
                """{"type":"jarvis_admin_api_result","id":"new-request-stale-response","status":500,"payload":{"success":false}}"""
            )
            JarvisAdminApiBridge.complete(newSession,
                """{"type":"jarvis_admin_api_result","id":"new-request-stale-response","status":200,"payload":{"success":true}}"""
            )
        }
        assertEquals(200, result.status)
        assertTrue(result.payload?.optBoolean("success") == true)
        JarvisAdminApiBridge.failAll(newSession)
    }

    @Test
    fun staleActivityCannotCloseANewerActivitySession() = runBlocking {
        val oldSession = JarvisAdminApiBridge.beginSession()
        val newSession = JarvisAdminApiBridge.beginSession()

        JarvisAdminApiBridge.failAll(oldSession)

        val result = suspendCancellableCoroutine<WebApiResult> { continuation ->
            JarvisAdminApiBridge.register(newSession, "new-session-request", continuation)
            JarvisAdminApiBridge.complete(JarvisAdminApiBridge.beginSession(), 
                """{"type":"jarvis_admin_api_result","id":"new-session-request","status":200,"payload":{"success":true}}"""
            )
        }

        assertEquals(200, result.status)
        assertTrue(result.payload?.optBoolean("success") == true)
        JarvisAdminApiBridge.failAll(newSession)
    }
}
