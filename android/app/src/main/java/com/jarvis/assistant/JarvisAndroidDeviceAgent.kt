package com.jarvis.assistant

import android.content.Context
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
import java.util.concurrent.TimeUnit
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Android pairing + foreground heartbeat/permission-sync client.
 *
 * It intentionally does not poll or execute remote operations yet. The bearer
 * token is encrypted with an Android Keystore AES-GCM key and never logged.
 */
class JarvisAndroidDeviceAgent(context: Context) {
    private val appContext = context.applicationContext
    private val credentials = AndroidDeviceCredentialStore(appContext)
    private val client = OkHttpClient.Builder()
        .callTimeout(20, TimeUnit.SECONDS)
        .build()
    private val baseUrl = BuildConfig.JARVIS_BASE_URL.trimEnd('/')
    private val jsonType = "application/json; charset=utf-8".toMediaType()

    data class SyncResult(
        val deviceId: String,
        val platform: String,
        val permissions: Map<String, Boolean>,
        val remoteExecutionEnabled: Boolean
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
        credentials.save(deviceId, token)
        return deviceId
    }

    @Throws(IOException::class)
    fun heartbeatAndSync(): SyncResult {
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
            remoteExecutionEnabled = body.optBoolean("remote_execution_enabled", false)
        )
    }

    fun revokeLocalCredential() {
        credentials.clear()
    }

    private fun executeAuthenticated(request: Request): JSONObject {
        try {
            return executeJson(request)
        } catch (error: HttpStatusException) {
            if (error.statusCode == 401) credentials.clear()
            throw error
        }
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

    data class Credential(val deviceId: String, val token: String)

    @Synchronized
    fun save(deviceId: String, token: String) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val encrypted = cipher.doFinal(token.toByteArray(Charsets.UTF_8))
        val editor = prefs.edit()
            .putString("device_id", deviceId)
            .putString("token_iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            .putString("token_ciphertext", Base64.encodeToString(encrypted, Base64.NO_WRAP))
        if (!editor.commit()) throw IOException("Could not securely store the Android device token.")
    }

    @Synchronized
    fun load(): Credential? {
        val deviceId = prefs.getString("device_id", null) ?: return null
        val ivValue = prefs.getString("token_iv", null) ?: return null
        val ciphertextValue = prefs.getString("token_ciphertext", null) ?: return null
        return try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            val iv = Base64.decode(ivValue, Base64.NO_WRAP)
            val ciphertext = Base64.decode(ciphertextValue, Base64.NO_WRAP)
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(128, iv))
            val token = String(cipher.doFinal(ciphertext), Charsets.UTF_8)
            if (token.isBlank()) throw IOException("Stored device token is empty.")
            Credential(deviceId, token)
        } catch (_: Exception) {
            clear()
            null
        }
    }

    @Synchronized
    fun clear() {
        prefs.edit().clear().commit()
        try {
            val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            keyStore.deleteEntry(alias)
        } catch (_: Exception) {
            // Clearing the encrypted preference is sufficient if the key is unavailable.
        }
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
