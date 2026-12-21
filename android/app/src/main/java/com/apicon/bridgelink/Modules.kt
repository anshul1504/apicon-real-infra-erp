@file:OptIn(ExperimentalLayoutApi::class)
package com.apicon.bridgelink

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.time.LocalDate
import java.time.format.DateTimeFormatter

fun hex(c: String): Color = runCatching { Color(android.graphics.Color.parseColor(c)) }.getOrDefault(Brand.Primary)
fun moduleIcon(key: String): ImageVector = when (key) {
    "procurement" -> Icons.Default.ShoppingCart; "vendors" -> Icons.Default.AccountBox; "projects" -> Icons.Default.Place
    "contracts" -> Icons.Default.Build; "quality" -> Icons.Default.CheckCircle; "sales" -> Icons.Default.Star
    "accounting" -> Icons.Default.List; "hr" -> Icons.Default.Face; "labour" -> Icons.Default.Person
    "assets" -> Icons.Default.Lock; "plant" -> Icons.Default.Settings; "helpdesk" -> Icons.Default.Info; else -> Icons.Default.Menu
}
/** ISO date / datetime → "14 Dec 2026" or "14 Dec, 18:30" (IST). */
fun niceDate(v: String?): String {
    if (v.isNullOrBlank() || v == "null") return ""
    if (v.length == 10) return runCatching { LocalDate.parse(v).format(DateTimeFormatter.ofPattern("dd MMM yyyy")) }.getOrDefault(v)
    return shortDate(v.replace(' ', 'T')).ifEmpty { v.take(16) }
}

// =============================================== MODULES ===============================================
@Composable fun ModulesScreen(vm: BridgeViewModel, web: (String) -> Unit) {
    val top = vm.stack.lastOrNull()
    when {
        top == null -> ModuleGrid(vm)
        top.startsWith("module:") -> ModuleRegisters(vm, top.removePrefix("module:"), web)
        top.startsWith("register:") -> RegisterScreen(vm, top.removePrefix("register:"), web)
        top.startsWith("record:") -> top.split(":").let { RecordScreen(vm, it[1], it[2], web) }
    }
}

@Composable private fun ModuleGrid(vm: BridgeViewModel) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 150.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        item {
            CurvedHeader("Modules", "${vm.modules.sumOf { it.rows("registers").size }} registers for your role",
                trailing = { GlassIcon(androidx.compose.ui.graphics.vector.rememberVectorPainter(Icons.Default.Refresh), "Refresh") { vm.loadModules() } }) {
                Row(Modifier.padding(top = 14.dp, bottom = 8.dp).fillMaxWidth().height(48.dp).clip(RoundedCornerShape(16.dp)).background(Color.White).clickable { vm.open("search") }.padding(horizontal = 14.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Default.Search, null, tint = Brand.Muted); Spacer(Modifier.width(10.dp))
                    Text("Find any document, vendor, employee…", style = MaterialTheme.typography.bodyMedium, color = Brand.Muted, maxLines = 1)
                }
            }
        }
        if (vm.modules.isEmpty()) item { Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            repeat(3) { Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) { Skeleton(Modifier.weight(1f).height(130.dp)); Skeleton(Modifier.weight(1f).height(130.dp)) } } } }
        item {
            Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (vm.modules.isNotEmpty() && vm.feature("tasks")) Row(Modifier.fillMaxWidth().shadow(6.dp, CardShape, spotColor = hex("#8E5BD0").copy(alpha = .25f)).clip(CardShape).background(Color.White)
                    .clickable { vm.open("tasks") }.padding(16.dp).testTag("module-tasks"), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(46.dp).clip(RoundedCornerShape(15.dp)).background(Brush.linearGradient(listOf(hex("#8E5BD0"), hex("#B08AE6")))), contentAlignment = Alignment.Center) {
                        Icon(Icons.Default.Done, null, tint = Color.White) }
                    Spacer(Modifier.width(14.dp))
                    Column(Modifier.weight(1f)) {
                        Text("Work tasks", style = MaterialTheme.typography.titleSmall, color = Brand.Ink)
                        Text("Assign work, track it, close after checking", style = MaterialTheme.typography.labelSmall, color = Brand.Body)
                    }
                    Icon(Icons.Default.KeyboardArrowRight, null, tint = Brand.Muted)
                }
                vm.modules.chunked(2).forEach { row -> Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    row.forEach { m -> ModuleCard(m, Modifier.weight(1f)) { vm.pushModule(m.optString("key")) } }
                    if (row.size == 1) Spacer(Modifier.weight(1f))
                } }
            }
        }
    }
}

@Composable private fun ModuleCard(m: JSONObject, modifier: Modifier, onClick: () -> Unit) {
    val c = hex(m.optString("color"))
    Column(modifier.height(138.dp).shadow(6.dp, CardShape, ambientColor = c.copy(alpha = .15f), spotColor = c.copy(alpha = .2f)).clip(CardShape).background(Color.White)
        .clickable(onClick = onClick).padding(16.dp).testTag("module-${m.optString("key")}"), verticalArrangement = Arrangement.SpaceBetween) {
        Box(Modifier.size(46.dp).clip(RoundedCornerShape(15.dp)).background(Brush.linearGradient(listOf(c, c.copy(alpha = .7f)))), contentAlignment = Alignment.Center) {
            Icon(moduleIcon(m.optString("key")), null, tint = Color.White, modifier = Modifier.size(23.dp)) }
        Column {
            Text(m.optString("title"), style = MaterialTheme.typography.titleSmall, color = Brand.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text("${m.rows("registers").size} registers · ${m.optInt("total")} records", style = MaterialTheme.typography.labelSmall, color = Brand.Body)
        }
    }
}

@Composable private fun ModuleRegisters(vm: BridgeViewModel, key: String, web: (String) -> Unit) {
    val m = vm.modules.find { it.optString("key") == key } ?: return
    val c = hex(m.optString("color"))
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 40.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { CurvedHeader(m.optString("title"), "${m.optInt("total")} records", onBack = { vm.back() }) {} }
        val regs = m.rows("registers")
        val creatable = regs.filter { it.optString("newForm").startsWith("/") }
        if (creatable.isNotEmpty()) item {
            Column(Modifier.padding(horizontal = 16.dp)) {
                Text("Create", style = MaterialTheme.typography.labelLarge, color = Brand.Body, modifier = Modifier.padding(bottom = 8.dp))
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    creatable.forEach { r -> Row(Modifier.clip(CircleShape).background(c.copy(alpha = .12f)).clickable { web(r.optString("newForm")) }.padding(horizontal = 14.dp, vertical = 9.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Add, null, tint = c, modifier = Modifier.size(16.dp)); Spacer(Modifier.width(4.dp))
                        Text(singular(r.optString("label")), style = MaterialTheme.typography.labelLarge, color = c) } }
                }
            }
        }
        item { Text("Registers", style = MaterialTheme.typography.labelLarge, color = Brand.Body, modifier = Modifier.padding(start = 16.dp, top = 6.dp)) }
        items(regs, key = { it.optString("resource") }) { r ->
            Row(Modifier.padding(horizontal = 16.dp).fillMaxWidth().clip(TileShape).background(Color.White).border(1.dp, Brand.Border, TileShape)
                .clickable { vm.openRegister(r.optString("resource")) }.padding(14.dp).testTag("reg-${r.optString("resource")}"), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(42.dp).clip(RoundedCornerShape(13.dp)).background(c.copy(alpha = .10f)), contentAlignment = Alignment.Center) {
                    Text(r.optString("label").take(1), color = c, style = MaterialTheme.typography.titleMedium) }
                Spacer(Modifier.width(12.dp))
                Text(r.optString("label"), style = MaterialTheme.typography.titleSmall, color = Brand.Ink, modifier = Modifier.weight(1f))
                Text("${r.optInt("count")}", style = MaterialTheme.typography.titleSmall, color = Brand.Body,
                    modifier = Modifier.clip(CircleShape).background(Brand.Surface).padding(horizontal = 10.dp, vertical = 3.dp))
                Icon(Icons.Default.KeyboardArrowRight, null, tint = Brand.Muted)
            }
        }
    }
}
fun singular(s: String) = when { s.endsWith("ies") -> s.dropLast(3) + "y"; s.endsWith("ses") -> s.dropLast(2); s.endsWith("s") -> s.dropLast(1); else -> s }

// =============================================== REGISTER LIST ===============================================
@Composable private fun RegisterScreen(vm: BridgeViewModel, resource: String, web: (String) -> Unit) {
    val reg = vm.modules.flatMap { it.rows("registers") }.find { it.optString("resource") == resource }
    val label = vm.regData.optString("label").ifEmpty { reg?.optString("label") ?: human(resource) }
    var q by remember(resource) { mutableStateOf(vm.regQuery) }
    LaunchedEffect(q) { delay(400); if (q != vm.regQuery) vm.registerFilter(resource, q = q) }
    val list = rememberLazyListState()
    val nearEnd by remember { derivedStateOf { (list.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0) >= list.layoutInfo.totalItemsCount - 3 } }
    LaunchedEffect(nearEnd, vm.regItems.size) { if (nearEnd && vm.regItems.isNotEmpty()) vm.moreRegister(resource) }
    val total = vm.regData.rows("facets").sumOf { it.optInt("count") }
    Box(Modifier.fillMaxSize()) {
        LazyColumn(Modifier.fillMaxSize(), state = list, contentPadding = PaddingValues(bottom = 110.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item {
                CurvedHeader(label, if (total > 0) "$total records" else null, onBack = { vm.back() }) {
                    TextField(q, { q = it }, Modifier.fillMaxWidth().padding(top = 12.dp).testTag("regSearch"), placeholder = { Text("Search $label") }, singleLine = true,
                        leadingIcon = { Icon(Icons.Default.Search, null) }, trailingIcon = { if (q.isNotEmpty()) IconButton({ q = "" }) { Icon(Icons.Default.Clear, "Clear") } },
                        shape = RoundedCornerShape(16.dp), keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search), keyboardActions = KeyboardActions(onSearch = { vm.registerFilter(resource, q = q) }),
                        colors = TextFieldDefaults.colors(focusedContainerColor = Color.White, unfocusedContainerColor = Color.White, focusedIndicatorColor = Color.Transparent, unfocusedIndicatorColor = Color.Transparent))
                }
            }
            val facets = vm.regData.rows("facets")
            if (facets.size > 1) item {
                Row(Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(vm.regStatus.isEmpty(), { vm.registerFilter(resource, status = "") }, { Text("All · $total") }, shape = CircleShape)
                    facets.forEach { f -> val st = f.optString("status")
                        FilterChip(vm.regStatus == st, { vm.registerFilter(resource, status = st) }, { Text("${human(st)} · ${f.optInt("count")}") }, shape = CircleShape,
                            leadingIcon = { Box(Modifier.size(8.dp).clip(CircleShape).background(statusColor(st))) }) }
                }
            }
            if (vm.regItems.isEmpty() && vm.regLoading) item { Column(verticalArrangement = Arrangement.spacedBy(10.dp)) { repeat(5) { Skeleton(Modifier.padding(horizontal = 16.dp).fillMaxWidth().height(78.dp)) } } }
            if (vm.regItems.isEmpty() && !vm.regLoading && vm.regData.length() > 0) item { Box(Modifier.padding(horizontal = 16.dp)) { SectionCard { EmptyState(if (q.isNotEmpty() || vm.regStatus.isNotEmpty()) "No match" else "Nothing here yet") } } }
            items(vm.regItems, key = { it.optString("id") }) { r -> RecordRow(r) { vm.openRecord(resource, r.optString("id")) } }
            if (vm.regLoading && vm.regItems.isNotEmpty()) item { Box(Modifier.fillMaxWidth().padding(12.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp) } }
        }
        reg?.optString("newForm")?.takeIf { it.startsWith("/") }?.let { nf ->
            ExtendedFloatingActionButton(onClick = { web(nf) }, modifier = Modifier.align(Alignment.BottomEnd).navigationBarsPadding().padding(18.dp).testTag("regNew"), containerColor = Brand.Primary, contentColor = Color.White,
                shape = RoundedCornerShape(18.dp), icon = { Icon(Icons.Default.Add, null) }, text = { Text("New") })
        }
    }
}

@Composable private fun RecordRow(r: JSONObject, onClick: () -> Unit) {
    val st = r.optString("status")
    Row(Modifier.padding(horizontal = 16.dp).fillMaxWidth().shadow(2.dp, TileShape, spotColor = Brand.Primary.copy(alpha = .08f)).clip(TileShape).background(Color.White)
        .clickable(onClick = onClick).padding(start = 0.dp, end = 14.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.width(4.dp).height(74.dp).background(if (st.isEmpty()) Brand.Border else statusColor(st)))
        Column(Modifier.weight(1f).padding(start = 12.dp, top = 12.dp, bottom = 12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(r.optString("documentNo"), style = MaterialTheme.typography.titleSmall, color = Brand.Ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
            val line = listOf(r.optString("title"), r.optString("sub")).filter { it.isNotBlank() && it != "null" }.joinToString(" · ")
            if (line.isNotEmpty()) Text(line, style = MaterialTheme.typography.bodySmall, color = Brand.Body, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(niceDate(r.optString("date")), style = MaterialTheme.typography.labelSmall, color = Brand.Muted)
        }
        Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (st.isNotEmpty()) Pill(human(st), statusColor(st))
            r.optDouble("amount", Double.NaN).takeIf { !it.isNaN() }?.let { Text(money(it), style = MaterialTheme.typography.titleSmall, color = Brand.Ink) }
        }
    }
}

// =============================================== RECORD DETAIL ===============================================
@Composable private fun RecordScreen(vm: BridgeViewModel, resource: String, id: String, web: (String) -> Unit) {
    val d = vm.recordData
    val loaded = d.optString("id") == id
    var decide by remember { mutableStateOf(false) }
    var showSystem by remember(id) { mutableStateOf(false) }
    val st = d.optString("status")
    Box(Modifier.fillMaxSize()) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 110.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            item {
                CurvedHeader(if (loaded) d.optString("documentNo") else "Loading…", if (loaded) d.optString("register") else null, onBack = { vm.back() },
                    trailing = { GlassIcon(androidx.compose.ui.graphics.vector.rememberVectorPainter(Icons.Default.Refresh), "Refresh") { vm.reloadRecord() } }) {
                    if (loaded) Column(Modifier.padding(top = 10.dp, bottom = 22.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (d.optString("title").isNotBlank()) Text(d.optString("title"), color = Color.White, style = MaterialTheme.typography.titleMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            if (st.isNotEmpty()) Text(human(st), color = Color.White, style = MaterialTheme.typography.labelLarge,
                                modifier = Modifier.clip(CircleShape).background(statusColor(st).copy(alpha = .85f)).padding(horizontal = 12.dp, vertical = 4.dp))
                            if (d.optString("sub").isNotBlank()) Text(d.optString("sub"), color = Color.White.copy(alpha = .75f), style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                        d.optDouble("amount", Double.NaN).takeIf { !it.isNaN() }?.let { Text(money(it), color = Color.White, style = MaterialTheme.typography.headlineSmall) }
                    }
                }
            }
            if (!loaded) item { Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) { Skeleton(Modifier.fillMaxWidth().height(160.dp)); Skeleton(Modifier.fillMaxWidth().height(120.dp)) } }
            else {
                item { Column(Modifier.padding(horizontal = 16.dp).offset(y = (-30).dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    if (vm.error.isNotEmpty()) Banner(vm.error, true)
                    if (vm.notice.isNotEmpty()) Banner(vm.notice, false)
                    d.optJSONObject("approval")?.let { a ->
                        Column(Modifier.fillMaxWidth().shadow(12.dp, CardShape, spotColor = Brand.Amber.copy(alpha = .3f)).clip(CardShape).background(Color.White)
                            .border(1.dp, Brand.Accent.copy(alpha = .5f), CardShape).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Box(Modifier.size(38.dp).clip(RoundedCornerShape(12.dp)).background(Brand.Accent.copy(alpha = .18f)), contentAlignment = Alignment.Center) { Icon(Icons.Default.CheckCircle, null, tint = Brand.Amber) }
                                Spacer(Modifier.width(10.dp))
                                Column(Modifier.weight(1f)) {
                                    Text("Waiting for your decision", style = MaterialTheme.typography.titleSmall, color = Brand.Ink)
                                    Text("${a.optString("stage")} · due ${shortDate(a.optString("dueAt"))}", style = MaterialTheme.typography.bodySmall, color = if (isPast(a.optString("dueAt"))) Brand.Danger else Brand.Body)
                                }
                            }
                            Button({ decide = true }, Modifier.fillMaxWidth().height(48.dp), shape = RoundedCornerShape(14.dp), colors = ButtonDefaults.buttonColors(containerColor = Brand.Primary)) { Text("Review & decide") }
                        }
                    }
                } }
                val main = d.rows("fields").filter { it.optString("group") != "system" }
                if (main.isNotEmpty()) item { SectionCard("Details", modifier = Modifier.padding(horizontal = 16.dp).offset(y = (-30).dp)) { FieldGrid(main) } }
                d.optJSONObject("lines")?.let { ln -> item { SectionCard(ln.optString("title"), modifier = Modifier.padding(horizontal = 16.dp).offset(y = (-30).dp)) { LinesView(ln) } } }
                val tl = d.rows("timeline")
                if (tl.isNotEmpty()) item {
                    SectionCard("Activity", modifier = Modifier.padding(horizontal = 16.dp).offset(y = (-30).dp)) {
                        tl.forEachIndexed { i, e -> Row {
                            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                Box(Modifier.size(12.dp).clip(CircleShape).background(statusColor(e.optString("action").lowercase()).let { if (it == Brand.Primary) Brand.Primary else it }))
                                if (i < tl.lastIndex) Box(Modifier.width(2.dp).height(40.dp).background(Brand.Border))
                            }
                            Spacer(Modifier.width(12.dp))
                            Column(Modifier.weight(1f).padding(bottom = 8.dp)) {
                                Text("${human(e.optString("action"))} · ${e.optString("by")}", style = MaterialTheme.typography.bodyMedium, color = Brand.Ink)
                                if (e.optString("note").isNotBlank()) Text("“${e.optString("note")}”", style = MaterialTheme.typography.bodySmall, color = Brand.Body)
                                Text(niceDate(e.optString("at")), style = MaterialTheme.typography.labelSmall, color = Brand.Muted)
                            }
                        } }
                    }
                }
                val sys = d.rows("fields").filter { it.optString("group") == "system" }
                if (sys.isNotEmpty()) item {
                    SectionCard(modifier = Modifier.padding(horizontal = 16.dp).offset(y = (-30).dp)) {
                        Row(Modifier.fillMaxWidth().clickable { showSystem = !showSystem }, verticalAlignment = Alignment.CenterVertically) {
                            Text("Record info", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                            Icon(if (showSystem) Icons.Default.KeyboardArrowUp else Icons.Default.KeyboardArrowDown, null, tint = Brand.Muted)
                        }
                        if (showSystem) FieldGrid(sys)
                    }
                }
            }
        }
        if (loaded && d.optString("webLink").startsWith("/")) Row(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(Color.White).navigationBarsPadding().padding(horizontal = 16.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            OutlinedButton({ web(d.optString("webLink")) }, Modifier.weight(1f).height(50.dp), shape = RoundedCornerShape(16.dp)) { Icon(Icons.Default.Edit, null, Modifier.size(18.dp)); Spacer(Modifier.width(6.dp)); Text("Open / edit") }
            if (d.optJSONObject("approval") != null) Button({ decide = true }, Modifier.weight(1f).height(50.dp), shape = RoundedCornerShape(16.dp), colors = ButtonDefaults.buttonColors(containerColor = Brand.Success)) { Text("Decide") }
        }
    }
    if (decide) d.optJSONObject("approval")?.let { DecisionSheet(vm, it, { decide = false }, web) }
}

@Composable private fun FieldGrid(fields: List<JSONObject>) {
    fields.chunked(2).forEach { pair -> Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        pair.forEach { f -> Column(Modifier.weight(1f)) {
            Text(f.optString("label"), style = MaterialTheme.typography.labelSmall, color = Brand.Muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
            val v = f.optString("value")
            Text(when (f.optString("kind")) { "money" -> v.toDoubleOrNull()?.let { money(it) } ?: v; "date" -> niceDate(v); else -> v },
                style = MaterialTheme.typography.bodyMedium.copy(fontWeight = if (f.optString("kind") == "money") FontWeight.SemiBold else FontWeight.Normal), color = Brand.Ink, maxLines = 3, overflow = TextOverflow.Ellipsis)
        } }
        if (pair.size == 1) Spacer(Modifier.weight(1f))
    } }
}

@Composable private fun LinesView(ln: JSONObject) {
    val cols = ln.optJSONArray("columns")?.let { a -> (0 until a.length()).map { a.getString(it) } } ?: emptyList()
    val rows = ln.optJSONArray("rows")?.let { a -> (0 until a.length()).map { i -> a.getJSONArray(i).let { r -> (0 until r.length()).map { r.optString(it) } } } } ?: emptyList()
    // first text-like column with content becomes the line title; the rest become compact label/value pairs
    val titleIdx = cols.indices.firstOrNull { i -> rows.any { it.getOrNull(i)?.let { v -> v.isNotBlank() && v.toDoubleOrNull() == null } == true } } ?: 0
    rows.forEachIndexed { n, r ->
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Color(0xFFF7F8FC)).padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${n + 1}", style = MaterialTheme.typography.labelMedium, color = Brand.Primary, modifier = Modifier.clip(RoundedCornerShape(7.dp)).background(Brand.PrimarySoft).padding(horizontal = 7.dp, vertical = 2.dp))
                Spacer(Modifier.width(8.dp)); Text(r.getOrNull(titleIdx).orEmpty(), style = MaterialTheme.typography.titleSmall, color = Brand.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                cols.forEachIndexed { i, c -> val v = r.getOrNull(i).orEmpty()
                    if (i != titleIdx && v.isNotBlank() && !c.equals("Line no", true)) Column { Text(c, style = MaterialTheme.typography.labelSmall, color = Brand.Muted); Text(niceDate(v).ifEmpty { v }.let { if (v.length >= 10 && v[4] == '-') it else v }, style = MaterialTheme.typography.bodySmall, color = Brand.Ink) } }
            }
        }
    }
}
