@file:OptIn(ExperimentalLayoutApi::class)
package com.apicon.bridgelink

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.slideInVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.rememberVectorPainter
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp

/** Guided menus — same tree as the web assistant; module-gated options hide for roles without the module. */
private val FLOW: Map<String, Pair<String, List<ChatOpt>>> = mapOf(
    "menu" to ("What would you like to do?" to listOf(
        ChatOpt("Approvals", next = "approvals"), ChatOpt("Create something", next = "create"), ChatOpt("Find a record", tab = "search"),
        ChatOpt("Reports & dashboards", next = "reports"), ChatOpt("How do I…", next = "howto"), ChatOpt("Report an issue to IT", go = "/helpdesk/tickets"))),
    "approvals" to ("Approvals:" to listOf(
        ChatOpt("What is waiting on me?", ask = "What is waiting for my approval?"), ChatOpt("Open approvals", tab = "approvals"),
        ChatOpt("Notifications", tab = "alerts"), ChatOpt("Reminder timing", tab = "profile"))),
    "create" to ("What do you want to create?" to listOf(
        ChatOpt("Material request", go = "/procurement/material-requests/new", mod = "procurement"), ChatOpt("Indent", go = "/procurement/indents/new", mod = "procurement"),
        ChatOpt("Goods receipt (GRN)", go = "/procurement/grn/new", mod = "procurement"), ChatOpt("Daily progress report", go = "/projects/dpr/new", mod = "projects"),
        ChatOpt("Snag", go = "/quality/snags/new", mod = "quality"), ChatOpt("Inspection checklist", go = "/quality/checklists/new", mod = "quality"),
        ChatOpt("Measurement", go = "/contracts/measurements/new", mod = "contracts"), ChatOpt("RA bill", go = "/sales/running-bills/new", mod = "sales"),
        ChatOpt("Journal voucher", go = "/accounts/journals/new", mod = "accounts"), ChatOpt("Vendor payment", go = "/accounts/vendor-payments/new", mod = "accounts"),
        ChatOpt("Labour attendance", go = "/labour/attendance/new", mod = "labour"), ChatOpt("Machine log", go = "/plant/fuel/new", mod = "plant"),
        ChatOpt("Leave request", go = "/hr/leaves/new", mod = "hr"), ChatOpt("Expense claim", go = "/hr/claims/new", mod = "hr"), ChatOpt("IT ticket", go = "/helpdesk/tickets"))),
    "reports" to ("Reports:" to listOf(
        ChatOpt("My dashboard", tab = "home"), ChatOpt("Report Center", go = "/reports/center"), ChatOpt("Procurement MIS", go = "/procurement/mis", mod = "procurement"),
        ChatOpt("Projects MIS", go = "/projects/mis", mod = "projects"), ChatOpt("Sales MIS", go = "/sales/mis", mod = "sales"),
        ChatOpt("Trial balance", go = "/accounts/trial-balance", mod = "accounts"), ChatOpt("HR MIS", go = "/hr/mis", mod = "hr"))),
    "howto" to ("Pick a topic:" to listOf(
        ChatOpt("Raise and track a material request", ask = "Material request kaise banate hain aur track kaise karte hain?", mod = "procurement"),
        ChatOpt("File today's DPR", ask = "How do I file a daily progress report (DPR)?", mod = "projects"),
        ChatOpt("Close a snag", ask = "How do I close a snag with evidence?", mod = "quality"),
        ChatOpt("RA bill → certificate → receipt", ask = "Explain the RA bill → client certificate → receipt flow", mod = "sales"),
        ChatOpt("Vendor payment & bank reco", ask = "How do vendor payments, release and bank reconciliation work?", mod = "accounts"),
        ChatOpt("Labour attendance & wages", ask = "How do labour attendance and wage runs work?", mod = "labour"),
        ChatOpt("Machine log & diesel", ask = "How do I record a machine daily log and diesel issue?", mod = "plant"),
        ChatOpt("Apply for leave", ask = "Leave kaise apply karte hain?", mod = "hr"),
        ChatOpt("Which modules can I use?", ask = "Which modules are live for my role?"))),
)

private data class Starter(val title: String, val q: String, val mod: String? = null)
private val STARTERS = listOf(
    Starter("What is waiting on me?", "What is waiting for my approval?"),
    Starter("My latest material requests", "Show my latest material requests", "procurement"),
    Starter("How do I file today's DPR?", "How do I file a daily progress report (DPR)?", "projects"),
    Starter("Close a snag with evidence", "How do I close a snag with evidence?", "quality"),
    Starter("How do vendor payments work?", "How do vendor payments, release and bank reconciliation work?", "accounts"),
    Starter("Apply for leave", "Leave kaise apply karte hain?", "hr"),
    Starter("Machine log & diesel", "How do I record a machine daily log and diesel issue?", "plant"),
    Starter("Which modules can I use?", "Which modules are live for my role?"),
)
private val FOLLOW = listOf("Show me step by step", "Hindi mein samjhao", "Where is this screen?")

@Composable fun SpanScreen(vm: BridgeViewModel, scan: () -> Unit, web: (String) -> Unit) {
    val mods = remember(vm.me) { vm.me.optJSONArray("modules")?.let { m -> (0 until m.length()).map { m.getString(it) }.toSet() } ?: emptySet() }
    fun allowed(o: ChatOpt) = o.mod == null || o.mod in mods
    fun step(key: String, label: String?) { FLOW[key]?.let { (t, o) -> vm.guided(label, ChatMsg("assistant", t, o.filter(::allowed), local = true)) } }
    fun pick(o: ChatOpt) = when {
        o.ask != null -> vm.ask(o.ask)
        o.next != null -> step(o.next, o.label)
        o.tab != null -> vm.open(o.tab)
        o.go != null -> web(o.go)
        else -> Unit
    }
    // In-app routes open native tabs; everything else opens the signed-in web ERP.
    fun link(path: String) = when (path.substringBefore('?')) {
        "/inbox", "/approvals" -> vm.open("approvals"); "/notifications" -> vm.open("alerts"); "/me/notifications" -> vm.open("profile")
        "/dashboard", "/" -> vm.open("home"); else -> web(path)
    }
    val list = rememberLazyListState()
    var text by remember { mutableStateOf("") }
    LaunchedEffect(vm.chat.size, vm.chatBusy) { val n = vm.chat.size + (if (vm.chatBusy) 1 else 0); if (n > 0) list.animateScrollToItem(n) }

    Column(Modifier.fillMaxSize().background(Brand.Surface)) {
        // ---- header ----
        Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(bottomStart = 28.dp, bottomEnd = 28.dp)).background(Brand.HeaderGradient).statusBarsPadding()
            .padding(start = 4.dp, end = 8.dp, top = 6.dp, bottom = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton({ vm.open("home") }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back", tint = Color.White) }
            SpanAvatar(40.dp); Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text("Ask Span", style = MaterialTheme.typography.titleMedium, color = Color.White)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(7.dp).clip(CircleShape).background(if (vm.aiOn == false) Brand.Accent else Color(0xFF5BD37A)))
                    Spacer(Modifier.width(6.dp))
                    Text(when { vm.chatBusy -> "Typing…"; vm.aiOn == false -> "Built-in help · role-aware"; else -> "AI assistant · role-aware" },
                        style = MaterialTheme.typography.labelSmall, color = Color.White.copy(alpha = .75f))
                }
            }
            if (vm.chat.isNotEmpty()) GlassIcon(rememberVectorPainter(Icons.Default.Refresh), "New chat") { vm.newChat() }
        }
        // ---- conversation ----
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), state = list, contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (vm.chat.isEmpty()) item { Welcome(vm, mods, { vm.ask(it) }) { step("menu", null) } }
            itemsIndexed(vm.chat) { i, m ->
                val last = i == vm.chat.lastIndex
                AnimatedVisibility(true, enter = fadeIn(tween(250)) + slideInVertically(tween(250)) { it / 4 }) {
                    if (m.role == "user") UserBubble(m.text)
                    else BotBubble(m, ::link, options = if (m.options.isNotEmpty() && last && !vm.chatBusy) m.options else emptyList(), onPick = ::pick,
                        follow = if (last && !m.local && !m.failed && !vm.chatBusy) FOLLOW else emptyList(), onFollow = { vm.ask(it) },
                        retry = if (last && m.failed) ({ vm.retryLast() }) else null)
                }
            }
            if (vm.chatBusy) item { Typing() }
        }
        // ---- composer ----
        Column(Modifier.fillMaxWidth().background(Color.White).navigationBarsPadding().imePadding()) {
            HorizontalDivider(color = Brand.Border)
            Row(Modifier.padding(horizontal = 10.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(44.dp).clip(CircleShape).background(Brand.PrimarySoft).clickable { step("menu", "Menu") }.testTag("spanMenu"), contentAlignment = Alignment.Center) {
                    Icon(Icons.Default.Menu, "Guided menu", tint = Brand.Primary) }
                Spacer(Modifier.width(8.dp))
                TextField(text, { text = it.take(2000) }, Modifier.weight(1f).testTag("spanInput"), placeholder = { Text("Ask about approvals, records, how-to…", maxLines = 1) },
                    maxLines = 4, shape = RoundedCornerShape(22.dp), keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { if (text.isNotBlank()) { vm.ask(text); text = "" } }),
                    colors = TextFieldDefaults.colors(focusedContainerColor = Brand.Surface, unfocusedContainerColor = Brand.Surface, focusedIndicatorColor = Color.Transparent, unfocusedIndicatorColor = Color.Transparent))
                Spacer(Modifier.width(8.dp))
                val can = text.isNotBlank() && !vm.chatBusy
                Box(Modifier.size(46.dp).clip(CircleShape).background(if (can) Brush.linearGradient(listOf(Brand.Primary, Color(0xFF7C8BC4))) else Brush.linearGradient(listOf(Brand.Border, Brand.Border)))
                    .clickable(enabled = can) { vm.ask(text); text = "" }.testTag("spanSend"), contentAlignment = Alignment.Center) {
                    Icon(Icons.AutoMirrored.Filled.Send, "Send", tint = if (can) Color.White else Brand.Muted, modifier = Modifier.size(20.dp)) }
            }
        }
    }
}

@Composable private fun Welcome(vm: BridgeViewModel, mods: Set<String>, ask: (String) -> Unit, menu: () -> Unit) {
    Column(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(14.dp)) {
        SpanAvatar(72.dp)
        Text("Hi ${vm.me.optString("name").substringBefore(' ')}, I'm Span", style = MaterialTheme.typography.titleLarge, color = Brand.Ink, textAlign = TextAlign.Center)
        Text("I only see what your role can see.", style = MaterialTheme.typography.bodySmall, color = Brand.Body, textAlign = TextAlign.Center)
        val starters = STARTERS.filter { it.mod == null || it.mod in mods }.take(6)
        starters.chunked(2).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                row.forEach { s ->
                    Column(Modifier.weight(1f).height(86.dp).shadow(3.dp, TileShape, spotColor = Brand.Primary.copy(alpha = .12f)).clip(TileShape).background(Color.White)
                        .clickable { ask(s.q) }.padding(12.dp), verticalArrangement = Arrangement.SpaceBetween) {
                        Icon(painterResource(R.drawable.ic_spark), null, tint = Brand.Accent, modifier = Modifier.size(16.dp))
                        Text(s.title, style = MaterialTheme.typography.labelLarge, color = Brand.Ink, maxLines = 2)
                    }
                }
                if (row.size == 1) Spacer(Modifier.weight(1f))
            }
        }
        OptionChip("Open guided menu", Icons.Default.Menu, menu)
    }
}

@Composable private fun UserBubble(text: String) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
        Text(text, color = Color.White, style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.widthIn(max = 290.dp).clip(RoundedCornerShape(20.dp, 20.dp, 6.dp, 20.dp))
                .background(Brush.linearGradient(listOf(Brand.Primary, Color(0xFF5A6DB8)))).padding(horizontal = 14.dp, vertical = 10.dp))
    }
}

@Composable private fun BotBubble(m: ChatMsg, link: (String) -> Unit, options: List<ChatOpt>, onPick: (ChatOpt) -> Unit, follow: List<String>, onFollow: (String) -> Unit, retry: (() -> Unit)?) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
        SpanAvatar(28.dp); Spacer(Modifier.width(8.dp))
        Column(Modifier.weight(1f, fill = false), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Box(Modifier.widthIn(max = 300.dp).shadow(2.dp, RoundedCornerShape(6.dp, 20.dp, 20.dp, 20.dp), spotColor = Brand.Primary.copy(alpha = .10f))
                .clip(RoundedCornerShape(6.dp, 20.dp, 20.dp, 20.dp)).background(if (m.failed) Color(0xFFFFF3F4) else Color.White)
                .border(1.dp, if (m.failed) Brand.Danger.copy(alpha = .25f) else Brand.Border, RoundedCornerShape(6.dp, 20.dp, 20.dp, 20.dp)).padding(horizontal = 14.dp, vertical = 11.dp)) {
                Markdown(m.text, if (m.failed) Brand.Danger else Brand.Ink, Brand.Primary, link)
            }
            if (options.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                options.forEach { o -> OptionChip(o.label, when { o.ask != null -> null; o.next != null -> Icons.Default.KeyboardArrowRight; else -> Icons.AutoMirrored.Filled.Send }) { onPick(o) } }
            }
            if (follow.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                follow.forEach { f -> Text(f, style = MaterialTheme.typography.labelMedium, color = Brand.Body,
                    modifier = Modifier.clip(CircleShape).border(1.dp, Brand.Border, CircleShape).clickable { onFollow(f) }.padding(horizontal = 12.dp, vertical = 6.dp)) }
            }
            if (retry != null) Text("Try again", style = MaterialTheme.typography.labelLarge, color = Brand.Primary, modifier = Modifier.clip(CircleShape).clickable(onClick = retry).padding(6.dp))
        }
    }
}

@Composable private fun OptionChip(label: String, icon: androidx.compose.ui.graphics.vector.ImageVector?, onClick: () -> Unit) {
    Row(Modifier.clip(CircleShape).background(Brand.PrimarySoft).border(1.dp, Brand.Primary.copy(alpha = .18f), CircleShape).clickable(onClick = onClick)
        .padding(start = 14.dp, end = if (icon != null) 10.dp else 14.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, style = MaterialTheme.typography.labelLarge, color = Brand.Primary)
        if (icon != null) { Spacer(Modifier.width(4.dp)); Icon(icon, null, tint = Brand.Primary, modifier = Modifier.size(15.dp)) }
    }
}

@Composable private fun Typing() {
    val t = rememberInfiniteTransition(label = "typing")
    Row(verticalAlignment = Alignment.CenterVertically) {
        SpanAvatar(28.dp); Spacer(Modifier.width(8.dp))
        Row(Modifier.clip(RoundedCornerShape(6.dp, 20.dp, 20.dp, 20.dp)).background(Color.White).border(1.dp, Brand.Border, RoundedCornerShape(6.dp, 20.dp, 20.dp, 20.dp))
            .padding(horizontal = 16.dp, vertical = 14.dp), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
            repeat(3) { i ->
                val a by t.animateFloat(.25f, 1f, infiniteRepeatable(tween(520, delayMillis = i * 160), RepeatMode.Reverse), label = "d$i")
                Box(Modifier.size(8.dp).alpha(a).clip(CircleShape).background(Brand.Primary))
            }
        }
    }
}
