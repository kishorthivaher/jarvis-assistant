package com.jarvis.assistant

import org.json.JSONObject
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidOperationPolicyTest {
    @Test
    fun allowsOnlyReadOnlyStatusAndAppListing() {
        assertTrue(AndroidOperationPolicy.isAllowed("device.status", JSONObject()))
        assertTrue(AndroidOperationPolicy.isAllowed("apps.list", JSONObject()))
    }

    @Test
    fun rejectsAppLaunchAndOtherMutatingOperations() {
        assertFalse(AndroidOperationPolicy.isAllowed("apps.launch", JSONObject()))
        assertFalse(AndroidOperationPolicy.isAllowed("system.restart", JSONObject()))
        assertFalse(AndroidOperationPolicy.isAllowed("notifications.list", JSONObject()))
    }

    @Test
    fun rejectsUnknownActionsAndUnexpectedArguments() {
        assertFalse(AndroidOperationPolicy.isAllowed("shell.execute", JSONObject()))
        assertFalse(
            AndroidOperationPolicy.isAllowed(
                "device.status",
                JSONObject().put("command", "not allowed")
            )
        )
    }
}
