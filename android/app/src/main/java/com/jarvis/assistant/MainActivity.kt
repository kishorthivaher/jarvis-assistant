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
private val JARVIS_HOST = android.net.Uri.parse(JARVIS_BASE_URL).host.orEmpty()
private val VOICE_ACCESS_URL = "$JARVIS_BASE_URL/"

class MainActivity : ComponentActivity() {
    private var actionBridge: JarvisAndroidActionBridge? = null
    private lateinit var deviceAgent: JarvisAndroidDeviceAgent
    private val agentStatus = mutableStateOf("Android device not paired")
    private val permissionSummary = mutableStateOf("No device permissions synced")
    private var agentLoop: Job? = null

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
                    var activeWebView by remember { mutableStateOf<WebView?>(null) }
                    var showPairDialog by remember { mutableStateOf(false) }
                    var pairingCode by remember { mutableStateOf("") }
                    val currentAgentStatus by agentStatus
                    val currentPermissionSummary by permissionSummary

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
                                        addJavascriptInterface(bridge, "JarvisAndroid")

                                        webChromeClient = object : WebChromeClient() {
                                            override fun onPermissionRequest(request: PermissionRequest) {
                                                runOnUiThread {
                                                    val wantsAudio = request.resources.contains(
                                                        PermissionRequest.RESOURCE_AUDIO_CAPTURE
                                                    )
                                                    val hasMicPermission =
                                                        ContextCompat.checkSelfPermission(
                                                            this@MainActivity,
                                                            Manifest.permission.RECORD_AUDIO
                                                        ) == PackageManager.PERMISSION_GRANTED

                                                    if (wantsAudio && hasMicPermission) {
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
                                                val host = request?.url?.host ?: return true
                                                return host != JARVIS_HOST
                                            }

                                            override fun onPageFinished(view: WebView?, url: String?) {
                                                super.onPageFinished(view, url)
                                                if (url?.startsWith(JARVIS_BASE_URL) == true &&
                                                    url.contains("/login").not()
                                                ) {
                                                    view?.evaluateJavascript(VOICE_ACCESS_PAGE_SCRIPT, null)
                                                }
                                            }
                                        }

                                        loadUrl(VOICE_ACCESS_URL)
                                    }
                                },
                                update = { view -> activeWebView = view }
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
                                Button(onClick = { showPairDialog = true }) {
                                    Text(if (deviceAgent.isPaired()) "Re-pair device" else "Pair Android device")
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
                                    Text("Create a one-time code in the JARVIS website Devices page, then enter it here.")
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
                    permissionSummary.value = "Pair from the JARVIS website Devices page"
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
        actionBridge = null
        // WebView is released by Compose when the activity is destroyed.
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
            window.JarvisAndroid.handleVoiceCommand(payload.message);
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
