package com.jarvis.assistant

import android.webkit.WebView
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellableContinuation
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeout
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import kotlin.coroutines.resume

private data class AdminSessionRow(
    val sessionRef: String,
    val deviceName: String,
    val platform: String,
    val lastActive: Long,
    val isCurrent: Boolean,
    val isAdmin: Boolean
)

internal data class WebApiResult(val status: Int, val payload: JSONObject?)

internal object JarvisAdminApiBridge {
    private data class PendingRequest(
        val sessionId: Long,
        val continuation: CancellableContinuation<WebApiResult>
    )

    private val lock = Any()
    private val pending = ConcurrentHashMap<String, PendingRequest>()
    private var activeSessionId = 0L

    /** Starts a distinct Activity bridge lifetime; stale Activities cannot close a newer one. */
    fun beginSession(): Long = synchronized(lock) {
        activeSessionId += 1L
        activeSessionId
    }

    fun register(
        sessionId: Long,
        id: String,
        continuation: CancellableContinuation<WebApiResult>
    ) {
        val request = PendingRequest(sessionId, continuation)
        val accepted = synchronized(lock) {
            if (sessionId != activeSessionId) false
            else {
                pending[id] = request
                true
            }
        }
        if (!accepted) {
            if (continuation.isActive) continuation.resume(WebApiResult(0, null))
            return
        }
        continuation.invokeOnCancellation { pending.remove(id, request) }
    }

    fun fail(sessionId: Long, id: String) {
        val request = synchronized(lock) {
            val current = pending[id] ?: return
            if (current.sessionId != sessionId || !pending.remove(id, current)) return
            current
        }
        val continuation = request.continuation
        if (continuation.isActive) continuation.resume(WebApiResult(0, null))
    }

    /** Invalidates this Activity's generation before draining it, closing the late-register race. */
    fun failAll(sessionId: Long) {
        val requests = synchronized(lock) {
            if (sessionId != activeSessionId) return
            activeSessionId += 1L
            val matching = pending.entries.filter { it.value.sessionId == sessionId }
            matching.forEach { (id, request) -> pending.remove(id, request) }
            matching.map { it.value.continuation }
        }
        requests.forEach { continuation ->
            if (continuation.isActive) continuation.resume(WebApiResult(0, null))
        }
    }

    fun complete(sessionId: Long, rawMessage: String): Boolean {
        val message = try {
            JSONObject(rawMessage)
        } catch (_: Exception) {
            return rawMessage.trimStart().let { it.startsWith("{") || it.startsWith("[") }
        }
        if (message.optString("type") != "jarvis_admin_api_result") return false
        val id = message.optString("id")
        if (id.isBlank()) return true
        val request = synchronized(lock) {
            if (sessionId != activeSessionId) return true
            val current = pending[id] ?: return true
            if (current.sessionId != sessionId || !pending.remove(id, current)) return true
            current
        }
        val continuation = request.continuation
        if (continuation.isActive) {
            continuation.resume(
                WebApiResult(
                    status = message.optInt("status", 0),
                    payload = message.optJSONObject("payload")
                )
            )
        }
        return true
    }
}

private suspend fun WebView.jarvisApi(
    sessionId: Long,
    path: String,
    method: String = "GET",
    body: JSONObject? = null
): WebApiResult {
    return try {
        withTimeout(20_000L) {
            suspendCancellableCoroutine { continuation ->
                val requestId = UUID.randomUUID().toString()
                JarvisAdminApiBridge.register(sessionId, requestId, continuation)
                val pathJson = JSONObject.quote(path)
                val methodJson = JSONObject.quote(method)
                val bodyJson = body?.let { JSONObject.quote(it.toString()) } ?: "null"
                val idJson = JSONObject.quote(requestId)
                val script = """
                    (function () {
                      if (!window.JarvisAndroid ||
                          typeof window.JarvisAndroid.postMessage !== 'function') {
                        return 'bridge_unavailable';
                      }
                      const sendResult = (status, payload) => {
                        try {
                          window.JarvisAndroid.postMessage(JSON.stringify({
                            type: 'jarvis_admin_api_result',
                            id: $idJson,
                            status: status,
                            payload: payload
                          }));
                        } catch (_) {}
                      };
                      (async function () {
                        try {
                          const options = {
                            method: $methodJson,
                            credentials: 'same-origin',
                            headers: {'Accept': 'application/json', 'Content-Type': 'application/json'}
                          };
                          if ($bodyJson !== null) options.body = $bodyJson;
                          const controller = new AbortController();
                          options.signal = controller.signal;
                          const timer = setTimeout(() => controller.abort(), 15000);
                          try {
                            const response = await fetch($pathJson, options);
                            const raw = await response.text();
                            let payload = null;
                            try { payload = JSON.parse(raw); } catch (_) {}
                            sendResult(response.status, payload);
                          } finally {
                            clearTimeout(timer);
                          }
                        } catch (_) {
                          sendResult(0, null);
                        }
                      })();
                      return 'started';
                    })()
                """.trimIndent()
                try {
                    evaluateJavascript(script) { encoded ->
                        try {
                            val result = JSONTokener(encoded ?: "null").nextValue() as? String
                            if (result != "started") JarvisAdminApiBridge.fail(sessionId, requestId)
                        } catch (_: Exception) {
                            JarvisAdminApiBridge.fail(sessionId, requestId)
                        }
                    }
                } catch (_: Exception) {
                    JarvisAdminApiBridge.fail(sessionId, requestId)
                }
            }
        }
    } catch (_: TimeoutCancellationException) {
        WebApiResult(0, null)
    }
}

private fun formatAdminTimestamp(timestamp: Long): String {
    if (timestamp <= 0L) return "Unknown"
    return try {
        SimpleDateFormat("dd MMM yyyy, hh:mm a", Locale.getDefault())
            .format(Date(timestamp * 1000L))
    } catch (_: Exception) {
        "Unknown"
    }
}

@Composable
internal fun AdminDevicePanel(
    webView: WebView?,
    bridgeSessionId: Long,
    modifier: Modifier = Modifier
) {
    val scope = rememberCoroutineScope()
    var dialogOpen by remember { mutableStateOf(false) }
    var configured by remember { mutableStateOf<Boolean?>(null) }
    var currentAdmin by remember { mutableStateOf(false) }
    var sessions by remember { mutableStateOf(emptyList<AdminSessionRow>()) }
    var otp by remember { mutableStateOf("") }
    var mode by remember { mutableStateOf("overview") }
    var selectedTarget by remember { mutableStateOf<AdminSessionRow?>(null) }
    var feedback by remember { mutableStateOf("") }
    var activeOperations by remember { mutableStateOf(0) }
    val busy = activeOperations > 0
    var refreshInFlight by remember { mutableStateOf(false) }
    var resendCooldown by remember { mutableStateOf(0) }
    var revokeTarget by remember { mutableStateOf<AdminSessionRow?>(null) }

    suspend fun refresh() {
        val page = webView
        if (page == null) {
            feedback = "JARVIS is still loading."
            return
        }
        if (refreshInFlight) return
        refreshInFlight = true
        activeOperations += 1
        try {
            val status = page.jarvisApi(bridgeSessionId, "/api/device-management/admin-status")
            val statusBody = status.payload
            if (status.status != 200 || statusBody?.optBoolean("success") != true) {
                configured = null
                currentAdmin = false
                sessions = emptyList()
                feedback = when {
                    status.status == 0 -> "Could not reach JARVIS securely. Check the internet connection and Android System WebView, then try again."
                    statusBody == null -> "JARVIS returned an unexpected response. Please sign in and try again."
                    else -> statusBody.optString("error", "Admin status is unavailable.")
                }
                return
            }
            configured = statusBody.optBoolean("admin_configured")
            if (configured != true) {
                currentAdmin = false
                sessions = emptyList()
                feedback = "No Admin Device is configured yet."
                return
            }
            val list = page.jarvisApi(bridgeSessionId, "/api/device-management/sessions")
            if (list.status == 200 && list.payload?.optBoolean("success") == true) {
                currentAdmin = true
                feedback = "This phone is the current Admin Device."
                val array = list.payload.optJSONArray("sessions") ?: JSONArray()
                val parsed = mutableListOf<AdminSessionRow>()
                for (index in 0 until array.length()) {
                    val item = array.optJSONObject(index) ?: continue
                    val ref = item.optString("session_ref")
                    if (!Regex("^[a-f0-9]{64}$").matches(ref)) continue
                    parsed += AdminSessionRow(
                        sessionRef = ref,
                        deviceName = item.optString("device_name", "JARVIS device").take(80),
                        platform = item.optString("platform", "unknown").take(20),
                        lastActive = item.optLong("last_active_at", 0L),
                        isCurrent = item.optBoolean("is_current"),
                        isAdmin = item.optBoolean("is_admin")
                    )
                }
                sessions = parsed
            } else if (list.status == 403) {
                currentAdmin = false
                sessions = emptyList()
                feedback = "Admin is assigned to another device. Only that device can transfer Admin access."
            } else {
                currentAdmin = false
                sessions = emptyList()
                feedback = list.payload?.optString("error")
                    ?: "Could not load active sessions. Try again."
            }
        } finally {
            refreshInFlight = false
            activeOperations = (activeOperations - 1).coerceAtLeast(0)
        }
    }

    fun launchAdminAction(action: suspend () -> Unit) {
        scope.launch {
            activeOperations += 1
            try {
                action()
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                feedback = error.message?.take(120) ?: "The Admin action could not be completed. Try again."
            } finally {
                activeOperations = (activeOperations - 1).coerceAtLeast(0)
            }
        }
    }

    LaunchedEffect(webView) {
        if (webView != null) refresh()
    }

    LaunchedEffect(resendCooldown) {
        if (resendCooldown > 0) {
            delay(1_000L)
            resendCooldown -= 1
        }
    }

    Button(
        modifier = modifier,
        enabled = !busy,
        onClick = {
            dialogOpen = true
            scope.launch { refresh() }
        }
    ) {
        Text("ADMIN SECURITY")
    }

    if (dialogOpen) {
        AlertDialog(
            onDismissRequest = { if (!busy) dialogOpen = false },
            title = { Text("JARVIS Admin Device") },
            text = {
                Column(
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.heightIn(max = 440.dp).verticalScroll(rememberScrollState())
                ) {
                    Text(feedback)
                    if (configured == false) {
                        Text("Claim the first Admin role on this phone using a one-time code sent to the configured recovery email.")
                        if (mode == "overview") {
                            Button(
                                enabled = !busy,
                                onClick = {
                                    launchAdminAction {
                                        val result = webView?.jarvisApi(bridgeSessionId, 
                                            "/api/device-management/admin-bootstrap/request",
                                            "POST",
                                            JSONObject()
                                        )
                                        if (result?.status == 200 && result.payload?.optBoolean("success") == true) {
                                            mode = "bootstrap_otp"
                                            resendCooldown = 60
                                            feedback = "Verification code sent. It expires in 5 minutes."
                                        } else {
                                            feedback = result?.payload?.optString("error")
                                                ?: "Could not send the verification code."
                                        }
                                    }
                                }
                            ) { Text("SEND EMAIL CODE") }
                        }
                        if (mode == "bootstrap_otp") {
                            OutlinedTextField(
                                value = otp,
                                onValueChange = { otp = it.filter { digit -> digit in '0'..'9' }.take(6) },
                                label = { Text("6-digit email code") },
                                singleLine = true,
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword)
                            )
                            Button(
                                enabled = !busy && resendCooldown == 0,
                                onClick = {
                                    launchAdminAction {
                                        val result = webView?.jarvisApi(bridgeSessionId, 
                                            "/api/device-management/admin-bootstrap/request",
                                            "POST",
                                            JSONObject()
                                        )
                                        if (result?.status == 200 && result.payload?.optBoolean("success") == true) {
                                            otp = ""
                                            resendCooldown = 60
                                            feedback = "A new verification code was sent."
                                        } else {
                                            feedback = result?.payload?.optString("error") ?: "Could not resend the code."
                                        }
                                    }
                                }
                            ) { Text(if (resendCooldown > 0) "RESEND EMAIL CODE (${resendCooldown}s)" else "RESEND EMAIL CODE") }
                            Button(
                                enabled = !busy && otp.length == 6,
                                onClick = {
                                    launchAdminAction {
                                        val result = webView?.jarvisApi(bridgeSessionId, 
                                            "/api/device-management/admin-bootstrap/verify",
                                            "POST",
                                            JSONObject().put("otp", otp)
                                        )
                                        if (result?.status == 200 && result.payload?.optBoolean("success") == true) {
                                            otp = ""
                                            mode = "overview"
                                            feedback = "This phone is now the Admin Device."
                                            refresh()
                                        } else {
                                            feedback = result?.payload?.optString("error")
                                                ?: "Admin verification failed."
                                        }
                                    }
                                }
                            ) { Text("VERIFY AND CLAIM ADMIN") }
                        }
                    } else if (currentAdmin) {
                        Text("Only this Admin Device can transfer the Admin role or revoke another active login.")
                        Text("Active login devices: " + sessions.size)
                        if (sessions.none { !it.isCurrent }) {
                            Text("No other active devices are currently signed in.")
                        }
                        sessions.forEach { item ->
                            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(item.deviceName + if (item.isCurrent) " (This phone)" else "")
                                Text(item.platform + " • " + if (item.isAdmin) "Admin" else "Active")
                                Text("Last active: " + formatAdminTimestamp(item.lastActive))
                                if (!item.isCurrent) {
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        TextButton(
                                            enabled = !busy,
                                            onClick = {
                                                selectedTarget = item
                                                mode = "transfer_otp"
                                                otp = ""
                                                feedback = "Send a recovery-email code to transfer Admin to " + item.deviceName + "."
                                            }
                                        ) { Text("TRANSFER ADMIN") }
                                        TextButton(
                                            enabled = !busy,
                                            onClick = { revokeTarget = item }
                                        ) { Text("REVOKE") }
                                    }
                                }
                            }
                            Spacer(Modifier.height(4.dp))
                        }
                        if (mode == "transfer_otp" && selectedTarget != null) {
                            Text("Transfer target: " + selectedTarget!!.deviceName)
                            Button(
                                enabled = !busy,
                                onClick = {
                                    launchAdminAction {
                                        val result = webView?.jarvisApi(bridgeSessionId, 
                                            "/api/device-management/admin-transfer/request",
                                            "POST",
                                            JSONObject().put("target_session_ref", selectedTarget!!.sessionRef)
                                        )
                                        if (result?.status == 200 && result.payload?.optBoolean("success") == true) {
                                            mode = "transfer_verify"
                                            resendCooldown = 60
                                            feedback = "Transfer code sent to the recovery email."
                                        } else {
                                            feedback = result?.payload?.optString("error")
                                                ?: "Could not request Admin transfer."
                                        }
                                    }
                                }
                            ) { Text("SEND TRANSFER CODE") }
                        }
                        if (mode == "transfer_verify" && selectedTarget != null) {
                            OutlinedTextField(
                                value = otp,
                                onValueChange = { otp = it.filter { digit -> digit in '0'..'9' }.take(6) },
                                label = { Text("6-digit email code") },
                                singleLine = true,
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword)
                            )
                            Button(
                                enabled = !busy && resendCooldown == 0,
                                onClick = {
                                    launchAdminAction {
                                        val result = webView?.jarvisApi(bridgeSessionId, 
                                            "/api/device-management/admin-transfer/request",
                                            "POST",
                                            JSONObject().put("target_session_ref", selectedTarget!!.sessionRef)
                                        )
                                        if (result?.status == 200 && result.payload?.optBoolean("success") == true) {
                                            otp = ""
                                            resendCooldown = 60
                                            feedback = "A new transfer code was sent."
                                        } else {
                                            feedback = result?.payload?.optString("error") ?: "Could not resend the transfer code."
                                        }
                                    }
                                }
                            ) { Text(if (resendCooldown > 0) "RESEND TRANSFER CODE (${resendCooldown}s)" else "RESEND TRANSFER CODE") }
                            Button(
                                enabled = !busy && otp.length == 6,
                                onClick = {
                                    launchAdminAction {
                                        val result = webView?.jarvisApi(bridgeSessionId, 
                                            "/api/device-management/admin-transfer/verify",
                                            "POST",
                                            JSONObject().put("otp", otp)
                                        )
                                        if (result?.status == 200 && result.payload?.optBoolean("success") == true) {
                                            otp = ""
                                            selectedTarget = null
                                            mode = "overview"
                                            feedback = "Admin access transferred. This phone is now a normal device."
                                            refresh()
                                        } else {
                                            feedback = result?.payload?.optString("error")
                                                ?: "Admin transfer failed."
                                        }
                                    }
                                }
                            ) { Text("VERIFY ADMIN TRANSFER") }
                        }
                    } else if (configured == true) {
                        Text("This phone is not the Admin Device. Admin-only actions are unavailable here.")
                    }
                }
            },
            confirmButton = {
                TextButton(enabled = !busy, onClick = { dialogOpen = false }) { Text("Close") }
            },
            dismissButton = {
                TextButton(
                    enabled = !busy,
                    onClick = { scope.launch { refresh() } }
                ) { Text("Refresh") }
            }
        )
    }

    if (revokeTarget != null) {
        val target = revokeTarget!!
        AlertDialog(
            onDismissRequest = { if (!busy) revokeTarget = null },
            title = { Text("Revoke this login?") },
            text = { Text("Sign out " + target.deviceName + " from JARVIS? The current Admin Device is protected.") },
            confirmButton = {
                TextButton(
                    enabled = !busy,
                    onClick = {
                        launchAdminAction {
                            val result = webView?.jarvisApi(bridgeSessionId, 
                                "/api/device-management/sessions/" + target.sessionRef,
                                "DELETE"
                            )
                            revokeTarget = null
                            if (result?.status == 200 && result.payload?.optBoolean("success") == true) {
                                feedback = "The selected device was revoked."
                                refresh()
                            } else {
                                feedback = result?.payload?.optString("error")
                                    ?: "Could not revoke this login."
                            }
                        }
                    }
                ) { Text("REVOKE LOGIN") }
            },
            dismissButton = {
                TextButton(
                    enabled = !busy,
                    onClick = { revokeTarget = null }
                ) { Text("Cancel") }
            }
        )
    }
}
