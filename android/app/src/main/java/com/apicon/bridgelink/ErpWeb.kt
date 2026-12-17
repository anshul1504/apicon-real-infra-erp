package com.apicon.bridgelink

import android.annotation.SuppressLint
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import org.json.JSONObject
import java.net.URI

/** Bridge for <input type=file> inside the in-app ERP viewer (set by MainActivity). */
object FilePick { var launch: ((ValueCallback<Array<Uri>>) -> Unit)? = null }

/**
 * In-app ERP viewer: every ERP form / record opens here, signed in with the app's session, instead of an external
 * browser. Only this server's origin loads inside; any other link goes to the system browser. The access token is
 * written to the page's own storage (same as a web sign-in); the refresh token never leaves the encrypted vault.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable fun ErpWebScreen(vm: BridgeViewModel) {
    val path = vm.webPath ?: return
    val base = remember { URI(BuildConfig.WEB_BASE) }
    var title by remember { mutableStateOf("BridgeLink") }
    var progress by remember { mutableIntStateOf(0) }
    var web by remember { mutableStateOf<WebView?>(null) }
    var canBack by remember { mutableStateOf(false) }
    fun sameOrigin(u: Uri) = u.scheme == base.scheme && u.host == base.host && (if (u.port == -1) base.port == -1 else u.port == base.port)
    fun boot(w: WebView, target: String, s: JSONObject) {
        val ctx = JSONObject().put("e", s.optString("entity")).put("p", s.optString("project")).put("s", s.optString("site")).toString()
        val html = "<!doctype html><script>localStorage.setItem('bs.access',${JSONObject.quote(s.optString("access"))});" +
            "localStorage.setItem('bs.context',${JSONObject.quote(ctx)});location.replace(${JSONObject.quote(target)});</script>"
        w.loadDataWithBaseURL(BuildConfig.WEB_BASE, html, "text/html", "UTF-8", null)
    }
    BackHandler { val w = web; if (w != null && w.canGoBack()) w.goBack() else vm.closeWeb() }

    Column(Modifier.fillMaxSize().background(Color.White)) {
        Row(Modifier.fillMaxWidth().background(Brand.HeaderGradient).statusBarsPadding().padding(start = 4.dp, end = 4.dp, top = 2.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            IconButton({ val w = web; if (w != null && w.canGoBack()) w.goBack() else vm.closeWeb() }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back", tint = Color.White) }
            Column(Modifier.weight(1f)) {
                Text(title.removeSuffix(" · BridgeLink").ifBlank { "BridgeLink" }, color = Color.White, style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text("BridgeLink ERP", color = Color.White.copy(alpha = .65f), style = MaterialTheme.typography.labelSmall)
            }
            IconButton({ web?.reload() }) { Icon(Icons.Default.Refresh, "Reload", tint = Color.White) }
            IconButton({ vm.closeWeb() }, Modifier.testTag("webClose")) { Icon(Icons.Default.Close, "Close", tint = Color.White) }
        }
        Box(Modifier.weight(1f).fillMaxWidth().navigationBarsPadding().imePadding()) {
            AndroidView(modifier = Modifier.fillMaxSize(), factory = { ctx ->
                WebView(ctx).apply {
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.allowFileAccess = false
                    settings.allowContentAccess = true
                    settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                    settings.userAgentString = settings.userAgentString + " BridgeLinkApp/${BuildConfig.VERSION_NAME}"
                    webViewClient = object : WebViewClient() {
                        override fun shouldOverrideUrlLoading(view: WebView, req: WebResourceRequest): Boolean {
                            val u = req.url
                            if (sameOrigin(u)) return false
                            runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, u)) }  // other sites: system browser
                            return true
                        }
                        override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) {
                            val u = Uri.parse(url)
                            // session ended inside the viewer → refresh natively and reopen the page the user wanted
                            if (sameOrigin(u) && u.path == "/login" && u.getQueryParameter("expired") != null) {
                                view.stopLoading(); vm.openInApp(u.getQueryParameter("next")?.takeIf { it.startsWith("/") } ?: path)
                            }
                        }
                        override fun doUpdateVisitedHistory(view: WebView, url: String?, isReload: Boolean) { canBack = view.canGoBack() }
                    }
                    webChromeClient = object : WebChromeClient() {
                        override fun onProgressChanged(view: WebView, p: Int) { progress = p }
                        override fun onReceivedTitle(view: WebView, t: String?) { if (!t.isNullOrBlank() && !t.startsWith("http")) title = t }
                        override fun onShowFileChooser(view: WebView, cb: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                            val l = FilePick.launch ?: return false
                            l(cb); return true
                        }
                    }
                    web = this
                    tag = "${vm.webSession.optString("access")}|$path"
                    boot(this, path, vm.webSession)
                }
            }, update = { w -> if (w.tag != "${vm.webSession.optString("access")}|$path") { w.tag = "${vm.webSession.optString("access")}|$path"; boot(w, path, vm.webSession) } })
            if (progress in 1..99) LinearProgressIndicator({ progress / 100f }, Modifier.fillMaxWidth().height(3.dp), color = Brand.Accent, trackColor = Color.Transparent)
        }
    }
    DisposableEffect(Unit) { onDispose { web?.destroy(); web = null } }
}
