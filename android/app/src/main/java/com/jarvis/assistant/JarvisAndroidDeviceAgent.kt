package com.jarvis.assistant

import android.content.Context
import android.content.Intent
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.security.KeyStore
import java.security.SecureRandom
import java.util.concurrent.TimeUnit
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Android pairing + foreground heartbeat/permission-sync client.
 *
 * Remote command polling is disabled by default at build time. The guarded
 * poll path supports only the explicitly allow-listed read-only operations and
 * additionally requires server-side relay/executor flags, owner approval and
 * a current device capability grant. The bearer token is encrypted with an
 * Android Keystore AES-GCM key and never logged.
 */
class JarvisAndroidDeviceAgent(context: Context) {
    private val appContext = context.applicationContext
    private val credentials = AndroidDeviceCredentialStore(appContext)
    private val client = OkHttpClient.Builder()
        .callTimeout(20, TimeUnit.SECONDS)
        // Never forward device bearer credentials through an HTTP redirect.
        .followRedirects(false)
        .followSslRedirects(false)
        .build()
    private val baseUrl = BuildConfig.JARVIS_BASE_URL.trimEnd('/')
    private val jsonType = "application/json; charset=utf-8".toMediaType()

    data class SyncResult(
        val deviceId: String,
        val platform: String,
        val permissions: Map<String, Boolean>,
        val remoteExecutionEnabled: Boolean,
        val isOwnerDevice: Boolean,
        val sessionType: String
    )

    data class PairingResult(
        val code: String,
        val expiresInSeconds: Int,
        val sessionType: String,
        val expiresAt: Long?
    )

    fun isPaired(): Boolean = credentials.load() != null

    @Throws(IOException::class)
    fun pair(pairingCode: String): String {
        val code = pairingCode.trim()
        require(Regex("^[0-9]{8}$").matches(code)) { "Enter the 8-digit pairing code." }

        val deviceName = listOf(Build.MANUFACTURER, Build.MODEL)
            .filter { it.isNotBlank() }
            .joinToString(" ")
            .take(80)
            .ifBlank { "Android device" }

        val payload = JSONObject()
            .put("pairing_code", code)
            .put("device_name", deviceName)
            .put("platform", "android")

        val request = Request.Builder()
            .url("$baseUrl/api/device-agent/claim")
            .post(payload.toString().toRequestBody(jsonType))
            .build()

        val body = executeJson(request)
        if (body.optBoolean("success").not()) {
            throw IOException(body.optString("error", "Android pairing failed."))
        }
        val deviceId = body.optString("device_id")
        val token = body.optString("device_token")
        if (deviceId.isBlank() || token.length < 32) {
            throw IOException("The server returned an incomplete device credential.")
        }
        val expiryValue = body.opt("credential_expires_at")
        if (expiryValue !is Number ||
            expiryValue.toDouble() != expiryValue.toLong().toDouble() ||
            expiryValue.toLong() <= System.currentTimeMillis() / 1000L
        ) {
            throw IOException("The server returned an invalid device credential expiry.")
        }
        credentials.save(deviceId, token, expiryValue.toLong())
        return deviceId
    }

    /**
     * Creates a short-lived, platform-restricted pairing code. The server
     * accepts this endpoint only from the registered owner Android device.
     */
    @Throws(IOException::class)
    fun createApprovedPairing(
        sessionType: String,
        targetPlatform: String,
        durationHours: Int?
    ): PairingResult {
        require(sessionType in setOf("temporary", "permanent")) {
            "Choose temporary or permanent access."
        }
        require(targetPlatform in setOf("windows", "android")) {
            "Choose Windows or Android."
        }
        if (sessionType == "temporary") {
            require(durationHours != null && durationHours in 1..720) {
                "Temporary access must be between 1 and 720 hours."
            }
        }

        val credential = credentials.load()
            ?: throw IOException("This Android device is not paired.")
        val payload = JSONObject()
            .put("session_type", sessionType)
            .put("target_platform", targetPlatform)
        if (sessionType == "temporary") payload.put("duration_hours", durationHours)

        val request = Request.Builder()
            .url("$baseUrl/api/device-agent/pairing")
            .header("Authorization", "Bearer ${credential.token}")
            .post(payload.toString().toRequestBody(jsonType))
            .build()
        val body = executeAuthenticated(request)
        if (!body.optBoolean("success")) {
            throw IOException(body.optString("error", "Could not create pairing code."))
        }
        val code = body.optString("pairing_code")
        val expires = body.optInt("expires_in_seconds", 0)
        if (!Regex("^[0-9]{8}$").matches(code) || expires !in 1..300) {
            throw IOException("The server returned an invalid pairing challenge.")
        }
        return PairingResult(
            code = code,
            expiresInSeconds = expires,
            sessionType = body.optString("session_type", sessionType),
            expiresAt = if (body.isNull("session_expires_at")) null
                else body.optLong("session_expires_at")
        )
    }

    @Throws(IOException::class)
    fun heartbeatAndSync(): SyncResult {
        rotateOrResumeCredentialRotation()
        val credential = credentials.load()
            ?: throw IOException("This Android device is not paired.")

        val heartbeat = Request.Builder()
            .url("$baseUrl/api/device-agent/heartbeat")
            .header("Authorization", "Bearer ${credential.token}")
            .post("{}".toRequestBody(jsonType))
            .build()
        executeAuthenticated(heartbeat)

        val permissionsRequest = Request.Builder()
            .url("$baseUrl/api/device-agent/permissions")
            .header("Authorization", "Bearer ${credential.token}")
            .get()
            .build()
        val body = executeAuthenticated(permissionsRequest)
        if (!body.optBoolean("success")) {
            throw IOException(body.optString("error", "Permission sync failed."))
        }
        val permissionObject = body.optJSONObject("permissions") ?: JSONObject()
        val permissions = mutableMapOf<String, Boolean>()
        val keys = permissionObject.keys()
        while (keys.hasNext()) {
            val action = keys.next()
            permissions[action] = permissionObject.optBoolean(action, false)
        }
        return SyncResult(
            deviceId = body.optString("device_id", credential.deviceId),
            platform = body.optString("platform", "android"),
            permissions = permissions,
            remoteExecutionEnabled = body.optBoolean("remote_execution_enabled", false),
            isOwnerDevice = body.optBoolean("is_owner_device", false),
            sessionType = body.optString("session_type", "permanent")
        )
    }

    /**
     * Rotate 14 days before expiry. Legacy credentials with no recorded expiry
     * rotate on first use. All staged secrets are persisted before the next
     * network step so process death and lost responses are retry-safe.
     */
    @Throws(IOException::class)
    private fun rotateOrResumeCredentialRotation() {
        var credential = credentials.load()
            ?: throw IOException("This Android device is not paired.")
        val now = System.currentTimeMillis() / 1000L

        if (credential.pendingToken == null &&
            !JarvisDeviceTokenRotationPolicy.shouldRotate(
                credential.credentialExpiresAt, now
            )
        ) return

        if (credential.pendingToken == null) {
            val nonce = credential.rotationNonce ?: createRotationNonce().also {
                credentials.saveRotationNonce(it)
            }
            credential = credentials.load()
                ?: throw IOException("Could not reload the Android device credential.")
            val begin = Request.Builder()
                .url("$baseUrl/api/device-agent/credential/rotation/begin")
                .header("Authorization", "Bearer ${credential.token}")
                .post(JSONObject().put("rotation_nonce", nonce).toString().toRequestBody(jsonType))
                .build()
            val body = executeJson(begin)
            if (!body.optBoolean("success") ||
                body.optString("device_id") != credential.deviceId
            ) throw IOException(body.optString("error", "Device credential rotation failed."))
            val replacement = body.optString("replacement_token")
            if (replacement.length < 32) {
                throw IOException("JARVIS returned an invalid replacement credential.")
            }
            // A failed encrypted write aborts before confirmation; the old
            // credential and persisted nonce remain available for a safe retry.
            credentials.savePendingToken(replacement)
        }

        val staged = credentials.load()
            ?: throw IOException("Could not reload the staged Android credential.")
        val pendingToken = staged.pendingToken
            ?: throw IOException("The replacement Android credential was not saved.")
        val confirm = Request.Builder()
            .url("$baseUrl/api/device-agent/credential/rotation/confirm")
            .header("Authorization", "Bearer $pendingToken")
            .post("{}".toRequestBody(jsonType))
            .build()
        val confirmed = executeJson(confirm)
        val expiry = confirmed.optLong("credential_expires_at", 0L)
        if (!confirmed.optBoolean("success") ||
            confirmed.optString("device_id") != staged.deviceId ||
            expiry <= now
        ) throw IOException(confirmed.optString("error", "JARVIS did not confirm the replacement credential."))

        credentials.promotePendingToken(expiry)
    }

    private fun createRotationNonce(): String {
        val bytes = ByteArray(32)
        SecureRandom().nextBytes(bytes)
        val nonce = Base64.encodeToString(
            bytes,
            Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING
        )
        if (!JarvisDeviceTokenRotationPolicy.isValidNonce(nonce)) {
            throw IOException("Could not create a valid device credential rotation nonce.")
        }
        return nonce
    }

    /**
     * Claims and executes only two read-only Android operations. This path is
     * compiled out of normal builds by default and also requires server relay
     * flags, owner approval, and a fresh per-device capability grant.
     */
    @Throws(IOException::class)
    fun pollAndExecuteOne(knownPermissions: Map<String, Boolean>) {
        if (!BuildConfig.JARVIS_ANDROID_REMOTE_EXECUTION) return
        val credential = credentials.load() ?: return

        val claim = Request.Builder()
            .url("$baseUrl/api/device-agent/commands/claim")
            .header("Authorization", "Bearer ${credential.token}")
            .post("{}".toRequestBody(jsonType))
            .build()
        val claimBody = try {
            executeAuthenticated(claim)
        } catch (error: HttpStatusException) {
            if (error.statusCode == 503) return
            throw error
        }
        if (!claimBody.optBoolean("success") || claimBody.optBoolean("execution_enabled").not()) return
        val command = claimBody.optJSONObject("command") ?: return
        val commandId = command.optString("command_id")
        val action = command.optString("action")
        val expiresValue = command.opt("expires_at")
        val leaseValue = command.opt("lease_expires_at")
        val rawArguments = command.opt("arguments")
        if (expiresValue !is Number || leaseValue !is Number || rawArguments !is JSONObject) return
        val expiresAt = expiresValue.toLong()
        val leaseExpiresAt = leaseValue.toLong()
        val arguments = rawArguments
        val now = System.currentTimeMillis() / 1000L
        if (!Regex("^[A-Za-z0-9_-]{20,100}$").matches(commandId) ||
            expiresAt <= now || leaseExpiresAt <= now || arguments.length() != 0
        ) return

        // Re-read grants immediately before local execution; never trust a stale UI snapshot.
        val permissionsRequest = Request.Builder()
            .url("$baseUrl/api/device-agent/permissions")
            .header("Authorization", "Bearer ${credential.token}")
            .get()
            .build()
        val permissionBody = executeAuthenticated(permissionsRequest)
        if (permissionBody.optString("platform") != "android" ||
            permissionBody.optString("device_id") != credential.deviceId
        ) throw IOException("JARVIS returned a permission snapshot for a different device.")
        val freshPermissions = permissionBody.optJSONObject("permissions") ?: JSONObject()
        val result = when {
            !AndroidOperationPolicy.isAllowed(action, arguments.length()) ->
                OperationResult(false, "unsupported_android_operation", "This Android agent supports read-only status and app listing only.")
            !permissionBody.optBoolean("success") ->
                OperationResult(false, "permission_sync_failed", "Could not refresh Android permissions.")
            knownPermissions[action] != true || !freshPermissions.optBoolean(action, false) ->
                OperationResult(false, "permission_not_granted", "The Android capability is not currently granted.")
            action == "device.status" ->
                OperationResult(
                    true,
                    "device_status_ok",
                    "Android ${Build.MANUFACTURER} ${Build.MODEL}; Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})."
                )
            action == "apps.list" ->
                listVisibleApps()
            else ->
                OperationResult(false, "unsupported_android_operation", "This Android agent supports read-only status and app listing only.")
        }

        val ackPayload = JSONObject()
            .put("status", if (result.ok) "completed" else "failed")
            .put("result_code", result.code)
            .put("result_summary", result.summary.take(500))
        val ack = Request.Builder()
            .url("$baseUrl/api/device-agent/commands/$commandId/ack")
            .header("Authorization", "Bearer ${credential.token}")
            .post(ackPayload.toString().toRequestBody(jsonType))
            .build()
        executeAuthenticated(ack)
    }

    private data class OperationResult(
        val ok: Boolean,
        val code: String,
        val summary: String
    )

    @Suppress("DEPRECATION")
    private fun listVisibleApps(): OperationResult {
        return try {
            val launcherIntent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
            val labels = appContext.packageManager
                .queryIntentActivities(launcherIntent, 0)
                .map { it.loadLabel(appContext.packageManager).toString().trim() }
                .filter { it.isNotBlank() }
                .distinct()
                .sorted()
                .take(20)
            OperationResult(
                true,
                "apps_list_ok",
                if (labels.isEmpty()) "No visible launchable apps were returned by Android." else
                    "Visible launchable apps: " + labels.joinToString(", ").take(430)
            )
        } catch (_: Exception) {
            OperationResult(false, "apps_list_unavailable", "Android could not list visible launchable apps.")
        }
    }

    fun revokeLocalCredential() {
        credentials.clear()
    }

    private fun executeAuthenticated(request: Request): JSONObject {
        // Keep the credential on 401. It may be expired while a staged
        // replacement is waiting for idempotent confirmation, or need owner
        // re-pairing; deleting it here would destroy crash recovery state.
        return executeJson(request)
    }

    private fun executeJson(request: Request): JSONObject {
        client.newCall(request).execute().use { response ->
            val raw = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                val message = try {
                    JSONObject(raw).optString("error", "JARVIS request failed.")
                } catch (_: Exception) {
                    "JARVIS request failed (HTTP ${response.code})."
                }
                throw HttpStatusException(response.code, message)
            }
            return try {
                JSONObject(raw)
            } catch (_: Exception) {
                throw IOException("JARVIS returned an invalid response.")
            }
        }
    }

    private class HttpStatusException(
        val statusCode: Int,
        message: String
    ) : IOException(message)
}

/** AES-GCM token storage backed by a non-exportable Android Keystore key. */
private class AndroidDeviceCredentialStore(context: Context) {
    private val prefs = context.getSharedPreferences("jarvis_device_agent", Context.MODE_PRIVATE)
    private val alias = "jarvis_device_agent_token_v1"

    data class Credential(
        val deviceId: String,
        val token: String,
        val credentialExpiresAt: Long?,
        val rotationNonce: String?,
        val pendingToken: String?
    )

    @Synchronized
    fun save(deviceId: String, token: String, expiresAt: Long?) {
        val encrypted = encrypt(token)
        val editor = prefs.edit()
            .putString("device_id", deviceId)
            .putString("token_iv", encrypted.first)
            .putString("token_ciphertext", encrypted.second)
            // A new pairing must not resume a stale rotation belonging to
            // the previous device credential stored on this installation.
            .remove("rotation_nonce_iv")
            .remove("rotation_nonce_ciphertext")
            .remove("pending_token_iv")
            .remove("pending_token_ciphertext")
        if (expiresAt == null) editor.remove("credential_expires_at")
        else editor.putLong("credential_expires_at", expiresAt)
        if (!editor.commit()) throw IOException("Could not securely store the Android device token.")
        if (load()?.let { it.deviceId == deviceId && it.token == token } != true) {
            throw IOException("Could not verify the Android device credential.")
        }
    }

    @Synchronized
    fun saveRotationNonce(nonce: String) {
        val encrypted = encrypt(nonce)
        if (!prefs.edit()
                .putString("rotation_nonce_iv", encrypted.first)
                .putString("rotation_nonce_ciphertext", encrypted.second)
                .commit()
        ) throw IOException("Could not securely store the rotation nonce.")
        if (load()?.rotationNonce != nonce) {
            throw IOException("Could not verify the saved rotation nonce.")
        }
    }

    @Synchronized
    fun savePendingToken(token: String) {
        val encrypted = encrypt(token)
        if (!prefs.edit()
                .putString("pending_token_iv", encrypted.first)
                .putString("pending_token_ciphertext", encrypted.second)
                .commit()
        ) throw IOException("Could not securely store the replacement device token.")
        if (load()?.pendingToken != token) {
            throw IOException("Could not verify the saved replacement device token.")
        }
    }

    @Synchronized
    fun promotePendingToken(expiresAt: Long) {
        val current = load() ?: throw IOException("Android device credential is unavailable.")
        val pending = current.pendingToken
            ?: throw IOException("No replacement Android device token is staged.")
        val encrypted = encrypt(pending)
        val committed = prefs.edit()
            .putString("token_iv", encrypted.first)
            .putString("token_ciphertext", encrypted.second)
            .putLong("credential_expires_at", expiresAt)
            .remove("pending_token_iv")
            .remove("pending_token_ciphertext")
            .remove("rotation_nonce_iv")
            .remove("rotation_nonce_ciphertext")
            .commit()
        if (!committed) throw IOException("Could not promote the replacement Android device token.")
        val verified = load()
        if (verified?.token != pending || verified.credentialExpiresAt != expiresAt ||
            verified.pendingToken != null || verified.rotationNonce != null
        ) throw IOException("Could not verify the promoted Android device token.")
    }

    @Synchronized
    fun load(): Credential? {
        val deviceId = prefs.getString("device_id", null) ?: return null
        return try {
            val token = decryptPreference("token_iv", "token_ciphertext") ?: return null
            Credential(
                deviceId = deviceId,
                token = token,
                credentialExpiresAt = if (prefs.contains("credential_expires_at"))
                    prefs.getLong("credential_expires_at", 0L).takeIf { it > 0L } else null,
                rotationNonce = decryptOptionalPreference(
                    "rotation_nonce_iv", "rotation_nonce_ciphertext"
                ),
                pendingToken = decryptOptionalPreference(
                    "pending_token_iv", "pending_token_ciphertext"
                )
            )
        } catch (_: Exception) {
            clear()
            null
        }
    }

    @Synchronized
    fun clear() {
        if (!prefs.edit().clear().commit()) {
            throw IOException("Could not clear the Android device credential store.")
        }
        try {
            val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            keyStore.deleteEntry(alias)
        } catch (_: Exception) {
            // Clearing encrypted preferences is sufficient if the key is unavailable.
        }
    }

    private fun encrypt(value: String): Pair<String, String> {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val encrypted = cipher.doFinal(value.toByteArray(Charsets.UTF_8))
        return Pair(
            Base64.encodeToString(cipher.iv, Base64.NO_WRAP),
            Base64.encodeToString(encrypted, Base64.NO_WRAP)
        )
    }

    private fun decryptPreference(ivKey: String, ciphertextKey: String): String? {
        val ivValue = prefs.getString(ivKey, null) ?: return null
        val ciphertextValue = prefs.getString(ciphertextKey, null) ?: return null
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(
            Cipher.DECRYPT_MODE,
            getOrCreateKey(),
            GCMParameterSpec(128, Base64.decode(ivValue, Base64.NO_WRAP))
        )
        return String(
            cipher.doFinal(Base64.decode(ciphertextValue, Base64.NO_WRAP)),
            Charsets.UTF_8
        ).takeIf { it.isNotBlank() }
    }

    private fun decryptOptionalPreference(ivKey: String, ciphertextKey: String): String? {
        val hasIv = prefs.contains(ivKey)
        val hasCiphertext = prefs.contains(ciphertextKey)
        if (!hasIv && !hasCiphertext) return null
        if (!hasIv || !hasCiphertext) throw IOException("Incomplete staged Android credential.")
        return decryptPreference(ivKey, ciphertextKey)
            ?: throw IOException("Empty staged Android credential.")
    }

    private fun getOrCreateKey(): SecretKey {
        val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = keyStore.getKey(alias, null) as? SecretKey
        if (existing != null) return existing

        val generator = KeyGenerator.getInstance(
            KeyProperties.KEY_ALGORITHM_AES,
            "AndroidKeyStore"
        )
        generator.init(
            KeyGenParameterSpec.Builder(
                alias,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }
}