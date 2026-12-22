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

/** Microphone for voice messages in Team Chat: asks Android for RECORD_AUDIO, then answers the page (set by MainActivity). */
object MicPermission { var ask: (((Boolean) -> Unit) -> Unit)? = null }

/** Pages save files with <a download href="blob:…">, which a WebView ignores. This shim hands the bytes to the app instead. */
private const val DOWNLOAD_SHIM = """(function(){if(window.__blDl)return;window.__blDl=1;var c=HTMLAnchorElement.prototype.click;
HTMLAnchorElement.prototype.click=function(){var h=this.href||'';if(this.hasAttribute('download')&&h.indexOf('blob:')===0&&window.BridgeLinkApp){var n=this.getAttribute('download')||'file';
fetch(h).then(function(r){return r.blob()}).then(function(b){var f=new FileReader();f.onload=function(){var s=String(f.result);BridgeLinkApp.save(s.substring(s.indexOf(',')+1),n,b.type||'application/octet-stream')};f.readAsDataURL(b)});return}return c.call(this)}})();"""

/** Receives files from the page and puts them in the phone's Downloads, then opens them. */
class DownloadBridge(private val ctx: android.content.Context) {
    @android.webkit.JavascriptInterface fun save(base64: String, name: String, mime: String) {
        val clean = name.replace(Regex("[\\\\/:*?\"<>|]"), "_").take(120).ifBlank { "file" }
        val main = android.os.Handler(android.os.Looper.getMainLooper())
        runCatching {
            val bytes = android.util.Base64.decode(base64, android.util.Base64.DEFAULT)
            if (android.os.Build.VERSION.SDK_INT >= 29) {
                val values = android.content.ContentValues().apply {
                    put(android.provider.MediaStore.Downloads.DISPLAY_NAME, clean); put(android.provider.MediaStore.Downloads.MIME_TYPE, mime)
                }
                val uri = ctx.contentResolver.insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: error("no uri")
                ctx.contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
                main.post {
                    android.widget.Toast.makeText(ctx, "Saved to Downloads: $clean", android.widget.Toast.LENGTH_SHORT).show()
                    runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)) }
                }
            } else {
                val dir = ctx.getExternalFilesDir(android.os.Environment.DIRECTORY_DOWNLOADS) ?: ctx.filesDir
                java.io.File(dir, clean).writeBytes(bytes)
                main.post { android.widget.Toast.makeText(ctx, "Saved in BridgeLink downloads: $clean", android.widget.Toast.LENGTH_LONG).show() }
            }
        }.onFailure { main.post { android.widget.Toast.makeText(ctx, "Could not save the file", android.widget.Toast.LENGTH_SHORT).show() } }
    }
}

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
                    settings.mediaPlaybackRequiresUserGesture = true
                    addJavascriptInterface(DownloadBridge(ctx.applicationContext), "BridgeLinkApp")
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
                        override fun onPageFinished(view: WebView, url: String?) {
                            if (url != null && sameOrigin(Uri.parse(url))) view.evaluateJavascript(DOWNLOAD_SHIM, null)
                        }
                    }
                    webChromeClient = object : WebChromeClient() {
                        override fun onProgressChanged(view: WebView, p: Int) { progress = p }
                        override fun onReceivedTitle(view: WebView, t: String?) { if (!t.isNullOrBlank() && !t.startsWith("http")) title = t }
                        override fun onPermissionRequest(request: android.webkit.PermissionRequest) {
                            // only our own ERP pages, and only the microphone (voice messages)
                            val mic = android.webkit.PermissionRequest.RESOURCE_AUDIO_CAPTURE
                            if (!sameOrigin(request.origin) || request.resources.any { it != mic }) { request.deny(); return }
                            val ask = MicPermission.ask ?: run { request.deny(); return }
                            ask { ok -> if (ok) request.grant(arrayOf(mic)) else request.deny() }
                        }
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
