package com.jarvis.assistant

import android.graphics.Color as AndroidColor
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.viewinterop.AndroidView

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
                    var activeWebView by remember { mutableStateOf<WebView?>(null) }

                    AndroidView(
                        modifier = Modifier.fillMaxSize(),
                        factory = { context ->
                            WebView(context).apply {
                                activeWebView = this
                                setBackgroundColor(AndroidColor.rgb(7, 17, 31))
                                settings.javaScriptEnabled = true
                                settings.domStorageEnabled = true
                                settings.databaseEnabled = true
                                settings.mediaPlaybackRequiresUserGesture = true
                                settings.javaScriptCanOpenWindowsAutomatically = false
                                settings.allowFileAccess = false
                                settings.allowContentAccess = false
                                settings.loadsImagesAutomatically = true
                                settings.mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW
                                CookieManager.getInstance().setAcceptCookie(true)

                                val bridge = JarvisAndroidActionBridge(this@MainActivity)
                                actionBridge = bridge
                                addJavascriptInterface(bridge, "JarvisAndroid")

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
                                            view?.evaluateJavascript(CHAT_ONLY_PAGE_SCRIPT, null)
                                        }
                                    }
                                }

                                loadUrl(CHAT_PAGE_URL)
                            }
                        },
                        update = { view -> activeWebView = view }
                    )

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
        super.onDestroy()
    }
}

private val CHAT_ONLY_PAGE_SCRIPT = """
(function () {
  // Android is Chat-only. Remove voice controls and any legacy voice panel.
  ['voice', 'stopVoice'].forEach(function (id) {
    var element = document.getElementById(id);
    if (element) element.remove();
  });

  document.querySelectorAll(
    '[data-view="voice"], #view-voice, #voice-mode, .voice-page, .voice-mode'
  ).forEach(function (element) {
    element.remove();
  });

  // Keep the actual chat, input and send button visible and usable.
  ['chat', 'form', 'message', 'send'].forEach(function (id) {
    var element = document.getElementById(id);
    if (element) {
      element.style.display = '';
      element.removeAttribute('hidden');
    }
  });

  document.querySelectorAll('.note').forEach(function (element) {
    if (/voice|microphone/i.test(element.textContent || '')) {
      element.style.display = 'none';
    }
  });

  // Forward supported Android actions without replacing or consuming the
  // website's original fetch promise or its /chat response.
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
      } catch (error) {
        console.debug('JARVIS native action bridge skipped', error);
      }
      return originalFetch(input, init);
    };
  }
})();
""".trimIndent()
