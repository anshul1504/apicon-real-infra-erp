package com.apicon.bridgelink

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.toArgb
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning

class MainActivity : ComponentActivity() {
    private val vm: BridgeViewModel by viewModels()
    private var scanError by mutableStateOf("")
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(statusBarStyle = SystemBarStyle.dark(Brand.Dark.toArgb()))
        super.onCreate(savedInstanceState)
        setContent {
            BridgeTheme {
                when {
                    !vm.signedIn -> AuthScreen(vm, scanError, ::scan)
                    vm.page == "actions" -> { BackHandler { vm.navigate("home") }; QrActionsScreen(vm, ::openWeb) }
                    else -> { BackHandler(enabled = vm.tab != "home") { vm.open("home") }; AppShell(vm, ::scan, ::openWeb) }
                }
            }
        }
        intent?.data?.let { acceptLink(it) }
    }
    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); intent.data?.let { acceptLink(it) } }
    private fun acceptLink(uri: Uri) {
        // Links are validated before any network call; debug HTTP URLs are never production links.
        val expected = Uri.parse(BuildConfig.WEB_BASE)
        if (uri.scheme == expected.scheme && uri.host == expected.host && uri.port == expected.port) vm.openQr(uri.toString())
        else scanError = "This link belongs to a different BridgeLink server."
    }
    private fun scan() {
        scanError = ""
        GmsBarcodeScanning.getClient(this, GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).enableAutoZoom().build())
            .startScan().addOnSuccessListener { barcode -> barcode.rawValue?.let { vm.openQr(it) } }
            .addOnFailureListener { scanError = "Scanner unavailable on this device. Try again when connected." }
    }
    private fun openWeb(path: String) {
        val url = LinkPolicy.webRoute(path, BuildConfig.WEB_BASE) ?: return
        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    }
}
