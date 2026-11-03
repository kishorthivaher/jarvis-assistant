package com.jarvis.assistant

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Color as AndroidColor
import android.os.Bundle
import android.os.SystemClock
import android.view.View
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.TextButton
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat

private val JARVIS_BASE_URL = BuildConfig.JARVIS_BASE_URL
private val VOICE_ACCESS_URL = "$JARVIS_BASE_URL/auth/app-launch"

internal object JarvisOriginPolicy {
    fun isTrusted(baseUrl: String, candidateUrl: String?): Boolean {
        if (candidateUrl.isNullOrBlank()) return false
        return try {
            val base = java.net.URI(baseUrl)
            val candidate = java.net.URI(candidateUrl)
            fun effectivePort(uri: java.net.URI): Int = when {
                uri.port >= 0 -> uri.port
                uri.scheme.equals("https", ignoreCase = true) -> 443
                uri.scheme.equals("http", ignoreCase = true) -> 80
                else -> -1
            }
            base.isAbsolute && candidate.isAbsolute &&
                base.userInfo == null && candidate.userInfo == null &&
                base.scheme.equals(candidate.scheme, ignoreCase = true) &&
                base.host != null && base.host.equals(candidate.host, ignoreCase = true) &&
                effectivePort(base) == effectivePort(candidate)
        } catch (_: java.net.URISyntaxException) {
            false
        }
    }
}

class MainActivity : ComponentActivity() {
    private var actionBridge: JarvisAndroidActionBridge? = null
    private var pendingWebPermissionRequest: PermissionRequest? = null
    private lateinit var deviceAgent: JarvisAndroidDeviceAgent
    private val agentStatus = mutableStateOf("Android device not paired")
    private val permissionSummary = mutableStateOf("No device permissions synced")
    private val isOwnerMobile = mutableStateOf(false)
    private var agentLoop: Job? = null
    private var activeWebView: WebView? = null
    private val releasedWebViews = java.util.WeakHashMap<WebView, Boolean>()
    private var pausedAtElapsedRealtime: Long? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        deviceAgent = JarvisAndroidDeviceAgent(applicationContext)
        if (deviceAgent.isPaired()) JarvisDeviceSyncWorker.schedule(applicationContext)
        window.statusBarColor = AndroidColor.rgb(7, 17, 31)
        window.navigationBarColor = AndroidColor.rgb(7, 17, 31)
        window.decorView.systemUiVisibility = 0

        setContent {
            MaterialTheme {
                Surface(
                    modifier = Modifier.fillMaxSize(),
                    color = Color(0xFF07111F)
                ) {
                    var permissionResolved by remember { mutableStateOf(false) }
                    var micGranted by remember {
                        mutableStateOf(
                            ContextCompat.checkSelfPermission(
                                this@MainActivity,
                                Manifest.permission.RECORD_AUDIO
                            ) == PackageManager.PERMISSION_GRANTED
                        )
                    }
                    var showPairDialog by remember { mutableStateOf(false) }
                    var pairingCode by remember { mutableStateOf("") }
                    var showApprovalDialog by remember { mutableStateOf(false) }
                    var approvalPlatform by remember { mutableStateOf("windows") }
                    var approvalSession by remember { mutableStateOf("temporary") }
                    var approvalDurationHours by remember { mutableStateOf("2") }
                    var generatedPairingCode by remember { mutableStateOf("") }
                    val currentAgentStatus by agentStatus
                    val currentPermissionSummary by permissionSummary
                    val currentIsOwnerMobile by isOwnerMobile

                    val micPermissionLauncher = rememberLauncherForActivityResult(
                        ActivityResultContracts.RequestPermission()
                    ) { granted ->
                        micGranted = granted
                        permissionResolved = true
                    }

                    LaunchedEffect(Unit) {
                        if (micGranted) {
                            permissionResolved = true
                        } else {
                            micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
                        }
                    }

                    Box(modifier = Modifier.fillMaxSize()) {
                        if (permissionResolved) {
                            AndroidView(
                                modifier = Modifier.fillMaxSize(),
                                factory = { context ->
                                    WebView(context).apply {
                                        this@MainActivity.activeWebView = this
                                        setBackgroundColor(AndroidColor.rgb(7, 17, 31))
                                        settings.javaScriptEnabled = true
                                        // Keep Chromium Safe Browsing enabled for all WebView navigations.
                                        settings.safeBrowsingEnabled = true
                                        settings.domStorageEnabled = true
                                        settings.databaseEnabled = true
                                        settings.mediaPlaybackRequiresUserGesture = false
                                        settings.javaScriptCanOpenWindowsAutomatically = false
                                        settings.allowFileAccess = false
                                        settings.allowContentAccess = false
                                        settings.loadsImagesAutomatically = true
                                        settings.mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW
                                        CookieManager.getInstance().setAcceptCookie(true)
                                        // JARVIS does not need cross-site cookies; block third-party cookie access.
                                        CookieManager.getInstance().setAcceptThirdPartyCookies(this, false)
                                        val bridge = JarvisAndroidActionBridge(this@MainActivity)
                                        actionBridge = bridge
                                        if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
                                            val trustedOriginRule = java.net.URI(JARVIS_BASE_URL).let { uri ->
                                                "${uri.scheme}://${uri.rawAuthority}"
                                            }
                                            WebViewCompat.addWebMessageListener(
                                                this,
                                                "JarvisAndroid",
                                                setOf(trustedOriginRule)
                                            ) { _, message, sourceOrigin, isMainFrame, _ ->
                                                if (
                                                    isMainFrame &&
                                                    JarvisOriginPolicy.isTrusted(
                                                        JARVIS_BASE_URL,
                                                        sourceOrigin.toString()
                                                    )
                                                ) {
                                                    val messageData: String = message.data ?: ""
                                                    if (messageData.length in 1..1024) {
                                                        val payload = runCatching {
                                                            org.json.JSONObject(messageData)
                                                        }.getOrNull()
                                                        val command = payload?.optString("command").orEmpty()
                                                        if (
                                                            payload?.optString("type") == "voice_command" &&
                                                            command.length in 1..500
                                                        ) {
                                                            bridge.handleVoiceCommand(command)
                                                        }
                                                    }
                                                }
                                            }
                                        }

                                        webChromeClient = object : WebChromeClient() {
                                            override fun onPermissionRequest(request: PermissionRequest) {
                                                pendingWebPermissionRequest = request
                                                runOnUiThread {
                                                    // A WebView can be released while Android is dispatching
                                                    // the permission callback. Never grant a stale request.
                                                    if (
                                                        pendingWebPermissionRequest !== request ||
                                                        isFinishing || isDestroyed
                                                    ) {
                                                        runCatching { request.deny() }
                                                        return@runOnUiThread
                                                    }
                                                    val wantsAudio = request.resources.contains(
                                                        PermissionRequest.RESOURCE_AUDIO_CAPTURE
                                                    )
                                                    val trustedRequestOrigin = JarvisOriginPolicy.isTrusted(
                                                        JARVIS_BASE_URL,
                                                        request.origin?.toString()
                                                    )
                                                    val hasMicPermission =
                                                        ContextCompat.checkSelfPermission(
                                                            this@MainActivity,
                                                            Manifest.permission.RECORD_AUDIO
                                                        ) == PackageManager.PERMISSION_GRANTED

                                                    try {
                                                        if (wantsAudio && trustedRequestOrigin && hasMicPermission) {
                                                            // WebView permission callbacks can become stale during navigation
                                                            // or Activity teardown. Treat a failed grant as a denied request.
                                                            runCatching {
                                                                request.grant(
                                                                    arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE)
                                                                )
                                                            }.onFailure {
                                                                runCatching { request.deny() }
                                                            }
                                                        } else {
                                                            runCatching { request.deny() }
                                                        }
                                                    } finally {
                                                        if (pendingWebPermissionRequest === request) {
                                                            pendingWebPermissionRequest = null
                                                        }
                                                    }
                                                }
                                            }
                                        }

                                        webViewClient = object : WebViewClient() {
                                            override fun shouldOverrideUrlLoading(
                                                view: WebView?,
                                                request: WebResourceRequest?
                                            ): Boolean {
                                                return !JarvisOriginPolicy.isTrusted(
                                                    JARVIS_BASE_URL,
                                                    request?.url?.toString()
                                                )
                                            }

                                            override fun onPageFinished(view: WebView?, url: String?) {
                                                super.onPageFinished(view, url)
                                                if (JarvisOriginPolicy.isTrusted(JARVIS_BASE_URL, url) &&
                                                    url?.contains("/login") == false
                                                ) {
                                                    view?.evaluateJavascript(VOICE_ACCESS_PAGE_SCRIPT, null)
                                                }
                                            }
                                        }

                                        loadUrl(VOICE_ACCESS_URL)
                                    }
                                },
                                update = { view -> activeWebView = view },
                                onRelease = { view ->
                                    releaseWebView(view)
                                }
                            )

                            Column(
                                modifier = Modifier
                                    .align(Alignment.TopEnd)
                                    .padding(10.dp)
                                    .background(Color(0xEE102238), RoundedCornerShape(12.dp))
                                    .padding(10.dp)
                            ) {
                                Text("ANDROID DEVICE", color = Color(0xFF35C8F4), fontSize = 10.sp)
                                Text(currentAgentStatus, color = Color.White, fontSize = 11.sp)
                                Text(currentPermissionSummary, color = Color(0xFFB8C9D9), fontSize = 9.sp)
                                if (currentIsOwnerMobile) {
                                    Button(onClick = {
                                        generatedPairingCode = ""
                                        approvalPlatform = "windows"
                                        approvalSession = "temporary"
                                        approvalDurationHours = "2"
                                        showApprovalDialog = true
                                    }) { Text("Approve new device") }
                                }
                                if (!currentIsOwnerMobile) {
                                    Button(onClick = { showPairDialog = true }) {
                                        Text(if (deviceAgent.isPaired()) "Switch to owner mobile" else "Pair owner mobile")
                                    }
                                }
                            }
                        } else {
                            Box(
                                modifier = Modifier
                                    .fillMaxSize()
                                    .background(Color(0xFF07111F)),
                                contentAlignment = Alignment.Center
                            ) {
                                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                    CircularProgressIndicator(color = Color(0xFF35C8F4))
                                    Text(
                                        text = "Starting JARVIS Voice Assistant…",
                                        color = Color(0xFFB8C9D9),
                                        fontSize = 14.sp
                                    )
                                }
                            }
                        }
                    }

                    if (showPairDialog) {
                        AlertDialog(
                            onDismissRequest = { showPairDialog = false },
                            title = { Text("Pair Android device") },
                            text = {
                                Column {
                                    Text(
                                        if (deviceAgent.isPaired()) {
                                            "If this phone was previously paired as a regular device, revoke that old device entry in the website Devices page first. Then create the one-time Owner Mobile code and enter it here."
                                        } else {
                                            "Create the one-time Owner Mobile code in the JARVIS website Devices page, then enter it here."
                                        }
                                    )
                                    OutlinedTextField(
                                        value = pairingCode,
                                        onValueChange = { value ->
                                            pairingCode = value.filter { it.isDigit() }.take(8)
                                        },
                                        label = { Text("8-digit pairing code") },
                                        singleLine = true,
                                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword)
                                    )
                                }
                            },
                            confirmButton = {
                                TextButton(onClick = {
                                    val code = pairingCode
                                    if (!Regex("^[0-9]{8}$").matches(code)) {
                                        agentStatus.value = "Enter the 8-digit pairing code"
                                    } else {
                                        showPairDialog = false
                                        pairingCode = ""
                                        lifecycleScope.launch {
                                            agentStatus.value = "Pairing Android device…"
                                            try {
                                                val deviceId = withContext(Dispatchers.IO) {
                                                    deviceAgent.pair(code)
                                                }
                                                val sync = withContext(Dispatchers.IO) {
                                                    deviceAgent.heartbeatAndSync()
                                                }
                                                JarvisDeviceSyncWorker.schedule(applicationContext)
                                                agentStatus.value = "Paired: " + deviceId.take(8)
                                                isOwnerMobile.value = sync.isOwnerDevice
                                                val enabled = sync.permissions.filterValues { it }.keys.sorted()
                                                permissionSummary.value = if (enabled.isEmpty()) {
                                                    "All remote capabilities disabled"
                                                } else {
                                                    "Granted: " + enabled.joinToString(", ").take(100)
                                                }
                                            } catch (error: Exception) {
                                                agentStatus.value = error.message?.take(100)
                                                    ?: "Android pairing failed"
                                            }
                                        }
                                    }
                                }) { Text("Pair securely") }
                            },
                            dismissButton = {
                                TextButton(onClick = { showPairDialog = false }) { Text("Cancel") }
                            }
                        )
                    }

                    if (showApprovalDialog) {
                        AlertDialog(
                            onDismissRequest = { showApprovalDialog = false },
                            title = { Text("Approve a new JARVIS device") },
                            text = {
                                Column {
                                    Text("Only this paired owner mobile can create the one-time pairing code.")
                                    Text("Device type", color = Color(0xFF35C8F4))
                                    Row {
                                        TextButton(onClick = { approvalPlatform = "windows" }) {
                                            Text(if (approvalPlatform == "windows") "✓ Windows PC" else "Windows PC")
                                        }
                                        TextButton(onClick = { approvalPlatform = "android" }) {
                                            Text(if (approvalPlatform == "android") "✓ Android" else "Android")
                                        }
                                    }
                                    Text("Access session", color = Color(0xFF35C8F4))
                                    Row {
                                        TextButton(onClick = { approvalSession = "temporary" }) {
                                            Text(if (approvalSession == "temporary") "✓ Temporary" else "Temporary")
                                        }
                                        TextButton(onClick = { approvalSession = "permanent" }) {
                                            Text(if (approvalSession == "permanent") "✓ Permanent" else "Permanent")
                                        }
                                    }
                                    if (approvalSession == "temporary") {
                                        OutlinedTextField(
                                            value = approvalDurationHours,
                                            onValueChange = { approvalDurationHours = it.filter(Char::isDigit).take(3) },
                                            label = { Text("Duration in hours (1–720)") },
                                            singleLine = true,
                                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number)
                                        )
                                    }
                                    if (generatedPairingCode.isNotBlank()) {
                                        Text("One-time pairing code", color = Color(0xFF35C8F4))
                                        Text(
                                            generatedPairingCode.chunked(4).joinToString(" "),
                                            color = Color.White,
                                            fontSize = 24.sp
                                        )
                                        Text(
                                            "This one-time code expires in 5 minutes. Enter it only on your own selected device.",
                                            color = Color(0xFFB8C9D9),
                                            fontSize = 11.sp
                                        )
                                    }
                                }
                            },
                            confirmButton = {
                                TextButton(
                                    enabled = generatedPairingCode.isBlank(),
                                    onClick = {
                                        val hours = approvalDurationHours.toIntOrNull()
                                        if (approvalSession == "temporary" &&
                                            (hours == null || hours !in 1..720)
                                        ) {
                                            agentStatus.value = "Choose a duration from 1 to 720 hours."
                                        } else {
                                            lifecycleScope.launch {
                                                try {
                                                    agentStatus.value = "Creating owner-approved pairing code…"
                                                    val result = withContext(Dispatchers.IO) {
                                                        deviceAgent.createApprovedPairing(
                                                            approvalSession,
                                                            approvalPlatform,
                                                            if (approvalSession == "temporary") hours else null
                                                        )
                                                    }
                                                    generatedPairingCode = result.code
                                                    agentStatus.value = "Pairing code created by owner mobile."
                                                } catch (error: Exception) {
                                                    agentStatus.value = error.message?.take(100)
                                                        ?: "Owner approval failed."
                                                }
                                            }
                                        }
                                    }
                                ) { Text("Create code") }
                            },
                            dismissButton = {
                                TextButton(onClick = { showApprovalDialog = false }) { Text("Close") }
                            }
                        )
                    }

                    BackHandler(enabled = this@MainActivity.activeWebView?.canGoBack() == true) {
                        this@MainActivity.activeWebView?.goBack()
                    }
                }
            }
        }
    }

    /**
     * Idempotent WebView teardown shared by Compose release and Activity destruction.
     * A weak identity map prevents a late second callback from destroying the same
     * WebView twice without retaining already-released WebViews.
     */
    private fun releaseWebView(view: WebView) {
        if (releasedWebViews.put(view, true) != null) return

        val wasActive = activeWebView === view
        if (wasActive) {
            activeWebView = null
            actionBridge = null
        }

        pendingWebPermissionRequest?.let { pending ->
            runCatching { pending.deny() }
        }
        pendingWebPermissionRequest = null

        if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            runCatching {
                WebViewCompat.removeWebMessageListener(view, "JarvisAndroid")
            }
        }
        runCatching { view.stopLoading() }
        runCatching { view.webChromeClient = null }
        runCatching { view.webViewClient = WebViewClient() }
        runCatching { view.removeAllViews() }
        runCatching { view.destroy() }
    }

    override fun onResume() {
        super.onResume()
        activeWebView?.onResume()
        activeWebView?.resumeTimers()
        val pausedAt = pausedAtElapsedRealtime
        pausedAtElapsedRealtime = null
        if (pausedAt != null && SystemClock.elapsedRealtime() - pausedAt >= 60L * 60L * 1000L) {
            // Revalidate the server-side idle session when returning after an hour.
            // The server redirects expired sessions to the PIN screen.
            activeWebView?.reload()
        }
        if (!::deviceAgent.isInitialized || agentLoop?.isActive == true) return
        agentLoop = lifecycleScope.launch {
            while (isActive) {
                if (deviceAgent.isPaired()) {
                    try {
                        val sync = withContext(Dispatchers.IO) {
                            val snapshot = deviceAgent.heartbeatAndSync()
                            if (BuildConfig.JARVIS_ANDROID_REMOTE_EXECUTION) {
                                deviceAgent.pollAndExecuteOne(snapshot.permissions)
                            }
                            snapshot
                        }
                        agentStatus.value = "Paired: " + sync.deviceId.take(8)
                        isOwnerMobile.value = sync.isOwnerDevice
                        val enabled = sync.permissions.filterValues { it }.keys.sorted()
                        permissionSummary.value = if (enabled.isEmpty()) {
                            "All remote capabilities disabled"
                        } else {
                            "Granted: " + enabled.joinToString(", ").take(100)
                        }
                    } catch (error: Exception) {
                        agentStatus.value = error.message?.take(100) ?: "Device sync unavailable"
                    }
                } else {
                    agentStatus.value = "Android device not paired"
                    isOwnerMobile.value = false
                    permissionSummary.value = "Pair as the owner mobile from the JARVIS website Devices page"
                }
                delay(60_000)
            }
        }
    }

    override fun onPause() {
        pausedAtElapsedRealtime = SystemClock.elapsedRealtime()
        agentLoop?.cancel()
        agentLoop = null
        pendingWebPermissionRequest?.let { pending ->
            runCatching { pending.deny() }
        }
        pendingWebPermissionRequest = null
        activeWebView?.onPause()
        activeWebView?.pauseTimers()
        super.onPause()
    }

    @Deprecated("Retained for the Android contact picker result callback")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: android.content.Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        actionBridge?.onActivityResult(requestCode, resultCode, data)
    }

    override fun onDestroy() {
        agentLoop?.cancel()
        activeWebView?.let { webView -> releaseWebView(webView) }
        activeWebView = null
        actionBridge = null
        super.onDestroy()
    }
}

private val VOICE_ACCESS_PAGE_SCRIPT = """
(function () {
  function showVoiceAccessOnly() {
    try {
      document.documentElement.classList.add('jarvis-android-voice-only');
      document.body.classList.add('jarvis-android-voice-only');

      if (typeof window.jarvisShowView === 'function') {
        window.jarvisShowView('assistant');
      } else {
        document.querySelectorAll('.view-panel').forEach(function (panel) {
          panel.classList.toggle('active', panel.id === 'view-assistant');
        });
      }

      document.querySelectorAll('.view-panel').forEach(function (panel) {
        panel.classList.toggle('active', panel.id === 'view-assistant');
      });
    } catch (error) {
      console.warn('JARVIS Voice Access view setup failed', error);
    }
  }

  // Forward only the voice command sent to the existing /chat endpoint.
  // The native side validates the command and always asks before launching an action.
  if (!window.__jarvisAndroidFetchHook && window.JarvisAndroid &&
      typeof window.JarvisAndroid.postMessage === 'function') {
    window.__jarvisAndroidFetchHook = true;
    var originalFetch = window.fetch.bind(window);
    window.fetch = function(input, init) {
      try {
        var url = typeof input === 'string' ? input : (input && input.url) || '';
        var requestUrl = new URL(url, window.location.href);
        if (requestUrl.origin === window.location.origin &&
            requestUrl.pathname === '/chat' &&
            init && typeof init.body === 'string') {
          var payload = JSON.parse(init.body);
          if (payload && typeof payload.message === 'string' &&
              payload.message.length > 0 && payload.message.length <= 500) {
            window.JarvisAndroid.postMessage(JSON.stringify({
              type: 'voice_command',
              command: payload.message
            }));
          }
        }
      } catch (error) { console.debug('JARVIS native action bridge skipped', error); }
      return originalFetch(input, init);
    };
  }

  showVoiceAccessOnly();
  window.setTimeout(showVoiceAccessOnly, 500);
  window.setTimeout(showVoiceAccessOnly, 1200);
})();
""".trimIndent()
