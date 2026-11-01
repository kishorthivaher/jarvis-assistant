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

private const val JARVIS_BASE_URL = "https://jarvis-assistant-f5tw.onrender.com"
private const val VOICE_ACCESS_URL = "$JARVIS_BASE_URL/"

class MainActivity : ComponentActivity() {
    private var actionBridge: JarvisAndroidActionBridge? = null
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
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
                                            return host != "jarvis-assistant-f5tw.onrender.com"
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
                    } else {
                        Box(
                            modifier = Modifier
                                .fillMaxSize()
                                .background(Color(0xFF07111F)),
                            contentAlignment = Alignment.Center
                        ) {
                            androidx.compose.foundation.layout.Column(
                                horizontalAlignment = Alignment.CenterHorizontally
                            ) {
                                CircularProgressIndicator(color = Color(0xFF35C8F4))
                                Text(
                                    text = "Starting JARVIS Voice Assistant…",
                                    color = Color(0xFFB8C9D9),
                                    fontSize = 14.sp
                                )
                            }
                        }
                    }

                    BackHandler(enabled = activeWebView?.canGoBack() == true) {
                        activeWebView?.goBack()
                    }
                }
            }
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        actionBridge?.onRequestPermissionsResult(requestCode, grantResults)
    }

    @Deprecated("Retained for the Android contact picker result callback")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: android.content.Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        actionBridge?.onActivityResult(requestCode, resultCode, data)
    }

    override fun onDestroy() {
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
        window.jarvisShowView('voice-mode');
      } else {
        document.querySelectorAll('.view-panel').forEach(function (panel) {
          panel.classList.toggle('active', panel.id === 'view-voice-mode');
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
          '.view-panel:not(#view-voice-mode) { display:none !important; }',
          '#view-voice-mode { display:block !important; min-height:100vh !important; }',
          'body { margin:0 !important; overflow-x:hidden !important; }'
        ].join('');
        document.head.appendChild(style);
      }

      document.querySelectorAll('.view-panel').forEach(function (panel) {
        panel.classList.toggle('active', panel.id === 'view-voice-mode');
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
