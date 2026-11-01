package com.jarvis.assistant

import org.json.JSONObject

/**
 * The Android agent intentionally exposes only read-only operations.
 * Keep this policy independent from server grants: both checks are required.
 */
object AndroidOperationPolicy {
    private val allowedReadOnlyActions = setOf("device.status", "apps.list")

    fun isAllowed(action: String, arguments: JSONObject): Boolean {
        return action in allowedReadOnlyActions && arguments.length() == 0
    }
}
