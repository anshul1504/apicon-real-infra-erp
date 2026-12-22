@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
package com.apicon.bridgelink

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.tween
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.rememberVectorPainter
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val IST = ZoneId.of("Asia/Kolkata")
fun shortDate(iso: String?): String = runCatching { OffsetDateTime.parse(iso).atZoneSameInstant(IST).format(DateTimeFormatter.ofPattern("dd MMM, HH:mm")) }.getOrDefault("")
fun isPast(iso: String?): Boolean = runCatching { OffsetDateTime.parse(iso).toInstant().isBefore(java.time.Instant.now()) }.getOrDefault(false)

// =========================================== SIGNED-OUT ===========================================
@Composable fun AuthScreen(vm: BridgeViewModel, scanError: String, scan: () -> Unit) {
    var email by remember { mutableStateOf("") }
    var password by remember(vm.page) { mutableStateOf("") }
    var code by remember(vm.challenge) { mutableStateOf("") }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(vm.page) { while (true) { now = System.currentTimeMillis(); delay(1000) } }
    Column(Modifier.fillMaxSize().background(Brand.Surface).verticalScroll(rememberScrollState()).imePadding()) {
        Box(Modifier.fillMaxWidth().clip(RoundedCornerShape(bottomStart = 40.dp, bottomEnd = 40.dp)).background(Brand.HeaderGradient).statusBarsPadding().padding(24.dp, 28.dp, 24.dp, 70.dp)) {
            Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
                Box(Modifier.size(64.dp).clip(RoundedCornerShape(20.dp)).background(Color.White).padding(8.dp)) { Image(painterResource(R.drawable.logo), "Apicon", Modifier.fillMaxSize()) }
                Text("BridgeLink", color = Color.White, style = MaterialTheme.typography.headlineMedium)
                Text("Apicon Real Infra · site, store & approvals on the go", color = Color.White.copy(alpha = .75f), style = MaterialTheme.typography.bodyMedium)
            }
        }
        Column(Modifier.padding(horizontal = 18.dp).offset(y = (-44).dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            SectionCard {
                Text(when (vm.page) { "verify" -> "Check your email"; "forgot" -> "Forgot password"; "reset" -> "Set a new password"; else -> "Welcome back" }, style = MaterialTheme.typography.titleLarge)
                Text(if (vm.page in listOf("verify", "reset")) "Enter the 6-digit code sent to ${vm.challenge.optString("maskedEmail")}." else "Sign in with your work email.", style = MaterialTheme.typography.bodyMedium, color = Brand.Body)
                if (vm.cfg.optBoolean("maintenance")) Banner(vm.cfg.optString("maintenanceMessage").ifBlank { "The app is under maintenance. Only administrators can sign in right now." }, true)
                if (vm.error.isNotEmpty()) Banner(vm.error, true)
                if (scanError.isNotEmpty()) Banner(scanError, true)
                if (vm.notice.isNotEmpty()) Banner(vm.notice, false)
                val field = OutlinedTextFieldDefaults.colors(unfocusedBorderColor = Brand.Border, focusedBorderColor = Brand.Primary)
                if (vm.page in listOf("login", "forgot")) OutlinedTextField(email, { email = it }, label = { Text("Work email") }, singleLine = true, shape = RoundedCornerShape(16.dp), colors = field,
                    leadingIcon = { Icon(Icons.Default.Email, null) }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email), modifier = Modifier.fillMaxWidth().testTag("email"))
                if (vm.page in listOf("login", "reset")) OutlinedTextField(password, { password = it }, label = { Text(if (vm.page == "reset") "New password" else "Password") }, singleLine = true, shape = RoundedCornerShape(16.dp), colors = field,
                    leadingIcon = { Icon(Icons.Default.Lock, null) }, visualTransformation = PasswordVisualTransformation(), modifier = Modifier.fillMaxWidth().testTag("password"))
                if (vm.page in listOf("verify", "reset")) OutlinedTextField(code, { code = it.filter(Char::isDigit).take(6) }, label = { Text("6-digit code") }, singleLine = true, shape = RoundedCornerShape(16.dp), colors = field,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword), modifier = Modifier.fillMaxWidth())
                val big = Modifier.fillMaxWidth().height(52.dp)
                when (vm.page) {
                    "verify", "reset" -> {
                        Button({ if (vm.page == "reset") vm.reset(code, password) else vm.verify(code) }, big, enabled = !vm.busy && code.length == 6 && (vm.page != "reset" || password.length >= 8), shape = RoundedCornerShape(16.dp)) { Text(if (vm.page == "reset") "Update password" else "Verify & sign in") }
                        val remaining = ((vm.resendAt - now + 999) / 1000).coerceAtLeast(0)
                        TextButton(vm::resend, enabled = !vm.busy && remaining == 0L) { Text(if (remaining > 0) "Resend in ${remaining}s" else "Resend code") }
                    }
                    "forgot" -> Button({ vm.forgot(email) }, big, enabled = !vm.busy && email.contains('@'), shape = RoundedCornerShape(16.dp)) { Text("Send reset code") }
                    else -> {
                        Button({ vm.login(email, password, false) }, big.testTag("signin"), enabled = !vm.busy && email.contains('@') && password.isNotEmpty(), shape = RoundedCornerShape(16.dp)) {
                            if (vm.busy) CircularProgressIndicator(Modifier.size(20.dp), color = Color.White, strokeWidth = 2.dp) else Text("Sign in") }
                        OutlinedButton({ vm.login(email, "", true) }, big, enabled = !vm.busy && email.contains('@'), shape = RoundedCornerShape(16.dp)) { Text("Email me a sign-in code") }
                        TextButton({ vm.navigate("forgot") }) { Text("Forgot password?") }
                    }
                }
                if (vm.page != "login") TextButton({ vm.navigate("login") }, enabled = !vm.busy) { Text("Back to sign in") }
            }
            if (vm.feature("qrScan")) SectionCard("Site QR") {
                var qr by remember { mutableStateOf("") }
                Button(scan, Modifier.fillMaxWidth().height(50.dp), shape = RoundedCornerShape(16.dp), colors = ButtonDefaults.buttonColors(containerColor = Brand.PrimarySoft, contentColor = Brand.Primary)) {
                    Icon(Icons.Default.Search, null); Spacer(Modifier.width(8.dp)); Text("Scan a site QR") }
                // Fallback when the camera / scanner is unavailable: the printed code under the QR.
                OutlinedTextField(qr, { qr = it }, singleLine = true, label = { Text("Printed QR code or URL") }, placeholder = { Text("APICON-MAIN") }, shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth())
                OutlinedButton({ vm.openQr(qr) }, Modifier.fillMaxWidth(), enabled = !vm.busy && qr.isNotBlank(), shape = RoundedCornerShape(16.dp)) { Text("Open QR") }
            }
            Text("Apicon Real Infra · BridgeLink ERP", Modifier.align(Alignment.CenterHorizontally), style = MaterialTheme.typography.labelSmall, color = Brand.Muted)
        }
    }
}

// =========================================== SIGNED-IN SHELL ===========================================
data class TabDef(val key: String, val label: String, val icon: ImageVector)
val TABS = listOf(TabDef("home", "Home", Icons.Default.Home), TabDef("modules", "Modules", Icons.Default.Menu),
    TabDef("approvals", "Approvals", Icons.Default.CheckCircle), TabDef("alerts", "Alerts", Icons.Default.Notifications))

@Composable fun AppShell(vm: BridgeViewModel, scan: () -> Unit, web: (String) -> Unit) {
    val chatMode = vm.tab == "span" || (vm.tab == "modules" && vm.stack.isNotEmpty())
    Box(Modifier.fillMaxSize().background(Brand.Surface)) {
        Crossfade(vm.tab, animationSpec = tween(220), label = "tab") { t ->
            when (t) {
                "approvals" -> ApprovalsScreen(vm, web)
                "search" -> SearchScreen(vm, web)
                "alerts" -> AlertsScreen(vm, web)
                "profile" -> ProfileScreen(vm, web)
                "span" -> SpanScreen(vm, scan, web)
                "modules" -> ModulesScreen(vm, web)
                "tasks" -> TasksScreen(vm)
                else -> HomeScreen(vm, scan, web)
            }
        }
        if (vm.loadingTab || vm.busy) LinearProgressIndicator(Modifier.fillMaxWidth().statusBarsPadding(), color = Brand.Accent, trackColor = Color.Transparent)
        if (vm.tab == "home" && vm.feature("askSpan")) Column(Modifier.align(Alignment.BottomEnd).navigationBarsPadding().padding(end = 16.dp, bottom = 100.dp)
            .clickable(interactionSource = remember { androidx.compose.foundation.interaction.MutableInteractionSource() }, indication = null) { vm.open("span") }.testTag("spanFab"),
            horizontalAlignment = Alignment.CenterHorizontally) {
            SpanAvatar(58.dp)
            Text("Ask Span", style = MaterialTheme.typography.labelSmall, color = Brand.Primary, modifier = Modifier.padding(top = 4.dp).clip(CircleShape).background(Color.White).padding(horizontal = 8.dp, vertical = 2.dp))
        }
        if (!chatMode) Box(Modifier.align(Alignment.BottomCenter)) { FloatingNav(vm, scan) }
    }
}

/** Floating pill navigation with the Scan QR button in the centre. */
@Composable private fun FloatingNav(vm: BridgeViewModel, scan: () -> Unit) {
    val unread = vm.notifications.optInt("unread")
    val qr = vm.feature("qrScan")
    Box(Modifier.fillMaxWidth().background(Brush.verticalGradient(0f to Color.Transparent, .45f to Brand.Surface.copy(alpha = .92f), 1f to Brand.Surface))
        .navigationBarsPadding().padding(start = 14.dp, end = 14.dp, bottom = 10.dp, top = 30.dp), contentAlignment = Alignment.BottomCenter) {
        Row(Modifier.fillMaxWidth().height(66.dp).shadow(18.dp, RoundedCornerShape(26.dp), ambientColor = Brand.Primary.copy(alpha = .18f), spotColor = Brand.Primary.copy(alpha = .25f))
            .clip(RoundedCornerShape(26.dp)).background(Color.White).padding(horizontal = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            val tabs = TABS.filter { it.key != "modules" || vm.feature("modules") }
            tabs.forEachIndexed { i, t ->
                if (qr && i == tabs.size / 2) Spacer(Modifier.width(68.dp))
                val on = vm.tab == t.key
                val n = if (t.key == "approvals") vm.approvals.size else if (t.key == "alerts") unread else 0
                Column(Modifier.weight(1f).clip(RoundedCornerShape(18.dp)).clickable { vm.open(t.key) }.padding(vertical = 6.dp).testTag("nav-${t.key}"), horizontalAlignment = Alignment.CenterHorizontally) {
                    BadgedBox(badge = { if (n > 0) Badge(containerColor = Brand.Accent, contentColor = Brand.Ink) { Text(if (n > 99) "99+" else "$n") } }) {
                        Box(Modifier.size(width = 46.dp, height = 28.dp).clip(CircleShape).background(if (on) Brand.PrimarySoft else Color.Transparent), contentAlignment = Alignment.Center) {
                            Icon(t.icon, t.label, tint = if (on) Brand.Primary else Brand.Muted, modifier = Modifier.size(22.dp)) }
                    }
                    Text(t.label, style = MaterialTheme.typography.labelSmall, color = if (on) Brand.Primary else Brand.Muted, maxLines = 1)
                }
            }
        }
        if (qr) Column(Modifier.offset(y = (-22).dp).clickable(interactionSource = remember { androidx.compose.foundation.interaction.MutableInteractionSource() }, indication = null, onClick = scan).testTag("scanFab"),
            horizontalAlignment = Alignment.CenterHorizontally) {
            Box(Modifier.size(62.dp).clip(CircleShape).background(Color.White).padding(5.dp)) {
                Box(Modifier.fillMaxSize().shadow(6.dp, CircleShape, spotColor = Brand.Accent).clip(CircleShape).background(Brush.linearGradient(listOf(Brand.Accent, Color(0xFFFF9F1C)))),
                    contentAlignment = Alignment.Center) { Icon(painterResource(R.drawable.ic_qr), "Scan QR", tint = Brand.Ink, modifier = Modifier.size(26.dp)) }
            }
            Text("Scan QR", style = MaterialTheme.typography.labelSmall, color = Brand.Ink)
        }
    }
}

@Composable private fun Messages(vm: BridgeViewModel) {
    if (vm.error.isNotEmpty()) Banner(vm.error, true)
    if (vm.notice.isNotEmpty()) Banner(vm.notice, false)
}

@Composable private fun ContextChip(vm: BridgeViewModel) {
    var open by remember { mutableStateOf(false) }
    Box {
        Row(Modifier.padding(top = 14.dp).clip(CircleShape).background(Color.White.copy(alpha = .14f)).clickable { open = true }.padding(horizontal = 14.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Default.LocationOn, null, tint = Brand.Accent, modifier = Modifier.size(16.dp)); Spacer(Modifier.width(6.dp))
            Text(vm.selected?.label ?: "No site assigned", color = Color.White, style = MaterialTheme.typography.labelMedium, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
            Icon(Icons.Default.KeyboardArrowDown, null, tint = Color.White, modifier = Modifier.size(18.dp))
        }
        DropdownMenu(open, { open = false }) { vm.contexts.forEach { c -> DropdownMenuItem({ Text(c.label) }, { vm.pickContext(c); open = false }) } }
    }
}

// ---------------------------------------------- WORKSPACE ----------------------------------------------
/** Team Chat, Mail, Calendar, Web Search and To-Do — the same screens as the web ERP, opened in the in-app viewer. */
@Composable fun WorkspaceCard(vm: BridgeViewModel, web: (String) -> Unit) {
    val mods = vm.me.optJSONArray("modules")?.let { m -> (0 until m.length()).map { m.getString(it) } } ?: emptyList()
    val items = listOfNotNull(
        if ("chat" in mods || mods.isEmpty()) listOf("Team Chat", "/chat", "chat") else null,
        if ("mail" in mods || mods.isEmpty()) listOf("Mail", "/mail", "mail") else null,
        if ("calendar" in mods || mods.isEmpty()) listOf("Calendar", "/calendar", "calendar") else null,
        listOf("To-Do", "/tasks?view=todo", "todo"),
        listOf("Web Search", "/search", "search"))
    val icon = mapOf("chat" to Icons.Default.Send, "mail" to Icons.Default.Email, "calendar" to Icons.Default.DateRange, "todo" to Icons.Default.CheckCircle, "search" to Icons.Default.Search)
    val tint = mapOf("chat" to Color(0xFF367A3F), "mail" to Color(0xFFDC3545), "calendar" to Color(0xFF0B7BC1), "todo" to Color(0xFF8E5BD0), "search" to Brand.Primary)
    SectionCard("Workspace") {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            items.forEach { (label, path, key) ->
                val c = tint.getValue(key); val n = vm.badges[key] ?: 0
                Column(Modifier.weight(1f).clip(RoundedCornerShape(16.dp)).clickable { web(path) }.padding(vertical = 4.dp).testTag("ws_$key"), horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(contentAlignment = Alignment.TopEnd) {
                        Box(Modifier.size(50.dp).clip(RoundedCornerShape(17.dp)).background(Brush.linearGradient(listOf(c.copy(alpha = .16f), c.copy(alpha = .06f)))), contentAlignment = Alignment.Center) { Icon(icon.getValue(key), null, tint = c) }
                        if (n > 0) Text(if (n > 99) "99+" else "$n", color = Color.White, style = MaterialTheme.typography.labelSmall,
                            modifier = Modifier.offset(x = 6.dp, y = (-4).dp).clip(CircleShape).background(Brand.Danger).padding(horizontal = 6.dp, vertical = 1.dp))
                    }
                    Spacer(Modifier.height(6.dp)); Text(label, style = MaterialTheme.typography.labelSmall, color = Brand.Ink, maxLines = 1, textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                }
            }
        }
    }
}

// ---------------------------------------------- HOME ----------------------------------------------
@Composable fun HomeScreen(vm: BridgeViewModel, scan: () -> Unit, web: (String) -> Unit) {
    val d = vm.dashboard
    val first = vm.me.optString("name").substringBefore(' ')
    val hour = java.time.LocalTime.now(IST).hour
    val sections = d.rows("sections")
    val loading = d.length() == 0
    var section by remember { mutableStateOf<String?>(null) }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 150.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        item {
            CurvedHeader("${if (hour < 12) "Good morning" else if (hour < 17) "Good afternoon" else "Good evening"}, $first", roleOf(vm.me),
                trailing = { GlassIcon(rememberVectorPainter(Icons.Default.Refresh), "Refresh") { vm.open("home") }; GlassIcon(rememberVectorPainter(Icons.Default.Person), "Profile") { vm.open("profile") } }) {
                ContextChip(vm)
                if (!vm.feature("search")) Spacer(Modifier.height(26.dp))
                else Row(Modifier.padding(top = 12.dp, bottom = 26.dp).fillMaxWidth().height(48.dp).clip(RoundedCornerShape(16.dp)).background(Color.White).clickable { vm.open("search") }.padding(horizontal = 14.dp).testTag("homeSearch"),
                    verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Default.Search, null, tint = Brand.Muted); Spacer(Modifier.width(10.dp))
                    Text("Search document no., vendor, employee…", style = MaterialTheme.typography.bodyMedium, color = Brand.Muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
        }
        item { Column(Modifier.padding(horizontal = 16.dp).offset(y = (-40).dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            val a = d.optJSONObject("approvals") ?: JSONObject()
            ApprovalHero(vm.approvals.size.coerceAtLeast(a.optInt("total")), a.optInt("overdue"), loading) { vm.open("approvals") }
            AppNotices(vm)
            Messages(vm)
        } }
        item {
            val head = d.rows("headline")
            Column(Modifier.padding(horizontal = 16.dp).offset(y = (-40).dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                if (loading) repeat(2) { Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) { Skeleton(Modifier.weight(1f).height(96.dp)); Skeleton(Modifier.weight(1f).height(96.dp)) } }
                head.take(4).chunked(2).forEach { row -> Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    row.forEach { k -> KpiTile(k.optString("label"), kpiValue(k), k.optString("tone"), modifier = Modifier.weight(1f), onClick = k.optString("link").takeIf { it.startsWith("/") }?.let { l -> { web(l) } }) }
                    if (row.size == 1) Spacer(Modifier.weight(1f))
                } }
            }
        }
        item {
            Column(Modifier.padding(horizontal = 16.dp).offset(y = (-36).dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                if (vm.feature("askSpan")) SpanCard { vm.open("span") }
                WorkspaceCard(vm, web)
                SectionCard("Quick actions") {
                    val mods = vm.me.optJSONArray("modules")?.let { m -> (0 until m.length()).map { m.getString(it) } } ?: emptyList()
                    val server = vm.cfg.rows("quickActions")  // MB-ADMIN: admin-chosen, role-filtered on the server
                    val acts = if (vm.cfg.has("quickActions")) server.map { q -> Triple(q.optString("label"), quickIcon(q.optString("icon")),
                        { if (q.optString("kind") == "tab") vm.open(q.optString("target")) else web(q.optString("target")) }) } else listOfNotNull(
                        Triple("All modules", Icons.Default.Menu, { vm.open("modules") }),
                        Triple("My tasks", Icons.Default.Done, { vm.open("tasks") }),
                        Triple("Approvals", Icons.Default.CheckCircle, { vm.open("approvals") }),
                        if ("procurement" in mods) Triple("Material request", Icons.Default.Add, { web("/procurement/material-requests/new") }) else null,
                        if ("projects" in mods) Triple("Daily progress", Icons.Default.DateRange, { web("/projects/dpr/new") }) else null,
                        if ("quality" in mods) Triple("Raise snag", Icons.Default.Warning, { web("/quality/snags/new") }) else null,
                        if ("hr" in mods) Triple("Apply leave", Icons.Default.Face, { web("/hr/leaves/new") }) else null,
                        if ("plant" in mods) Triple("Machine log", Icons.Default.Build, { web("/plant/fuel/new") }) else null,
                        Triple("Report issue", Icons.Default.Info, { web("/helpdesk/tickets") }))
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(12.dp), maxItemsInEachRow = 4) {
                        acts.forEachIndexed { i, (l, ic, go) -> val c = Brand.Series[i % 4].let { if (it == Brand.Accent) Brand.Amber else it }
                            Column(Modifier.weight(1f).clip(RoundedCornerShape(16.dp)).clickable(onClick = go).padding(vertical = 4.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                                Box(Modifier.size(50.dp).clip(RoundedCornerShape(17.dp)).background(Brush.linearGradient(listOf(c.copy(alpha = .16f), c.copy(alpha = .06f)))), contentAlignment = Alignment.Center) { Icon(ic, null, tint = c) }
                                Spacer(Modifier.height(6.dp)); Text(l, style = MaterialTheme.typography.labelSmall, color = Brand.Ink, maxLines = 2, textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                            } }
                    }
                }
                if (vm.approvals.isNotEmpty()) SectionCard("Waiting on you", "See all", { vm.open("approvals") }) {
                    vm.approvals.take(3).forEach { t -> ApprovalRow(t) { vm.open("approvals") } }
                }
            }
        }
        if (sections.isNotEmpty()) item {
            Row(Modifier.offset(y = (-36).dp).horizontalScroll(rememberScrollState()).padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(section == null, { section = null }, { Text("My focus") }, shape = CircleShape)
                sections.forEach { s -> FilterChip(section == s.optString("module"), { section = s.optString("module") }, { Text(s.optString("title")) }, shape = CircleShape) }
            }
        }
        val shown = sections.filter { s -> if (section == null) s.optBoolean("focus") else s.optString("module") == section }.ifEmpty { if (section == null) sections.take(2) else emptyList() }
        items(shown, key = { it.optString("module") }) { s ->
            SectionCard(s.optString("title"), modifier = Modifier.padding(horizontal = 16.dp).offset(y = (-36).dp)) {
                val kp = s.rows("kpis")
                kp.chunked(2).forEach { row -> Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    row.forEach { k -> KpiTile(k.optString("label"), kpiValue(k), k.optString("tone"), modifier = Modifier.weight(1f), onClick = k.optString("link").takeIf { it.startsWith("/") }?.let { l -> { web(l) } }) }
                    if (row.size == 1) Spacer(Modifier.weight(1f))
                } }
                s.rows("charts").forEach { c ->
                    HorizontalDivider(color = Brand.Border)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(c.optString("title"), style = MaterialTheme.typography.titleSmall, color = Brand.Ink, modifier = Modifier.weight(1f))
                        if (c.optString("link").startsWith("/")) Text("Open", color = Brand.Primary, style = MaterialTheme.typography.labelMedium, modifier = Modifier.clickable { web(c.optString("link")) }.padding(4.dp))
                    }
                    ChartSpec(c)
                }
            }
        }
    }
}

/** Premium hero: what is waiting on me, overlapping the header. */
@Composable private fun ApprovalHero(waiting: Int, overdue: Int, loading: Boolean, open: () -> Unit) {
    Row(Modifier.fillMaxWidth().shadow(14.dp, CardShape, ambientColor = Brand.Primary.copy(alpha = .20f), spotColor = Brand.Primary.copy(alpha = .28f)).clip(CardShape)
        .background(Color.White).clickable(onClick = open).padding(18.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(54.dp).clip(RoundedCornerShape(18.dp)).background(Brush.linearGradient(listOf(Brand.Primary, Color(0xFF7C8BC4)))), contentAlignment = Alignment.Center) {
            Icon(Icons.Default.CheckCircle, null, tint = Color.White, modifier = Modifier.size(26.dp)) }
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text("Waiting on you", style = MaterialTheme.typography.bodySmall, color = Brand.Body)
            Row(verticalAlignment = Alignment.Bottom) {
                Text(if (loading) "—" else "$waiting", style = MaterialTheme.typography.headlineMedium, color = Brand.Ink)
                Text(if (waiting == 1) "  approval" else "  approvals", style = MaterialTheme.typography.bodyMedium, color = Brand.Body, modifier = Modifier.padding(bottom = 5.dp))
            }
        }
        if (overdue > 0) Pill("$overdue overdue", Brand.Danger, filled = true) else Pill(if (waiting == 0 && !loading) "Clear" else "On time", Brand.Success)
        Icon(Icons.Default.KeyboardArrowRight, null, tint = Brand.Muted)
    }
}

/** Entry card for Ask Span on Home. */
@Composable private fun SpanCard(open: () -> Unit) {
    Row(Modifier.fillMaxWidth().clip(CardShape).background(Brush.linearGradient(listOf(Brand.Dark, Color(0xFF1B2550), Brand.Primary))).clickable(onClick = open)
        .drawBehind { drawCircle(Brand.Accent.copy(alpha = .16f), radius = size.height * .9f, center = Offset(size.width, 0f)) }.padding(16.dp).testTag("spanCard"),
        verticalAlignment = Alignment.CenterVertically) {
        SpanAvatar(46.dp); Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text("Ask Span", style = MaterialTheme.typography.titleMedium, color = Color.White)
            Text("Approvals, records & how-to", style = MaterialTheme.typography.bodySmall, color = Color.White.copy(alpha = .75f), maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Box(Modifier.size(36.dp).clip(CircleShape).background(Brand.Accent), contentAlignment = Alignment.Center) { Icon(Icons.AutoMirrored.Filled.Send, null, tint = Brand.Ink, modifier = Modifier.size(18.dp)) }
    }
}
fun roleOf(me: JSONObject) = me.optJSONArray("roles")?.let { r -> (0 until r.length()).joinToString(", ") { human(r.getString(it).lowercase()) } }.orEmpty()

@Composable private fun ApprovalRow(t: JSONObject, onClick: () -> Unit) {
    val late = isPast(t.optString("dueAt"))
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Color(0xFFF7F8FC)).clickable(onClick = onClick).padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(40.dp).clip(RoundedCornerShape(12.dp)).background(if (late) Brand.Danger.copy(alpha = .12f) else Brand.PrimarySoft), contentAlignment = Alignment.Center) {
            Icon(if (late) Icons.Default.Warning else Icons.Default.CheckCircle, null, tint = if (late) Brand.Danger else Brand.Primary, modifier = Modifier.size(20.dp)) }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(t.optString("documentNo"), style = MaterialTheme.typography.titleSmall, color = Brand.Ink)
            Text("${t.optString("register")} · ${t.optString("stage")}", style = MaterialTheme.typography.bodySmall, color = Brand.Body, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Pill(if (late) "Overdue" else "Due ${shortDate(t.optString("dueAt")).substringBefore(',')}", if (late) Brand.Danger else Brand.Primary)
    }
}

// -------------------------------------------- APPROVALS --------------------------------------------
@Composable fun ApprovalsScreen(vm: BridgeViewModel, web: (String) -> Unit) {
    var open by remember { mutableStateOf<JSONObject?>(null) }
    Column(Modifier.fillMaxSize()) {
        CurvedHeader("Approvals", "${vm.approvals.size} waiting · ${vm.approvals.count { isPast(it.optString("dueAt")) }} overdue",
            trailing = { IconButton({ vm.open("approvals") }) { Icon(Icons.Default.Refresh, "Refresh", tint = Color.White) } }) {
            Row(Modifier.padding(top = 14.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("waiting" to "Waiting", "submitted" to "Submitted", "decided" to "Decided").forEach { (k, l) ->
                    val on = vm.historyKind == k
                    Text(l, color = if (on) Brand.Ink else Color.White, style = MaterialTheme.typography.labelLarge,
                        modifier = Modifier.clip(CircleShape).background(if (on) Color.White else Color.White.copy(alpha = .14f)).clickable { vm.approvalsKind(k) }.padding(horizontal = 16.dp, vertical = 8.dp))
                }
            }
        }
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 120.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item { Column(verticalArrangement = Arrangement.spacedBy(8.dp)) { Messages(vm) } }
            if (vm.historyKind == "waiting") {
                if (vm.approvals.isEmpty()) item { SectionCard { EmptyState("All caught up", "Nothing is waiting for your decision") } }
                items(vm.approvals, key = { it.optString("taskId") }) { t -> ApprovalCard(t) { open = t } }
            } else {
                if (vm.history.isEmpty()) item { SectionCard { EmptyState(if (vm.historyKind == "submitted") "Nothing submitted yet" else "No decisions yet") } }
                items(vm.history, key = { it.optString("id") }) { h ->
                    Column(Modifier.fillMaxWidth().clip(CardShape).background(Color.White).clickable { web(h.optString("link")) }.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) { Text(h.optString("documentNo"), style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f)); Pill(human(h.optString("status")), statusColor(h.optString("status"))) }
                        Text(h.optString("register"), style = MaterialTheme.typography.bodySmall, color = Brand.Body)
                        val sub = if (vm.historyKind == "submitted") (if (h.optString("waitingFor").isNotEmpty()) "At ${h.optString("stage")} · waiting for ${h.optString("waitingFor")}" else "") else "You: ${human(h.optString("decision"))}${if (h.optString("note").isNotEmpty()) " — “${h.optString("note")}”" else ""}"
                        if (sub.isNotEmpty()) Text(sub, style = MaterialTheme.typography.bodySmall, color = Brand.Ink)
                        Text(shortDate(h.optString("at")), style = MaterialTheme.typography.labelSmall, color = Brand.Muted)
                    }
                }
            }
        }
    }
    open?.let { t -> DecisionSheet(vm, t, { open = null }, web) }
}

@Composable private fun ApprovalCard(t: JSONObject, onClick: () -> Unit) {
    val late = isPast(t.optString("dueAt"))
    Column(Modifier.fillMaxWidth().clip(CardShape).background(Color.White).border(1.dp, if (late) Brand.Danger.copy(alpha = .35f) else Brand.Border, CardShape).clickable(onClick = onClick).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Pill(t.optString("register"), Brand.Primary); Spacer(Modifier.weight(1f)); Pill(if (late) "Overdue" else "Due ${shortDate(t.optString("dueAt"))}", if (late) Brand.Danger else Brand.Amber)
        }
        Text(t.optString("documentNo"), style = MaterialTheme.typography.titleMedium, color = Brand.Ink)
        if (t.optString("title").isNotBlank()) Text(t.optString("title"), style = MaterialTheme.typography.bodyMedium, color = Brand.Body, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Row { Text("${t.optString("stage")} · from ${t.optString("submittedBy")}", style = MaterialTheme.typography.bodySmall, color = Brand.Body, modifier = Modifier.weight(1f))
            val amt = t.optDouble("amount", Double.NaN); if (!amt.isNaN()) Text(money(amt), style = MaterialTheme.typography.titleSmall, color = Brand.Ink) }
    }
}

@Composable fun DecisionSheet(vm: BridgeViewModel, t: JSONObject, close: () -> Unit, web: (String) -> Unit) {
    var note by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf<String?>(null) }
    val native = t.optString("decideApi").let { it.isNotEmpty() && it != "null" } && vm.feature("phoneApprovals")
    ModalBottomSheet(close, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = Color.White, shape = RoundedCornerShape(topStart = 30.dp, topEnd = 30.dp)) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 22.dp).padding(bottom = 28.dp).navigationBarsPadding().imePadding(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Pill(t.optString("register")); Text(t.optString("documentNo"), style = MaterialTheme.typography.headlineSmall)
            InfoLine("Your stage", t.optString("stage")); InfoLine("Submitted by", "${t.optString("submittedBy")} · ${shortDate(t.optString("submittedAt"))}")
            InfoLine("Due", shortDate(t.optString("dueAt")) + if (isPast(t.optString("dueAt"))) " · overdue" else "")
            if (t.optString("project").isNotEmpty()) InfoLine("Project", t.optString("project"))
            t.optDouble("amount", Double.NaN).takeIf { !it.isNaN() }?.let { InfoLine("Amount", money(it)) }
            OutlinedButton({ if (t.optString("resource").isNotEmpty() && t.optString("recordId").isNotEmpty() && t.optString("decideApi").let { it.isNotEmpty() && it != "null" } && vm.tab != "modules") { close(); vm.openNative(t.optString("resource"), t.optString("recordId")) } else web(t.optString("link")) },
                Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp)) { Text(if (vm.tab == "modules") "Open full document" else "View document details") }
            if (native) {
                OutlinedTextField(note, { note = it }, label = { Text("Note (required to return / reject)") }, shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth(), minLines = 2)
                if (vm.error.isNotEmpty()) Banner(vm.error, true)
                if (confirm == null) Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedButton({ confirm = "return" }, Modifier.weight(1f).height(50.dp), enabled = note.isNotBlank() && !vm.busy, shape = RoundedCornerShape(16.dp)) { Text("Return") }
                    OutlinedButton({ confirm = "reject" }, Modifier.weight(1f).height(50.dp), enabled = note.isNotBlank() && !vm.busy, shape = RoundedCornerShape(16.dp), colors = ButtonDefaults.outlinedButtonColors(contentColor = Brand.Danger)) { Text("Reject") }
                    Button({ confirm = "approve" }, Modifier.weight(1.2f).height(50.dp), enabled = !vm.busy, shape = RoundedCornerShape(16.dp), colors = ButtonDefaults.buttonColors(containerColor = Brand.Success)) { Text("Approve") }
                } else Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(Brand.Surface).padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("Confirm ${human(confirm!!)} of ${t.optString("documentNo")}?", style = MaterialTheme.typography.titleSmall)
                    Text("The server checks the latest version and your authority before applying it.", style = MaterialTheme.typography.bodySmall, color = Brand.Body)
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        TextButton({ confirm = null }, Modifier.weight(1f)) { Text("Back") }
                        Button({ vm.decide(t, confirm!!, note) { close() } }, Modifier.weight(1f), enabled = !vm.busy, shape = RoundedCornerShape(14.dp),
                            colors = ButtonDefaults.buttonColors(containerColor = if (confirm == "approve") Brand.Success else if (confirm == "reject") Brand.Danger else Brand.Primary)) { Text("Confirm") }
                    }
                }
            } else Banner(if (!vm.feature("phoneApprovals")) "Approvals on the phone are switched off by your administrator — decide in the ERP." else "This document needs extra inputs to decide — open it in the ERP.", true)
        }
    }
}
@Composable private fun InfoLine(k: String, v: String) { Row { Text(k, style = MaterialTheme.typography.bodySmall, color = Brand.Body, modifier = Modifier.width(110.dp)); Text(v, style = MaterialTheme.typography.bodyMedium, color = Brand.Ink) } }

// ---------------------------------------------- SEARCH ----------------------------------------------
@Composable fun SearchScreen(vm: BridgeViewModel, web: (String) -> Unit) {
    var q by remember { mutableStateOf(vm.searched) }
    LaunchedEffect(q) { delay(350); if (q != vm.searched) vm.search(q) }
    Column(Modifier.fillMaxSize()) {
        CurvedHeader("Search", "Document no., vendor, employee, machine…", onBack = { vm.open("home") }) {
            TextField(q, { q = it }, Modifier.fillMaxWidth().padding(top = 14.dp).testTag("search"), placeholder = { Text("e.g. MR/APC/2026-27/00004") }, singleLine = true,
                leadingIcon = { Icon(Icons.Default.Search, null) }, trailingIcon = { if (q.isNotEmpty()) IconButton({ q = "" }) { Icon(Icons.Default.Clear, "Clear") } },
                shape = RoundedCornerShape(18.dp), keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search), keyboardActions = KeyboardActions(onSearch = { vm.search(q) }),
                colors = TextFieldDefaults.colors(focusedContainerColor = Color.White, unfocusedContainerColor = Color.White, focusedIndicatorColor = Color.Transparent, unfocusedIndicatorColor = Color.Transparent))
        }
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 120.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item { Messages(vm) }
            if (q.trim().length >= 2 && vm.results.isEmpty() && !vm.loadingTab) item { SectionCard { EmptyState("No match", "Only records your role can open are searched") } }
            if (q.trim().length < 2) item { SectionCard { EmptyState("Find any record", "Type at least 2 characters") } }
            items(vm.results, key = { it.optString("link") }) { r ->
                Row(Modifier.fillMaxWidth().clip(TileShape).background(Color.White).clickable { if (r.optString("id").isNotEmpty()) vm.openNative(r.optString("resource"), r.optString("id")) else web(r.optString("link")) }.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(42.dp).clip(RoundedCornerShape(13.dp)).background(Brand.PrimarySoft), contentAlignment = Alignment.Center) { Icon(Icons.Default.List, null, tint = Brand.Primary) }
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f)) {
                        Text(r.optString("documentNo"), style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(listOf(r.optString("register"), r.optString("title"), r.optString("sub")).filter { it.isNotBlank() }.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = Brand.Body, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                    if (r.optString("status").isNotEmpty()) Pill(human(r.optString("status")), statusColor(r.optString("status")))
                }
            }
        }
    }
}

// ---------------------------------------------- ALERTS ----------------------------------------------
@Composable fun AlertsScreen(vm: BridgeViewModel, web: (String) -> Unit) {
    val items = vm.notifications.rows("items")
    Column(Modifier.fillMaxSize()) {
        CurvedHeader("Notifications", "${vm.notifications.optInt("unread")} unread", trailing = { TextButton({ vm.markRead(null) }) { Text("Mark all read", color = Color.White) } }) {
            Row(Modifier.padding(top = 14.dp).horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("all" to "All", "unread" to "Unread", "approval" to "Approvals", "alert" to "Alerts").forEach { (k, l) ->
                    val on = vm.notifyTab == k
                    Text(l, color = if (on) Brand.Ink else Color.White, style = MaterialTheme.typography.labelLarge,
                        modifier = Modifier.clip(CircleShape).background(if (on) Color.White else Color.White.copy(alpha = .14f)).clickable { vm.alertsTab(k) }.padding(horizontal = 16.dp, vertical = 8.dp))
                }
            }
        }
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 16.dp, bottom = 120.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item { Messages(vm) }
            if (items.isEmpty()) item { SectionCard { EmptyState("You're all caught up") } }
            items(items, key = { it.optString("id") }) { n ->
                val c = when (n.optString("category")) { "reminder" -> Brand.Amber; "alert" -> Brand.Danger; "helpdesk" -> Brand.Success; else -> Brand.Primary }
                Row(Modifier.fillMaxWidth().clip(TileShape).background(if (n.optBoolean("read")) Color.White else Color(0xFFF5F7FF)).clickable { if (!n.optBoolean("read")) vm.markRead(n.optString("id")); web(n.optString("link")) }.padding(14.dp)) {
                    Box(Modifier.size(38.dp).clip(RoundedCornerShape(12.dp)).background(c.copy(alpha = .12f)), contentAlignment = Alignment.Center) {
                        Icon(when (n.optString("category")) { "reminder" -> Icons.Default.DateRange; "alert" -> Icons.Default.Warning; "helpdesk" -> Icons.Default.Build; else -> Icons.Default.CheckCircle }, null, tint = c, modifier = Modifier.size(19.dp)) }
                    Spacer(Modifier.width(12.dp))
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(n.optString("title"), style = MaterialTheme.typography.titleSmall, color = Brand.Ink)
                        if (n.optString("body").isNotEmpty()) Text(n.optString("body"), style = MaterialTheme.typography.bodySmall, color = Brand.Body, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        Text(shortDate(n.optString("createdAt")) + if (n.optBoolean("emailed")) " · emailed" else "", style = MaterialTheme.typography.labelSmall, color = Brand.Muted)
                    }
                    if (!n.optBoolean("read")) Box(Modifier.padding(top = 6.dp).size(9.dp).clip(CircleShape).background(Brand.Primary))
                }
            }
        }
    }
}

// ---------------------------------------------- PROFILE ----------------------------------------------
@Composable fun ProfileScreen(vm: BridgeViewModel, web: (String) -> Unit) {
    val p = vm.notifyPrefs
    val name = vm.me.optString("name")
    val initials = name.split(' ').filter { it.isNotBlank() }.take(2).joinToString("") { it.take(1).uppercase() }
    val roles = roleOf(vm.me).split(", ").filter { it.isNotBlank() }
    val mods = vm.me.optJSONArray("modules")?.length() ?: 0
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        // ---- identity header ----
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(bottomStart = 34.dp, bottomEnd = 34.dp)).background(Brand.HeaderGradient)
            .drawBehind {
                drawCircle(Color.White.copy(alpha = .06f), radius = size.width * .45f, center = Offset(size.width * .95f, 0f))
                drawCircle(Brand.Accent.copy(alpha = .10f), radius = size.width * .14f, center = Offset(size.width * .05f, size.height * .9f))
            }.statusBarsPadding().padding(start = 20.dp, end = 20.dp, top = 18.dp, bottom = 64.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Box(Modifier.size(92.dp).clip(CircleShape).background(Brush.linearGradient(listOf(Brand.Accent, Color(0xFFFF9F1C)))).padding(3.dp)) {
                Box(Modifier.fillMaxSize().clip(CircleShape).background(Brand.Primary), contentAlignment = Alignment.Center) {
                    Text(initials.ifEmpty { "?" }, style = MaterialTheme.typography.headlineMedium, color = Color.White) }
            }
            Spacer(Modifier.height(12.dp))
            Text(name, style = MaterialTheme.typography.titleLarge, color = Color.White, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(vm.me.optString("email"), style = MaterialTheme.typography.bodySmall, color = Color.White.copy(alpha = .72f))
            Spacer(Modifier.height(10.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                roles.take(3).forEach { r -> Text(r, style = MaterialTheme.typography.labelMedium, color = Color.White,
                    modifier = Modifier.clip(CircleShape).background(Color.White.copy(alpha = .14f)).border(1.dp, Color.White.copy(alpha = .2f), CircleShape).padding(horizontal = 12.dp, vertical = 5.dp)) }
            }
        }
        Column(Modifier.padding(horizontal = 16.dp).offset(y = (-42).dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            // ---- stats strip ----
            Row(Modifier.fillMaxWidth().shadow(14.dp, CardShape, ambientColor = Brand.Primary.copy(alpha = .18f), spotColor = Brand.Primary.copy(alpha = .25f))
                .clip(CardShape).background(Color.White).padding(vertical = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                listOf(Triple("${vm.approvals.size}", "Approvals", { vm.open("approvals") }), Triple("${vm.notifications.optInt("unread")}", "Unread", { vm.open("alerts") }),
                    Triple("${vm.contexts.size}", "Sites", {}), Triple("$mods", "Modules", {})).forEachIndexed { i, (v, l, go) ->
                    if (i > 0) Box(Modifier.width(1.dp).height(34.dp).background(Brand.Border))
                    Column(Modifier.weight(1f).clickable(onClick = go), horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(v, style = MaterialTheme.typography.titleLarge, color = Brand.Ink); Text(l, style = MaterialTheme.typography.labelSmall, color = Brand.Body)
                    }
                }
            }
            Messages(vm)
            // ---- account ----
            SectionCard("Account") {
                ProfileRow(Icons.Default.Email, "Email", vm.me.optString("email"))
                ProfileRow(Icons.Default.LocationOn, "Current site", vm.selected?.label ?: "Not assigned")
                ProfileRow(Icons.Default.Info, "Language · time zone", "${vm.me.optString("language").ifEmpty { "en" }.uppercase()} · ${vm.me.optString("displayTimeZone").ifEmpty { "Asia/Kolkata" }}")
            }
            // ---- notifications ----
            SectionCard("Email notifications") {
                if (p.length() == 0) repeat(3) { Skeleton(Modifier.fillMaxWidth().height(40.dp)) }
                else {
                    listOf(Triple("emailEnabled", "All emails", Icons.Default.Email), Triple("emailApprovals", "Approval requests", Icons.Default.CheckCircle),
                        Triple("emailReminders", "Reminders", Icons.Default.DateRange), Triple("emailAlerts", "Alerts", Icons.Default.Warning),
                        Triple("emailDigest", "Daily summary", Icons.Default.List)).forEach { (k, l, ic) ->
                        val on = k == "emailEnabled" || p.optBoolean("emailEnabled")
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            IconTile(ic, if (on) Brand.Primary else Brand.Muted)
                            Spacer(Modifier.width(12.dp))
                            Text(l, style = MaterialTheme.typography.bodyMedium, color = if (on) Brand.Ink else Brand.Muted, modifier = Modifier.weight(1f))
                            Switch(p.optBoolean(k), { vm.savePrefs(mapOf(k to it)) }, enabled = on,
                                colors = SwitchDefaults.colors(checkedTrackColor = Brand.Primary, uncheckedBorderColor = Brand.Border, uncheckedTrackColor = Brand.Surface))
                        }
                    }
                    HorizontalDivider(color = Brand.Border)
                    Text("Remind me every", style = MaterialTheme.typography.labelLarge, color = Brand.Ink)
                    Row(Modifier.fillMaxWidth().clip(CircleShape).background(Brand.Surface).padding(4.dp)) {
                        listOf(2, 4, 8, 12, 24).forEach { h -> val sel = p.optInt("reminderEveryHours") == h
                            Text(if (h < 24) "${h}h" else "1 day", style = MaterialTheme.typography.labelLarge, color = if (sel) Color.White else Brand.Body, textAlign = androidx.compose.ui.text.style.TextAlign.Center,
                                modifier = Modifier.weight(1f).clip(CircleShape).background(if (sel) Brand.Primary else Color.Transparent).clickable { vm.savePrefs(mapOf("reminderEveryHours" to h)) }.padding(vertical = 8.dp)) }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        MiniStat("Daily summary", "${p.optString("digestTime").ifEmpty { "—" }} IST", Modifier.weight(1f))
                        MiniStat("Quiet hours", if (p.optString("quietStart").isEmpty()) "Off" else "${p.optString("quietStart")}–${p.optString("quietEnd")}", Modifier.weight(1f))
                    }
                    if (!p.optBoolean("mailable")) Banner("No deliverable email on your profile — in-app only.", true)
                }
            }
            // ---- workspace ----
            SectionCard("Workspace") {
                listOf(Triple("Open web ERP", Icons.Default.Home, "/"), Triple("My IT tickets", Icons.Default.Build, "/helpdesk/tickets"), Triple("Reports", Icons.Default.List, "/reports/center"),
                    Triple("All notification settings", Icons.Default.Settings, "/me/notifications")).forEach { (l, ic, path) ->
                    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).clickable { web(path) }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                        IconTile(ic, Brand.Primary); Spacer(Modifier.width(12.dp))
                        Text(l, style = MaterialTheme.typography.bodyMedium, color = Brand.Ink, modifier = Modifier.weight(1f)); Icon(Icons.Default.KeyboardArrowRight, null, tint = Brand.Muted)
                    }
                }
            }
            OutlinedButton(vm::logout, Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(16.dp), border = androidx.compose.foundation.BorderStroke(1.dp, Brand.Danger.copy(alpha = .4f)),
                colors = ButtonDefaults.outlinedButtonColors(containerColor = Color.White, contentColor = Brand.Danger)) { Icon(Icons.Default.ExitToApp, null); Spacer(Modifier.width(8.dp)); Text("Sign out") }
            Text("BridgeLink ${BuildConfig.VERSION_NAME} · Apicon Real Infra", Modifier.align(Alignment.CenterHorizontally), style = MaterialTheme.typography.labelSmall, color = Brand.Muted)
            Spacer(Modifier.height(110.dp))
        }
    }
}

@Composable private fun IconTile(icon: ImageVector, tint: Color) {
    Box(Modifier.size(38.dp).clip(RoundedCornerShape(12.dp)).background(tint.copy(alpha = .10f)), contentAlignment = Alignment.Center) { Icon(icon, null, tint = tint, modifier = Modifier.size(19.dp)) }
}
@Composable private fun ProfileRow(icon: ImageVector, label: String, value: String) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        IconTile(icon, Brand.Primary); Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(label, style = MaterialTheme.typography.labelSmall, color = Brand.Muted)
            Text(value, style = MaterialTheme.typography.bodyMedium, color = Brand.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
    }
}
@Composable private fun MiniStat(label: String, value: String, modifier: Modifier) {
    Column(modifier.clip(RoundedCornerShape(14.dp)).background(Brand.Surface).padding(12.dp)) {
        Text(label, style = MaterialTheme.typography.labelSmall, color = Brand.Muted); Text(value, style = MaterialTheme.typography.titleSmall, color = Brand.Ink)
    }
}

// ---------------------------------------------- QR ACTIONS ----------------------------------------------
@Composable fun QrActionsScreen(vm: BridgeViewModel, web: (String) -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        CurvedHeader("Site actions", "QR ${vm.qr}", trailing = { TextButton({ vm.navigate("home") }) { Text("Close", color = Color.White) } }) { ContextChip(vm) }
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Messages(vm)
            if (vm.actions.isEmpty()) SectionCard { EmptyState("No actions for your role here") }
            vm.actions.forEach { a -> Row(Modifier.fillMaxWidth().clip(TileShape).background(Color.White).clickable(enabled = vm.selected != null) { web(a.optString("webRoute")) }.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(a.optString("label"), style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f)); Icon(Icons.Default.KeyboardArrowRight, null, tint = Brand.Primary) } }
        }
    }
}

/** MB-ADMIN icons for admin-chosen quick actions (server sends a short icon name). */
fun quickIcon(name: String): ImageVector = when (name) {
    "menu" -> Icons.Default.Menu; "done" -> Icons.Default.Done; "check" -> Icons.Default.CheckCircle; "search" -> Icons.Default.Search
    "add" -> Icons.Default.Add; "inbox" -> Icons.Default.ShoppingCart; "date" -> Icons.Default.DateRange; "warning" -> Icons.Default.Warning
    "face" -> Icons.Default.Face; "money" -> Icons.Default.Edit; "people" -> Icons.Default.Person; "build" -> Icons.Default.Build
    else -> Icons.Default.Info
}

/** Admin announcement + "update available" on Home. */
@Composable private fun AppNotices(vm: BridgeViewModel) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    vm.cfg.optJSONObject("announcement")?.let { a ->
        val c = when (a.optString("tone")) { "danger" -> Brand.Danger; "warning" -> Brand.Amber; else -> Brand.Primary }
        Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(c.copy(alpha = .10f)).padding(14.dp).testTag("announcement"), verticalAlignment = Alignment.CenterVertically) {
            Icon(if (a.optString("tone") == "info") Icons.Default.Info else Icons.Default.Warning, null, tint = c); Spacer(Modifier.width(10.dp))
            Text(a.optString("text"), style = MaterialTheme.typography.bodyMedium, color = Brand.Ink)
        }
    }
    if (vm.cfg.optBoolean("updateAvailable") && !vm.cfg.optBoolean("updateRequired")) {
        val url = vm.cfg.optString("updateUrl")
        Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Brand.Success.copy(alpha = .10f))
            .clickable(enabled = url.startsWith("https://")) { openExternal(ctx, url) }.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("A new version of BridgeLink is available", style = MaterialTheme.typography.bodyMedium, color = Brand.Ink, modifier = Modifier.weight(1f))
            if (url.startsWith("https://")) Text("Update", style = MaterialTheme.typography.labelLarge, color = Brand.Success)
        }
    }
}

/** Only the app's own update download leaves the app (an APK / Play Store link the admin set). */
fun openExternal(ctx: android.content.Context, url: String) {
    if (url.startsWith("https://")) runCatching { ctx.startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW, android.net.Uri.parse(url))) }
}

/** MB-ADMIN full-screen block: forced update, maintenance, or role not allowed on the app. */
@Composable fun GateScreen(vm: BridgeViewModel) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val (kind, msg) = vm.gate ?: return
    val url = vm.cfg.optString("updateUrl")
    val sup = vm.cfg.optJSONObject("support")
    Column(Modifier.fillMaxSize().background(Brand.HeaderGradient).statusBarsPadding().navigationBarsPadding().padding(28.dp).testTag("gate-$kind"),
        verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
        Box(Modifier.size(84.dp).clip(RoundedCornerShape(26.dp)).background(Color.White.copy(alpha = .14f)), contentAlignment = Alignment.Center) {
            Icon(when (kind) { "update" -> Icons.Default.Refresh; "maintenance" -> Icons.Default.Build; else -> Icons.Default.Lock }, null, tint = Brand.Accent, modifier = Modifier.size(40.dp)) }
        Spacer(Modifier.height(22.dp))
        Text(when (kind) { "update" -> "Update required"; "maintenance" -> "Under maintenance"; else -> "App access is off" }, style = MaterialTheme.typography.headlineSmall, color = Color.White)
        Spacer(Modifier.height(10.dp))
        Text(msg, style = MaterialTheme.typography.bodyMedium, color = Color.White.copy(alpha = .8f), textAlign = androidx.compose.ui.text.style.TextAlign.Center)
        Spacer(Modifier.height(28.dp))
        if (kind == "update" && url.startsWith("https://")) Button({ openExternal(ctx, url) }, Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(16.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Brand.Accent, contentColor = Brand.Ink)) { Text("Update now") }
        if (kind != "update" || !url.startsWith("https://")) Button({ vm.retryGate() }, Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(16.dp),
            colors = ButtonDefaults.buttonColors(containerColor = Color.White, contentColor = Brand.Primary)) { Text("Try again") }
        if (vm.signedIn) TextButton({ vm.logout() }, Modifier.padding(top = 8.dp)) { Text("Sign out", color = Color.White) }
        val contact = listOfNotNull(sup?.optString("phone")?.takeIf { it.isNotBlank() }, sup?.optString("email")?.takeIf { it.isNotBlank() }).joinToString(" · ")
        if (contact.isNotEmpty()) Text("Help: $contact", style = MaterialTheme.typography.labelMedium, color = Color.White.copy(alpha = .7f), modifier = Modifier.padding(top = 18.dp))
    }
}
