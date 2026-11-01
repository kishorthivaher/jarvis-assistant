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
private const val CHAT_PAGE_URL = "$JARVIS_BASE_URL/"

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
                                                view?.evaluateJavascript(CHAT_PAGE_SCRIPT, null)
                                            }
                                        }
                                    }

                                    loadUrl(CHAT_PAGE_URL)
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
                                    text = "Starting JARVIS Chat…",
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

private val CHAT_PAGE_SCRIPT = """
(function () {
  // Keep the normal JARVIS Chat page visible. Do not force the Voice page
  // or hide the website navigation and chat interface.

  // Forward chat messages to the Android action bridge. The original fetch
  // still runs normally so the website receives and displays the AI reply.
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
})();
""".trimIndent()
