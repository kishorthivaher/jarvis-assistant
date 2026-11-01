package com.jarvis.assistant

/**
 * The Android agent intentionally exposes only read-only operations.
 * Keep this policy independent from server grants: both checks are required.
 */
object AndroidOperationPolicy {
    private val allowedReadOnlyActions = setOf("device.status", "apps.list")

    fun isAllowed(action: String, argumentCount: Int): Boolean {
        return action in allowedReadOnlyActions && argumentCount == 0
    }
}
