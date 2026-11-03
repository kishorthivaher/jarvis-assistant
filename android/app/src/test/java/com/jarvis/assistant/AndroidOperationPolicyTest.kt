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
