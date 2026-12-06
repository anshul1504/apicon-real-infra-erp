package com.apicon.bridgelink

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.unit.dp
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import kotlinx.coroutines.delay

private val Poppins = FontFamily(Font(R.font.poppins_regular), Font(R.font.poppins_semibold, FontWeight.SemiBold))
private val palette = lightColorScheme(primary = Color(0xFF465AA3), secondary = Color(0xFF367A3F), background = Color(0xFFF3F4F6), surface = Color.White, error = Color(0xFFDC3545))

class MainActivity : ComponentActivity() {
    private val vm: BridgeViewModel by viewModels()
    private var scanError by mutableStateOf("")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            val defaults = Typography()
            MaterialTheme(colorScheme = palette, typography = Typography(
                headlineMedium = defaults.headlineMedium.copy(fontFamily = Poppins, fontWeight = FontWeight.SemiBold),
                titleLarge = defaults.titleLarge.copy(fontFamily = Poppins, fontWeight = FontWeight.SemiBold),
                titleMedium = defaults.titleMedium.copy(fontFamily = Poppins, fontWeight = FontWeight.SemiBold),
                bodyLarge = defaults.bodyLarge.copy(fontFamily = Poppins), bodyMedium = defaults.bodyMedium.copy(fontFamily = Poppins),
                bodySmall = defaults.bodySmall.copy(fontFamily = Poppins), labelLarge = defaults.labelLarge.copy(fontFamily = Poppins),
                labelMedium = defaults.labelMedium.copy(fontFamily = Poppins), labelSmall = defaults.labelSmall.copy(fontFamily = Poppins)
            )) { BridgeApp(vm, scanError, ::scan, ::openWeb) }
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
            .addOnFailureListener { scanError = "Scanner unavailable. Enter the printed QR code below, or try again when connected." }
    }
    private fun openWeb(path: String) {
        val url = LinkPolicy.webRoute(path, BuildConfig.WEB_BASE) ?: return
        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    }
}

@Composable
private fun BridgeApp(vm: BridgeViewModel, scanError: String, scan: () -> Unit, web: (String) -> Unit) {
    Surface(color = MaterialTheme.colorScheme.background, modifier = Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding()) {
            Row(Modifier.fillMaxWidth().padding(20.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Image(painterResource(R.drawable.logo), contentDescription = "Apicon", Modifier.size(54.dp))
                Column(Modifier.weight(1f)) { Text("BridgeLink", style = MaterialTheme.typography.titleLarge); Text("Apicon Real Infra", style = MaterialTheme.typography.bodySmall) }
                if (vm.signedIn) TextButton(onClick = vm::logout, enabled = !vm.busy) { Text("Sign out") }
            }
            if (vm.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                if (vm.error.isNotEmpty()) Message(vm.error, true)
                if (scanError.isNotEmpty()) Message(scanError, true)
                if (vm.notice.isNotEmpty()) Message(vm.notice)
                if (!vm.signedIn) AuthCard(vm)
                else {
                    Text("Hello, ${vm.me.optString("name").substringBefore(' ')}", style = MaterialTheme.typography.headlineMedium)
                    Text("Your site workspace", style = MaterialTheme.typography.bodyLarge)
                    if (vm.selected != null) SitePicker(vm) else Message("No authorised site is assigned. Contact your administrator.")
                    when (vm.page) {
                        "actions" -> {
                            Text("Site actions", style = MaterialTheme.typography.titleLarge)
                            Text("QR: ${vm.qr}", style = MaterialTheme.typography.bodySmall)
                            if (vm.actions.isEmpty()) Message("No actions are available for your current role.")
                            vm.actions.forEach { action ->
                                OutlinedButton(modifier = Modifier.fillMaxWidth(), enabled = !vm.busy && vm.selected != null,
                                    onClick = { web(action.optString("webRoute")) }) { Text(action.optString("label")) }
                            }
                            Text("Additional workflows open in the web ERP. Your browser requires its own sign-in. Confirm your site again there.", style = MaterialTheme.typography.bodySmall)
                        }
                        "inbox" -> {
                            Text("Approvals inbox", style = MaterialTheme.typography.titleLarge)
                            if (vm.approvals.isEmpty()) Message("Nothing is waiting for your approval.")
                            vm.approvals.forEach { task ->
                                Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Text(task.optString("documentNo"), style = MaterialTheme.typography.titleMedium)
                                    Text("${task.optString("stage")} · ${task.optString("submittedBy")}")
                                    TextButton(onClick = { web("/inbox") }) { Text("Review in ERP") }
                                } }
                            }
                        }
                        else -> {
                            Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer)) {
                                Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                    Text("One QR. Your site actions.", style = MaterialTheme.typography.titleMedium)
                                    Text("Scan the company QR, confirm your site and open an action allowed for your role.")
                                    Button(onClick = scan, enabled = !vm.busy) { Text("Scan QR") }
                                }
                            }
                            OutlinedButton(onClick = vm::inbox, enabled = !vm.busy, modifier = Modifier.fillMaxWidth()) { Text("My approvals") }
                            OutlinedButton(onClick = { web("/") }, modifier = Modifier.fillMaxWidth()) { Text("Open web ERP") }
                        }
                    }
                    QrInput(vm, scan)
                    if (vm.page != "home") TextButton(onClick = vm::refreshHome, enabled = !vm.busy) { Text("Back to workspace") }
                }
                Spacer(Modifier.height(8.dp))
            }
            Text("Apicon Real Infra · BridgeLink", Modifier.align(Alignment.CenterHorizontally).padding(16.dp), style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable private fun Message(text: String, error: Boolean = false) {
    Surface(color = if (error) MaterialTheme.colorScheme.errorContainer else MaterialTheme.colorScheme.secondaryContainer,
        shape = MaterialTheme.shapes.medium, modifier = Modifier.fillMaxWidth()) {
        Text(text, Modifier.padding(14.dp), style = MaterialTheme.typography.bodyMedium)
    }
}

@Composable private fun AuthCard(vm: BridgeViewModel) {
    var email by remember { mutableStateOf("") }
    var password by remember(vm.page) { mutableStateOf("") }
    var code by remember(vm.challenge) { mutableStateOf("") }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(vm.page) { while (true) { now = System.currentTimeMillis(); delay(1000) } }
    Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = Color.White)) {
        Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Text(when(vm.page) { "verify" -> "Check your email"; "forgot" -> "Forgot password?"; "reset" -> "Reset password"; else -> "Welcome back" }, style = MaterialTheme.typography.titleLarge)
            Text(if (vm.page in listOf("verify", "reset")) "Enter the 6-digit code sent to ${vm.challenge.optString("maskedEmail")}." else "Use your registered work email to access your workspace.")
            if (vm.page in listOf("login", "forgot")) OutlinedTextField(email, { email = it }, label = { Text("Work email") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email), modifier = Modifier.fillMaxWidth())
            if (vm.page in listOf("login", "reset")) OutlinedTextField(password, { password = it }, label = { Text(if (vm.page == "reset") "New password" else "Password") }, visualTransformation = PasswordVisualTransformation(), singleLine = true, modifier = Modifier.fillMaxWidth())
            if (vm.page in listOf("verify", "reset")) OutlinedTextField(code, { code = it.filter(Char::isDigit).take(6) }, label = { Text("Verification code") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword), modifier = Modifier.fillMaxWidth())
            when (vm.page) {
                "verify", "reset" -> {
                    Button(onClick = { if (vm.page == "reset") vm.reset(code, password) else vm.verify(code) }, enabled = !vm.busy && code.length == 6 && (vm.page != "reset" || password.length >= 8), modifier = Modifier.fillMaxWidth()) { Text(if (vm.page == "reset") "Update password" else "Verify & sign in") }
                    val remaining = ((vm.resendAt - now + 999) / 1000).coerceAtLeast(0)
                    TextButton(onClick = vm::resend, enabled = !vm.busy && remaining == 0L) { Text(if (remaining > 0) "Resend in ${remaining}s" else "Resend code") }
                }
                "forgot" -> Button(onClick = { vm.forgot(email) }, enabled = !vm.busy && email.contains('@'), modifier = Modifier.fillMaxWidth()) { Text("Send reset code") }
                else -> {
                    Button(onClick = { vm.login(email, password, false) }, enabled = !vm.busy && email.contains('@') && password.isNotEmpty(), modifier = Modifier.fillMaxWidth()) { Text("Sign in") }
                    OutlinedButton(onClick = { vm.login(email, "", true) }, enabled = !vm.busy && email.contains('@'), modifier = Modifier.fillMaxWidth()) { Text("Sign in with email code") }
                    TextButton(onClick = { vm.navigate("forgot") }) { Text("Forgot password?") }
                }
            }
            if (vm.page != "login") TextButton(onClick = { vm.navigate("login") }, enabled = !vm.busy) { Text("Back to sign in") }
        }
    }
    if (vm.page == "login") QrInput(vm, null)
}

@Composable private fun SitePicker(vm: BridgeViewModel) {
    var expanded by remember { mutableStateOf(false) }
    Column {
        Text("Legal entity / Project / Site", style = MaterialTheme.typography.bodySmall)
        OutlinedButton(onClick = { expanded = true }, modifier = Modifier.fillMaxWidth()) { Text(vm.selected?.label ?: "Choose authorised site") }
        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
            vm.contexts.forEach { site -> DropdownMenuItem(text = { Text(site.label) }, onClick = { vm.select(site); expanded = false }) }
        }
    }
}

@Composable private fun QrInput(vm: BridgeViewModel, scan: (() -> Unit)?) {
    var code by remember { mutableStateOf("") }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedTextField(code, { code = it }, singleLine = true, label = { Text("Printed QR code or URL") }, placeholder = { Text("APICON-MAIN") }, modifier = Modifier.fillMaxWidth())
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { vm.openQr(code) }, enabled = !vm.busy && code.isNotBlank()) { Text("Open QR") }
            if (scan != null) TextButton(onClick = scan, enabled = !vm.busy) { Text("Scan instead") }
        }
    }
}
