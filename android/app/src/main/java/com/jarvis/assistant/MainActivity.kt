package com.jarvis.assistant

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Send
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import java.util.concurrent.TimeUnit

private const val JARVIS_BASE_URL = "https://jarvis-assistant-f5tw.onrender.com"
private val Bg = Color(0xFF07111F)
private val Panel = Color(0xFF101E30)
private val Cyan = Color(0xFF35C8F4)
private val Muted = Color(0xFF9BB2C8)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { JarvisApp() }
    }
}

private class PersistentCookieJar(context: android.content.Context) : CookieJar {
    private val prefs = context.getSharedPreferences("jarvis_session", android.content.Context.MODE_PRIVATE)
    private val keyAlias = "jarvis_android_cookie_key"
    private var cookies: List<Cookie> = load()

    @Synchronized
    override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
        val merged = this.cookies.filterNot { old -> cookies.any { it.name == old.name && it.domain == old.domain && it.path == old.path } }
            .toMutableList()
        merged.addAll(cookies.filterNot { it.expiresAt < System.currentTimeMillis() })
        this.cookies = merged
        persist()
    }

    @Synchronized
    override fun loadForRequest(url: HttpUrl): List<Cookie> {
        cookies = cookies.filter { it.expiresAt >= System.currentTimeMillis() }
        return cookies.filter { it.matches(url) }
    }

    @Synchronized
    fun clear() {
        cookies = emptyList()
        prefs.edit().remove("cookies").apply()
    }

    private fun persist() {
        val array = JSONArray()
        cookies.forEach { c ->
            array.put(JSONObject().apply {
                put("name", c.name)
                put("value", c.value)
                put("domain", c.domain)
                put("hostOnly", c.hostOnly)
                put("path", c.path)
                put("expiresAt", c.expiresAt)
                put("secure", c.secure)
                put("httpOnly", c.httpOnly)
            })
        }
        prefs.edit().putString("cookies", encrypt(array.toString())).apply()
    }

    private fun secretKey(): SecretKey {
        val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = keyStore.getKey(keyAlias, null) as? SecretKey
        if (existing != null) return existing

        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                keyAlias,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }

    private fun encrypt(value: String): String {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, secretKey())
        val encrypted = cipher.doFinal(value.toByteArray(Charsets.UTF_8))
        return Base64.encodeToString(cipher.iv + encrypted, Base64.NO_WRAP)
    }

    private fun decrypt(value: String): String {
        val packed = Base64.decode(value, Base64.NO_WRAP)
        require(packed.size > 12) { "Invalid encrypted session data." }
        val iv = packed.copyOfRange(0, 12)
        val encrypted = packed.copyOfRange(12, packed.size)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(128, iv))
        return String(cipher.doFinal(encrypted), Charsets.UTF_8)
    }

    private fun load(): List<Cookie> {
        return try {
            val encrypted = prefs.getString("cookies", null) ?: return emptyList()
            val array = JSONArray(decrypt(encrypted))
            buildList {
                for (i in 0 until array.length()) {
                    val item = array.getJSONObject(i)
                    val builder = Cookie.Builder()
                        .name(item.getString("name"))
                        .value(item.getString("value"))
                        .path(item.getString("path"))
                        .expiresAt(item.getLong("expiresAt"))
                    if (item.optBoolean("hostOnly")) builder.hostOnlyDomain(item.getString("domain"))
                    else builder.domain(item.getString("domain"))
                    if (item.optBoolean("secure")) builder.secure()
                    if (item.optBoolean("httpOnly")) builder.httpOnly()
                    builder.build().let { cookie -> if (cookie.expiresAt >= System.currentTimeMillis()) add(cookie) }
                }
            }
        } catch (_: Exception) { emptyList() }
    }
}

private data class UsageStats(
    val date: String,
    val requests: Int,
    val requestLimit: Int,
    val remainingRequests: Int,
    val promptTokens: Int,
    val completionTokens: Int,
    val totalTokens: Int,
    val tokenLimit: Int,
    val remainingTokens: Int,
    val percentage: Double
)

private class JarvisApi(context: android.content.Context) {
    private val cookieJar = PersistentCookieJar(context)
    private val client = OkHttpClient.Builder()
        .cookieJar(cookieJar)
        .connectTimeout(60, TimeUnit.SECONDS)
        .readTimeout(75, TimeUnit.SECONDS)
        .writeTimeout(15, TimeUnit.SECONDS)
        .followRedirects(false)
        .build()
    private val jsonType = "application/json; charset=utf-8".toMediaType()

    private suspend fun request(path: String, payload: JSONObject? = null): JSONObject = withContext(Dispatchers.IO) {
        val builder = Request.Builder().url("$JARVIS_BASE_URL$path").header("Accept", "application/json")
        if (payload != null) builder.post(payload.toString().toRequestBody(jsonType))
        val response = client.newCall(builder.build()).execute()
        response.use {
            val body = it.body?.string().orEmpty()
            if (!it.isSuccessful) {
                val message = try { JSONObject(body).optString("message", "Server error (${it.code})") }
                    catch (_: Exception) { "JARVIS server returned HTTP ${it.code}" }
                throw IllegalStateException(message)
            }
            JSONObject(body.ifBlank { "{}" })
        }
    }

    suspend fun requestPinOtp(): String {
        val result = request("/auth/forgot", JSONObject())
        if (!result.optBoolean("success")) throw IllegalStateException(result.optString("message", "Could not send recovery OTP."))
        return result.optString("message", "Recovery OTP sent to your email.")
    }

    suspend fun verifyPinOtp(otp: String): String {
        val result = request("/auth/verify-otp", JSONObject().put("otp", otp))
        if (!result.optBoolean("success")) throw IllegalStateException(result.optString("message", "OTP verification failed."))
        return result.optString("message", "OTP verified.")
    }

    suspend fun resetPin(pin: String): String {
        val result = request("/auth/reset-pin", JSONObject().put("pin", pin))
        if (!result.optBoolean("success")) throw IllegalStateException(result.optString("message", "PIN reset failed."))
        return result.optString("message", "PIN updated successfully.")
    }

    suspend fun login(pin: String): String {
        val result = request("/auth/login", JSONObject().put("pin", pin))
        if (!result.optBoolean("success")) throw IllegalStateException(result.optString("message", "Login failed"))
        return result.optString("message", "Welcome back, Boss.")
    }

    suspend fun checkSession(): Boolean = try {
        request("/history")
        true
    } catch (_: Exception) { false }

    suspend fun history(): List<Pair<String, String>> {
        val result = request("/history")
        val messages = result.optJSONArray("messages") ?: JSONArray()
        return buildList {
            for (i in 0 until messages.length()) {
                val item = messages.optJSONObject(i) ?: continue
                val role = item.optString("role")
                val content = item.optString("content")
                if (role in listOf("user", "assistant") && content.isNotBlank()) add(role to content)
            }
        }
    }

    suspend fun usage(): UsageStats {
        val result = request("/usage")
        return UsageStats(
            date = result.optString("date", "Today"),
            requests = result.optInt("requests"),
            requestLimit = result.optInt("request_limit"),
            remainingRequests = result.optInt("remaining_requests"),
            promptTokens = result.optInt("prompt_tokens"),
            completionTokens = result.optInt("completion_tokens"),
            totalTokens = result.optInt("total_tokens"),
            tokenLimit = result.optInt("token_limit"),
            remainingTokens = result.optInt("remaining_tokens"),
            percentage = result.optDouble("token_percentage")
        )
    }

    suspend fun chat(message: String): String {
        val result = request("/chat", JSONObject().put("message", message))
        return result.optString("reply", "JARVIS could not return a reply.")
    }

    suspend fun logout() {
        try { request("/auth/logout", JSONObject()) } finally { cookieJar.clear() }
    }
}

@Composable
private fun JarvisApp() {
    val context = LocalContext.current
    val api = remember { JarvisApi(context.applicationContext) }
    val scope = rememberCoroutineScope()
    var authenticated by remember { mutableStateOf<Boolean?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var pin by remember { mutableStateOf("") }
    var forgotStage by remember { mutableStateOf(0) }
    var recoveryOtp by remember { mutableStateOf("") }
    var newPin by remember { mutableStateOf("") }
    var confirmPin by remember { mutableStateOf("") }
    var draft by remember { mutableStateOf("") }
    var listening by remember { mutableStateOf(false) }
    val messages = remember { mutableStateListOf<Pair<String, String>>() }
    var usage by remember { mutableStateOf<UsageStats?>(null) }

    val tts = remember {
        TextToSpeech(context) { status ->
            if (status == TextToSpeech.SUCCESS) {
                // The device's installed voice determines the available language.
            }
        }
    }
    DisposableEffect(tts) {
        onDispose { tts.stop(); tts.shutdown() }
    }

    fun speak(text: String) {
        val containsTamil = text.any { it in '\u0B80'..'\u0BFF' }
        val preferred = if (containsTamil) Locale("ta", "IN") else Locale("en", "IN")
        val fallback = Locale("en", "IN")
        tts.language = if (tts.isLanguageAvailable(preferred) >= TextToSpeech.LANG_AVAILABLE) preferred else fallback
        tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "jarvis-reply")
    }

    fun loadUsage() {
        scope.launch {
            try { usage = api.usage() }
            catch (e: Exception) { error = e.message ?: "Usage information unavailable." }
        }
    }

    fun loadHistory() {
        scope.launch {
            try {
                messages.clear()
                messages.addAll(api.history())
                if (messages.isEmpty()) messages.add("assistant" to "Vanakkam Boss! Naan JARVIS. Sollunga, enna help venum?")
            } catch (e: Exception) {
                error = e.message ?: "Could not load conversation."
                authenticated = false
            }
        }
    }

    LaunchedEffect(Unit) {
        authenticated = api.checkSession()
        if (authenticated == true) { loadHistory(); loadUsage() }
    }

    // Keep the native app in sync with messages sent from the website.
    // Both clients use the same persistent JARVIS conversation identity.
    LaunchedEffect(authenticated) {
        if (authenticated == true) {
            while (true) {
                delay(5000)
                if (!busy) {
                    try {
                        val latestMessages = api.history()
                        if (latestMessages != messages.toList()) {
                            messages.clear()
                            messages.addAll(latestMessages)
                        }
                        usage = api.usage()
                    } catch (_: Exception) {
                        // A temporary network failure should not interrupt chat.
                    }
                }
            }
        }
    }

    fun sendMessage(value: String) {
        val text = value.trim()
        if (text.isEmpty() || busy) return
        messages.add("user" to text)
        draft = ""
        error = ""
        busy = true
        scope.launch {
            try {
                val reply = api.chat(text)
                messages.add("assistant" to reply)
                speak(reply)
                loadUsage()
            } catch (e: Exception) {
                error = e.message ?: "Connection problem. Please try again."
            } finally { busy = false }
        }
    }

    val speechPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) {
            val activity = context as? Activity
            if (activity != null && SpeechRecognizer.isRecognitionAvailable(context)) {
                val recognizer = SpeechRecognizer.createSpeechRecognizer(context)
                recognizer.setRecognitionListener(object : RecognitionListener {
                    override fun onReadyForSpeech(params: Bundle?) { listening = true; error = "" }
                    override fun onBeginningOfSpeech() { }
                    override fun onRmsChanged(rmsdB: Float) { }
                    override fun onBufferReceived(buffer: ByteArray?) { }
                    override fun onEndOfSpeech() { listening = false }
                    override fun onError(errorCode: Int) { listening = false; error = "Voice recognition unavailable. Please try again." ; recognizer.destroy() }
                    override fun onResults(results: Bundle?) {
                        listening = false
                        val spoken = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
                        recognizer.destroy()
                        if (!spoken.isNullOrBlank()) sendMessage(spoken)
                    }
                    override fun onPartialResults(partialResults: Bundle?) { }
                    override fun onEvent(eventType: Int, params: Bundle?) { }
                })
                val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ta-IN")
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "ta-IN")
                    putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, false)
                }
                recognizer.startListening(intent)
            } else error = "Speech recognition is not available on this device."
        } else error = "Microphone permission is required for voice input."
    }

    MaterialTheme {
        Surface(modifier = Modifier.fillMaxSize(), color = Bg) {
            if (authenticated == null) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = Cyan)
                }
            } else if (authenticated == false) {
                LoginScreen(
                    pin = pin,
                    onPinChange = { pin = it },
                    busy = busy,
                    error = error,
                    forgotStage = forgotStage,
                    otp = recoveryOtp,
                    onOtpChange = { if (it.length <= 6 && it.all(Char::isDigit)) recoveryOtp = it },
                    newPin = newPin,
                    onNewPinChange = { if (it.length <= 6 && it.all(Char::isDigit)) newPin = it },
                    confirmPin = confirmPin,
                    onConfirmPinChange = { if (it.length <= 6 && it.all(Char::isDigit)) confirmPin = it },
                    onLogin = {
                        if (pin.length != 6 || pin.any { !it.isDigit() }) {
                            error = "Enter your 6-digit JARVIS PIN."
                        } else {
                            busy = true; error = ""
                            scope.launch {
                                try {
                                    api.login(pin)
                                    pin = ""
                                    authenticated = true
                                    loadHistory()
                                    loadUsage()
                                } catch (e: Exception) { error = e.message ?: "Login failed." }
                                finally { busy = false }
                            }
                        }
                    },
                    onForgot = { forgotStage = 1; error = "" },
                    onBackToLogin = { forgotStage = 0; recoveryOtp = ""; newPin = ""; confirmPin = ""; error = "" },
                    onSendOtp = {
                        busy = true; error = ""
                        scope.launch {
                            try { error = api.requestPinOtp(); forgotStage = 2 }
                            catch (e: Exception) { error = e.message ?: "Could not send recovery OTP." }
                            finally { busy = false }
                        }
                    },
                    onVerifyOtp = {
                        if (recoveryOtp.length != 6) error = "Enter the 6-digit OTP."
                        else {
                            busy = true; error = ""
                            scope.launch {
                                try { error = api.verifyPinOtp(recoveryOtp); forgotStage = 3 }
                                catch (e: Exception) { error = e.message ?: "OTP verification failed." }
                                finally { busy = false }
                            }
                        }
                    },
                    onResetPin = {
                        if (newPin.length != 6) error = "New PIN must contain exactly 6 digits."
                        else if (newPin != confirmPin) error = "PINs do not match."
                        else {
                            busy = true; error = ""
                            scope.launch {
                                try {
                                    error = api.resetPin(newPin)
                                    pin = ""
                                    recoveryOtp = ""; newPin = ""; confirmPin = ""
                                    forgotStage = 0
                                } catch (e: Exception) { error = e.message ?: "PIN reset failed." }
                                finally { busy = false }
                            }
                        }
                    }
                )
            } else {
                ChatScreen(
                    messages = messages,
                    draft = draft,
                    onDraftChange = { draft = it },
                    busy = busy,
                    listening = listening,
                    error = error,
                    usage = usage,
                    onSend = { sendMessage(draft) },
                    onQuickAction = { sendMessage(it) },
                    onStopSpeaking = { tts.stop() },
                    onVoice = {
                        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                            speechPermission.launch(Manifest.permission.RECORD_AUDIO)
                        } else speechPermission.launch(Manifest.permission.RECORD_AUDIO)
                    },
                    onLogout = {
                        busy = true
                        scope.launch {
                            try { api.logout() } catch (_: Exception) { }
                            messages.clear(); authenticated = false; busy = false
                        }
                    }
                )
            }
        }
    }
}

@Composable
private fun LoginScreen(
    pin: String,
    onPinChange: (String) -> Unit,
    busy: Boolean,
    error: String,
    forgotStage: Int,
    otp: String,
    onOtpChange: (String) -> Unit,
    newPin: String,
    onNewPinChange: (String) -> Unit,
    confirmPin: String,
    onConfirmPinChange: (String) -> Unit,
    onLogin: () -> Unit,
    onForgot: () -> Unit,
    onBackToLogin: () -> Unit,
    onSendOtp: () -> Unit,
    onVerifyOtp: () -> Unit,
    onResetPin: () -> Unit
) {
    Column(
        modifier = Modifier.fillMaxSize().padding(28.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Box(Modifier.size(88.dp).background(Cyan.copy(alpha = 0.13f), CircleShape), contentAlignment = Alignment.Center) {
            Text("J", color = Cyan, fontSize = 48.sp, fontWeight = FontWeight.Bold)
        }
        Spacer(Modifier.height(20.dp))
        Text("JARVIS", color = Cyan, fontSize = 30.sp, fontWeight = FontWeight.Bold, letterSpacing = 5.sp)
        Text("PERSONAL AI ASSISTANT", color = Muted, fontSize = 11.sp, letterSpacing = 2.sp)
        Spacer(Modifier.height(28.dp))
        when (forgotStage) {
            0 -> {
                Text("Enter Your PIN", color = Color.White, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(14.dp))
                OutlinedTextField(
                    value = pin,
                    onValueChange = { if (it.length <= 6 && it.all(Char::isDigit)) onPinChange(it) },
                    label = { Text("6-digit PIN") },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                    modifier = Modifier.fillMaxWidth()
                )
                Spacer(Modifier.height(16.dp))
                Button(onClick = onLogin, enabled = !busy, modifier = Modifier.fillMaxWidth(), colors = ButtonDefaults.buttonColors(containerColor = Cyan, contentColor = Bg)) {
                    if (busy) CircularProgressIndicator(modifier = Modifier.size(18.dp), color = Bg, strokeWidth = 2.dp)
                    else Text("UNLOCK JARVIS", fontWeight = FontWeight.Bold)
                }
                androidx.compose.material3.TextButton(onClick = onForgot, enabled = !busy) {
                    Text("Forgot PIN?", color = Cyan)
                }
            }
            1 -> {
                Text("Reset PIN", color = Color.White, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                Text("A recovery OTP will be sent to your registered recovery email.", color = Muted, fontSize = 12.sp)
                Spacer(Modifier.height(18.dp))
                Button(onClick = onSendOtp, enabled = !busy, modifier = Modifier.fillMaxWidth(), colors = ButtonDefaults.buttonColors(containerColor = Cyan, contentColor = Bg)) {
                    if (busy) CircularProgressIndicator(Modifier.size(18.dp), color = Bg, strokeWidth = 2.dp)
                    else Text("SEND OTP TO EMAIL", fontWeight = FontWeight.Bold)
                }
                androidx.compose.material3.TextButton(onClick = onBackToLogin) { Text("Back to Login", color = Cyan) }
            }
            2 -> {
                Text("Verify Recovery OTP", color = Color.White, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(
                    value = otp, onValueChange = onOtpChange, label = { Text("6-digit OTP") },
                    singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                    modifier = Modifier.fillMaxWidth()
                )
                Spacer(Modifier.height(14.dp))
                Button(onClick = onVerifyOtp, enabled = !busy, modifier = Modifier.fillMaxWidth(), colors = ButtonDefaults.buttonColors(containerColor = Cyan, contentColor = Bg)) {
                    if (busy) CircularProgressIndicator(Modifier.size(18.dp), color = Bg, strokeWidth = 2.dp)
                    else Text("VERIFY OTP", fontWeight = FontWeight.Bold)
                }
                androidx.compose.material3.TextButton(onClick = onBackToLogin) { Text("Cancel", color = Cyan) }
            }
            else -> {
                Text("Choose a New PIN", color = Color.White, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(12.dp))
                OutlinedTextField(
                    value = newPin, onValueChange = onNewPinChange, label = { Text("New 6-digit PIN") },
                    singleLine = true, visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                    modifier = Modifier.fillMaxWidth()
                )
                Spacer(Modifier.height(10.dp))
                OutlinedTextField(
                    value = confirmPin, onValueChange = onConfirmPinChange, label = { Text("Confirm new PIN") },
                    singleLine = true, visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                    modifier = Modifier.fillMaxWidth()
                )
                Spacer(Modifier.height(14.dp))
                Button(onClick = onResetPin, enabled = !busy, modifier = Modifier.fillMaxWidth(), colors = ButtonDefaults.buttonColors(containerColor = Cyan, contentColor = Bg)) {
                    if (busy) CircularProgressIndicator(Modifier.size(18.dp), color = Bg, strokeWidth = 2.dp)
                    else Text("SAVE NEW PIN", fontWeight = FontWeight.Bold)
                }
                androidx.compose.material3.TextButton(onClick = onBackToLogin) { Text("Back to Login", color = Cyan) }
            }
        }
        if (error.isNotBlank()) {
            Spacer(Modifier.height(14.dp))
            Text(error, color = if (error.contains("success", true) || error.contains("verified", true) || error.contains("sent", true)) Cyan else Color(0xFFFFB86B), fontSize = 13.sp)
        }
        Spacer(Modifier.height(24.dp))
        Text("Secure connection to your JARVIS cloud", color = Muted, fontSize = 12.sp)
    }
}

@Composable
private fun ChatScreen(
    messages: List<Pair<String, String>>,
    draft: String,
    onDraftChange: (String) -> Unit,
    busy: Boolean,
    listening: Boolean,
    error: String,
    usage: UsageStats?,
    onSend: () -> Unit,
    onQuickAction: (String) -> Unit,
    onStopSpeaking: () -> Unit,
    onVoice: () -> Unit,
    onLogout: () -> Unit
) {
    val listState = rememberLazyListState()
    LaunchedEffect(messages.size) {
        if (messages.isNotEmpty()) listState.animateScrollToItem(messages.lastIndex)
    }
    Column(Modifier.fillMaxSize().background(Bg)) {
        Row(
            modifier = Modifier.fillMaxWidth().background(Panel).padding(horizontal = 18.dp, vertical = 16.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Box(Modifier.size(42.dp).background(Cyan.copy(alpha = 0.15f), CircleShape), contentAlignment = Alignment.Center) {
                Text("J", color = Cyan, fontSize = 25.sp, fontWeight = FontWeight.Bold)
            }
            Column(Modifier.weight(1f).padding(start = 12.dp)) {
                Text("JARVIS", color = Color.White, fontWeight = FontWeight.Bold, letterSpacing = 2.sp)
                Text("ONLINE · YOUR PERSONAL AI", color = Cyan, fontSize = 10.sp)
            }
            TextButtonCompat(onClick = onLogout)
        }
        UsageDashboard(usage)
        Row(
            modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 10.dp, vertical = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            QuickActionButton("Time", "time", onQuickAction)
            QuickActionButton("Date", "today date enna", onQuickAction)
            QuickActionButton("Calculator", "calculate 10 + 20", onQuickAction)
            QuickActionButton("YouTube", "open youtube", onQuickAction)
            Button(onClick = onStopSpeaking, contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 12.dp, vertical = 7.dp), colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF17243A), contentColor = Color.White)) { Text("Stop Speaking", fontSize = 11.sp, maxLines = 1) }
        }
        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth().padding(horizontal = 12.dp),
            state = listState,
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            item { Spacer(Modifier.height(6.dp)) }
            items(messages) { item ->
                val isUser = item.first == "user"
                Row(Modifier.fillMaxWidth(), horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start) {
                    Column(
                        Modifier.fillMaxWidth(0.88f)
                            .background(if (isUser) Color(0xFF123D57) else Panel, RoundedCornerShape(16.dp))
                            .padding(14.dp)
                    ) {
                        Text(if (isUser) "YOU" else "JARVIS", color = if (isUser) Color(0xFF9EDFFF) else Cyan, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                        Spacer(Modifier.height(5.dp))
                        Text(item.second, color = Color(0xFFEAF4FF), fontSize = 15.sp, lineHeight = 22.sp)
                    }
                }
            }
            if (busy) item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    CircularProgressIndicator(Modifier.size(16.dp), color = Cyan, strokeWidth = 2.dp)
                    Text("  JARVIS is thinking...", color = Muted, fontSize = 12.sp)
                }
            }
        }
        if (error.isNotBlank()) Text(error, color = Color(0xFFFFB86B), fontSize = 12.sp, modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp))
        if (listening) Text("Listening... Speak now", color = Cyan, modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp))
        Row(
            modifier = Modifier.fillMaxWidth().background(Panel).padding(10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            IconButton(onClick = onVoice, enabled = !busy) {
                Icon(Icons.Default.Mic, contentDescription = "Speak", tint = if (listening) Color(0xFFFFB86B) else Cyan)
            }
            OutlinedTextField(
                value = draft,
                onValueChange = onDraftChange,
                modifier = Modifier.weight(1f),
                placeholder = { Text("Message JARVIS...", color = Muted) },
                textStyle = androidx.compose.ui.text.TextStyle(color = Color.White),
                colors = androidx.compose.material3.OutlinedTextFieldDefaults.colors(
                    focusedTextColor = Color.White,
                    unfocusedTextColor = Color.White,
                    disabledTextColor = Muted,
                    cursorColor = Cyan,
                    focusedBorderColor = Cyan,
                    unfocusedBorderColor = Muted,
                    focusedContainerColor = Color(0xFF0B1425),
                    unfocusedContainerColor = Color(0xFF0B1425),
                    focusedPlaceholderColor = Muted,
                    unfocusedPlaceholderColor = Muted
                ),
                maxLines = 4
            )
            IconButton(onClick = onSend, enabled = !busy && draft.isNotBlank()) {
                Icon(Icons.Default.Send, contentDescription = "Send", tint = Cyan)
            }
        }
    }
}

@Composable
private fun UsageDashboard(usage: UsageStats?) {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp)
            .background(Panel, RoundedCornerShape(16.dp)).padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(9.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("⚡ API USAGE DASHBOARD", color = Color.White, fontWeight = FontWeight.Bold, fontSize = 12.sp)
            Spacer(Modifier.weight(1f))
            Text("● LIVE", color = Cyan, fontSize = 10.sp, fontWeight = FontWeight.Bold)
        }
        if (usage == null) {
            Text("Loading usage...", color = Muted, fontSize = 12.sp)
        } else {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                UsageTile("Today's Requests", "${usage.requests} / ${usage.requestLimit}", Modifier.weight(1f))
                UsageTile("Today's Tokens", "${usage.totalTokens} / ${usage.tokenLimit}", Modifier.weight(1f))
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                UsageTile("Remaining Requests", usage.remainingRequests.toString(), Modifier.weight(1f))
                UsageTile("Remaining Tokens", usage.remainingTokens.toString(), Modifier.weight(1f))
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Daily Token Usage", color = Muted, fontSize = 11.sp)
                Spacer(Modifier.weight(1f))
                Text("${"%.2f".format(Locale.US, usage.percentage)}%", color = Cyan, fontSize = 11.sp)
            }
            Box(Modifier.fillMaxWidth().height(8.dp).background(Color(0xFF26334A), CircleShape)) {
                Box(
                    Modifier.fillMaxWidth((usage.percentage / 100.0).coerceIn(0.0, 1.0).toFloat())
                        .height(8.dp).background(Cyan, CircleShape)
                )
            }
            Text(
                "Date: ${usage.date}  •  Prompt: ${usage.promptTokens}  •  Completion: ${usage.completionTokens}",
                color = Muted, fontSize = 10.sp
            )
        }
    }
}

@Composable
private fun UsageTile(label: String, value: String, modifier: Modifier = Modifier) {
    Column(
        modifier.background(Color(0xFF0B1425), RoundedCornerShape(10.dp)).padding(9.dp)
    ) {
        Text(label, color = Muted, fontSize = 9.sp)
        Text(value, color = Color.White, fontSize = 14.sp, fontWeight = FontWeight.Bold, maxLines = 1)
    }
}

@Composable
private fun QuickActionButton(label: String, command: String, onClick: (String) -> Unit) {
    Button(
        onClick = { onClick(command) },
        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 12.dp, vertical = 7.dp),
        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF17243A), contentColor = Color.White)
    ) { Text(label, fontSize = 11.sp, maxLines = 1) }
}

@Composable
private fun TextButtonCompat(onClick: () -> Unit) {
    androidx.compose.material3.TextButton(onClick = onClick) {
        Text("LOGOUT", color = Muted, fontSize = 10.sp)
    }
}
