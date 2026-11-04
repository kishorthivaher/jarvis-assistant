package com.jarvis.assistant

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Color as AndroidColor
import android.os.Bundle
import android.view.View
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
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
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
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
private val VOICE_ACCESS_URL = "$JARVIS_BASE_URL/"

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

    fun originRule(baseUrl: String): String? {
        return try {
            val uri = java.net.URI(baseUrl)
            if (!uri.isAbsolute || uri.host.isNullOrBlank() || uri.userInfo != null) return null
            val scheme = uri.scheme.lowercase()
            if (scheme != "https" && scheme != "http") return null
            val port = when {
                uri.port < 0 -> ""
                scheme == "https" && uri.port == 443 -> ""
                scheme == "http" && uri.port == 80 -> ""
                else -> ":${uri.port}"
            }
            "$scheme://${uri.host.lowercase()}$port"
        } catch (_: java.net.URISyntaxException) {
            null
        }
    }

    fun allowsWebPermission(
        baseUrl: String,
        candidateOrigin: String?,
        requestedResources: Set<String>,
        audioCaptureResource: String
    ): Boolean {
        return isTrusted(baseUrl, candidateOrigin) &&
            requestedResources.isNotEmpty() &&
            requestedResources.all { it == audioCaptureResource }
    }
}

class MainActivity : ComponentActivity() {
    private var activeJarvisWebView: WebView? = null
    private var actionBridge: JarvisAndroidActionBridge? = null
    private lateinit var deviceAgent: JarvisAndroidDeviceAgent
    private val agentStatus = mutableStateOf("Android device not paired")
    private val permissionSummary = mutableStateOf("No device permissions synced")
    private val isOwnerMobile = mutableStateOf(false)
    private var agentLoop: Job? = null
    private var adminApiBridgeSessionId: Long = 0L

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        adminApiBridgeSessionId = JarvisAdminApiBridge.beginSession()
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
                    var activeWebView by remember { mutableStateOf<WebView?>(null) }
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
                                        activeWebView = this
                                        activeJarvisWebView = this
                                        setBackgroundColor(AndroidColor.rgb(7, 17, 31))
                                        settings.javaScriptEnabled = true
                                        settings.domStorageEnabled = true
                                        settings.databaseEnabled = true
                                        settings.mediaPlaybackRequiresUserGesture = false
                                        settings.javaScriptCanOpenWindowsAutomatically = false
                                        settings.allowFileAccess = false
                                        settings.allowContentAccess = false
                                        settings.loadsImagesAutomatically = true
                                        settings.mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW
                                        CookieManager.getInstance().setAcceptCookie(true)
                                        val bridge = JarvisAndroidActionBridge(this@MainActivity)
                                        actionBridge = bridge
                                        val trustedOriginRule = JarvisOriginPolicy.originRule(JARVIS_BASE_URL)
                                        if (trustedOriginRule != null &&
                                            WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)
                                        ) {
                                            WebViewCompat.addWebMessageListener(
                                                this,
                                                "JarvisAndroid",
                                                setOf(trustedOriginRule)
                                            ) { _, message, sourceOrigin, isMainFrame, _ ->
                                                val command = message.data
                                                if (isMainFrame &&
                                                    command != null &&
                                                    JarvisOriginPolicy.isTrusted(
                                                        JARVIS_BASE_URL,
                                                        sourceOrigin.toString()
                                                    )
                                                ) {
                                                    if (!JarvisAdminApiBridge.complete(adminApiBridgeSessionId, command)) {
                                                        bridge.handleVoiceCommand(command)
                                                    }
                                                }
                                            }
                                        }

                                        webChromeClient = object : WebChromeClient() {
                                            override fun onPermissionRequest(request: PermissionRequest) {
                                                runOnUiThread {
                                                    val trustedAudioRequest = JarvisOriginPolicy.allowsWebPermission(
                                                        JARVIS_BASE_URL,
                                                        request.origin.toString(),
                                                        request.resources.toSet(),
                                                        PermissionRequest.RESOURCE_AUDIO_CAPTURE
                                                    )
                                                    val hasMicPermission =
                                                        ContextCompat.checkSelfPermission(
                                                            this@MainActivity,
                                                            Manifest.permission.RECORD_AUDIO
                                                        ) == PackageManager.PERMISSION_GRANTED

                                                    if (trustedAudioRequest && hasMicPermission) {
                                                        request.grant(
                                                            arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE)
                                                        )
                                                    } else {
                                                        request.deny()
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
                                update = { view ->
                                    activeWebView = view
                                    activeJarvisWebView = view
                                }
                            )

                            Column(
                                modifier = Modifier
                                    .align(Alignment.TopEnd)
                                    .padding(14.dp)
                                    .background(
                                        brush = androidx.compose.ui.graphics.Brush.verticalGradient(
                                            listOf(Color(0xF21A3550), Color(0xF20A192B))
                                        ),
                                        shape = RoundedCornerShape(22.dp)
                                    )
                                    .padding(horizontal = 18.dp, vertical = 16.dp)
                            ) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Box(
                                        modifier = Modifier
                                            .background(Color(0xFF35C8F4).copy(alpha = 0.16f), RoundedCornerShape(10.dp))
                                            .padding(horizontal = 10.dp, vertical = 7.dp)
                                    ) {
                                        Text("J", color = Color(0xFF35C8F4), fontSize = 18.sp, fontWeight = androidx.compose.ui.text.font.FontWeight.Black)
                                    }
                                    Column(modifier = Modifier.padding(start = 10.dp)) {
                                        Text("J.A.R.V.I.S", color = Color.White, fontSize = 15.sp, fontWeight = androidx.compose.ui.text.font.FontWeight.Bold, letterSpacing = 2.sp)
                                        Text("PERSONAL AI SYSTEM", color = Color(0xFF35C8F4), fontSize = 8.sp, letterSpacing = 1.4.sp)
                                    }
                                }
                                Text("ANDROID DEVICE", color = Color(0xFF35C8F4), fontSize = 10.sp, letterSpacing = 1.5.sp, modifier = Modifier.padding(top = 16.dp))
                                Text(currentAgentStatus, color = Color.White, fontSize = 12.sp, fontWeight = androidx.compose.ui.text.font.FontWeight.SemiBold, modifier = Modifier.padding(top = 5.dp))
                                Text(currentPermissionSummary, color = Color(0xFFB8C9D9), fontSize = 10.sp, lineHeight = 15.sp, modifier = Modifier.padding(top = 4.dp))
                                if (currentIsOwnerMobile) {
                                    Button(onClick = {
                                        generatedPairingCode = ""
                                        approvalPlatform = "windows"
                                        approvalSession = "temporary"
                                        approvalDurationHours = "2"
                                        showApprovalDialog = true
                                    }, modifier = Modifier.padding(top = 10.dp)) { Text("AUTHORIZE DEVICE") }
                                }
                                if (!currentIsOwnerMobile) {
                                    Button(onClick = { showPairDialog = true }, modifier = Modifier.padding(top = 10.dp)) {
                                        Text(if (deviceAgent.isPaired()) "OWNER MOBILE SETUP" else "PAIR OWNER MOBILE")
                                    }
                                }
                            }
                            AdminDevicePanel(
                                webView = activeWebView,
                                bridgeSessionId = adminApiBridgeSessionId,
                                modifier = Modifier.align(Alignment.BottomEnd).padding(14.dp)
                            )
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

                    BackHandler(enabled = activeWebView?.canGoBack() == true) {
                        activeWebView?.goBack()
                    }
                }
            }
        }
    }

    override fun onResume() {
        super.onResume()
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
        agentLoop?.cancel()
        agentLoop = null
        super.onPause()
    }

    @Deprecated("Retained for the Android contact picker result callback")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: android.content.Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        actionBridge?.onActivityResult(requestCode, resultCode, data)
    }

    override fun onDestroy() {
        agentLoop?.cancel()
        JarvisAdminApiBridge.failAll(adminApiBridgeSessionId)
        actionBridge = null
        activeJarvisWebView?.let { webView ->
            webView.stopLoading()
            (webView.parent as? android.view.ViewGroup)?.removeView(webView)
            webView.removeAllViews()
            webView.destroy()
        }
        activeJarvisWebView = null
        super.onDestroy()
    }
}

private val VOICE_ACCESS_PAGE_SCRIPT = """
(function () {
  function showVoiceAccessOnly() {
    try {
      if (typeof window.jarvisShowView === 'function') {
        window.jarvisShowView('assistant');
      } else {
        document.querySelectorAll('.view-panel').forEach(function (panel) {
          panel.classList.toggle('active', panel.id === 'view-assistant');
        });
      }

      var style = document.getElementById('jarvis-android-voice-only');
      if (!style) {
        style = document.createElement('style');
        style.id = 'jarvis-android-voice-only';
        style.textContent = [
          '.sidebar, .mobile-topbar, .topbar, .main-footer, .voice-mode-switch, .mobile-scrim { display:none !important; }',
          '.app-shell { display:block !important; min-height:100vh !important; }',
          '.main-content { width:100% !important; max-width:none !important; margin:0 !important; padding:0 !important; }',
          '.view-panel:not(#view-assistant) { display:none !important; }',
          '#view-assistant { display:block !important; min-height:100vh !important; }',
          'body { margin:0 !important; overflow-x:hidden !important; }'
        ].join('');
        document.head.appendChild(style);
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
  if (!window.__jarvisAndroidFetchHook && window.JarvisAndroid) {
    window.__jarvisAndroidFetchHook = true;
    var originalFetch = window.fetch.bind(window);
    window.fetch = function(input, init) {
      try {
        var url = typeof input === 'string' ? input : (input && input.url) || '';
        if (url.indexOf('/chat') !== -1 && init && typeof init.body === 'string') {
          var payload = JSON.parse(init.body);
          if (payload && typeof payload.message === 'string') {
            window.JarvisAndroid.postMessage(payload.message);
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
