@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
package com.apicon.bridgelink

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import org.json.JSONObject
import java.time.ZonedDateTime
import java.time.ZoneId

private val PRI = mapOf("urgent" to Brand.Danger, "high" to Brand.Amber, "normal" to Brand.Primary, "low" to Brand.Muted)
private val ST = mapOf("open" to "Open", "in_progress" to "In progress", "done" to "Done · to check", "closed" to "Closed", "cancelled" to "Cancelled")
private fun stColor(s: String) = when (s) { "done" -> Brand.Amber; "closed" -> Brand.Success; "cancelled" -> Brand.Muted; "in_progress" -> Brand.Primary; else -> Color(0xFF7C8BC4) }
private fun JSONObject.can(a: String) = optJSONArray("can")?.let { arr -> (0 until arr.length()).any { arr.getString(it) == a } } == true

@Composable fun TasksScreen(vm: BridgeViewModel) {
    val d = vm.tasks
    val counts = d.optJSONObject("counts") ?: JSONObject()
    var assign by remember { mutableStateOf(false) }
    Box(Modifier.fillMaxSize()) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 150.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item {
                CurvedHeader("Work tasks", "${counts.optInt("active")} active · ${counts.optInt("overdue")} overdue · ${counts.optInt("done")} to check", onBack = { vm.open("home") }) {
                    Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        (listOf("mine" to "My tasks") + if (d.optBoolean("canAssign")) listOf("assigned" to "Assigned by me") else emptyList()).forEach { (k, l) ->
                            val on = vm.taskBox == k
                            Text(l, color = if (on) Brand.Ink else Color.White, style = MaterialTheme.typography.labelLarge,
                                modifier = Modifier.clip(CircleShape).background(if (on) Color.White else Color.White.copy(alpha = .14f)).clickable { vm.loadTasks(box = k) }.padding(horizontal = 16.dp, vertical = 8.dp))
                        }
                    }
                }
            }
            item {
                Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("active" to "Active", "done" to "To check", "closed" to "Closed").forEach { (k, l) ->
                        FilterChip(vm.taskStatus == k, { vm.loadTasks(status = k) }, { Text(l) }, shape = CircleShape) }
                }
            }
            item { Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (vm.error.isNotEmpty()) Banner(vm.error, true); if (vm.notice.isNotEmpty()) Banner(vm.notice, false) } }
            val items = d.rows("items")
            if (d.length() == 0) item { Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) { repeat(3) { Skeleton(Modifier.fillMaxWidth().height(84.dp)) } } }
            else if (items.isEmpty()) item { Box(Modifier.padding(horizontal = 16.dp)) { SectionCard { EmptyState(if (vm.taskBox == "mine") "No work assigned to you" else "Nothing here", if (d.optBoolean("canAssign")) "Tap + to assign work" else null) } } }
            items(items, key = { it.optString("id") }) { t -> TaskCard(vm, t) }
        }
        if (d.optBoolean("canAssign")) ExtendedFloatingActionButton(onClick = { vm.loadPeople(); assign = true }, modifier = Modifier.align(Alignment.BottomEnd).navigationBarsPadding().padding(end = 16.dp, bottom = 100.dp).testTag("assignTask"),
            containerColor = Brand.Primary, contentColor = Color.White, shape = RoundedCornerShape(18.dp), icon = { Icon(Icons.Default.Add, null) }, text = { Text("Assign") })
    }
    if (assign) AssignSheet(vm) { assign = false }
    vm.taskDetail?.let { TaskSheet(vm, it) }
}

@Composable private fun TaskCard(vm: BridgeViewModel, t: JSONObject) {
    val late = t.optBoolean("overdue"); val st = t.optString("status")
    val other = if (vm.taskBox == "mine") "from ${t.optJSONObject("assignedBy")?.optString("name")}" else "to ${t.optJSONObject("assignee")?.optString("name")}"
    Row(Modifier.padding(horizontal = 16.dp).fillMaxWidth().shadow(2.dp, TileShape, spotColor = Brand.Primary.copy(alpha = .08f)).clip(TileShape).background(Color.White)
        .clickable { vm.openTask(t.optString("id")) }, verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.width(5.dp).height(92.dp).background(PRI[t.optString("priority")] ?: Brand.Primary))
        Column(Modifier.weight(1f).padding(12.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(t.optString("title"), style = MaterialTheme.typography.titleSmall, color = Brand.Ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text("${t.optString("documentNo")} · $other", style = MaterialTheme.typography.bodySmall, color = Brand.Body, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text((if (late) "Overdue · " else "Due ") + shortDate(t.optString("dueAt")), style = MaterialTheme.typography.labelSmall, color = if (late) Brand.Danger else Brand.Muted)
                Pill(ST[st] ?: human(st), stColor(st))
            }
        }
        // one-tap next step right on the card
        val next = when { t.can("start") -> "start" to "Start"; t.can("done") -> "done" to "Done"; t.can("close") -> "close" to "Close"; else -> null }
        next?.let { (a, l) -> Button({ vm.taskAct(t, a) }, Modifier.padding(end = 12.dp).height(38.dp), enabled = !vm.busy, shape = RoundedCornerShape(12.dp), contentPadding = PaddingValues(horizontal = 14.dp),
            colors = ButtonDefaults.buttonColors(containerColor = if (a == "start") Brand.PrimarySoft else Brand.Success, contentColor = if (a == "start") Brand.Primary else Color.White)) { Text(l) } }
    }
}

@Composable private fun TaskSheet(vm: BridgeViewModel, t: JSONObject) {
    var note by remember(t.optString("id"), t.optInt("version")) { mutableStateOf("") }
    ModalBottomSheet({ vm.closeTask() }, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = Color.White, shape = RoundedCornerShape(topStart = 30.dp, topEnd = 30.dp)) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 22.dp).padding(bottom = 28.dp).navigationBarsPadding().imePadding(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) { Text(t.optString("documentNo"), style = MaterialTheme.typography.labelLarge, color = Brand.Body, modifier = Modifier.weight(1f)); Pill(ST[t.optString("status")] ?: "", stColor(t.optString("status"))) }
            Text(t.optString("title"), style = MaterialTheme.typography.titleLarge, color = Brand.Ink)
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Fact("Assigned to", t.optJSONObject("assignee")?.optString("name") ?: "", Modifier.weight(1f))
                Fact("From", t.optJSONObject("assignedBy")?.optString("name") ?: "", Modifier.weight(1f))
            }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Fact("Due", shortDate(t.optString("dueAt")) + if (t.optBoolean("overdue")) " · overdue" else "", Modifier.weight(1f), if (t.optBoolean("overdue")) Brand.Danger else Brand.Ink)
                Fact("Priority", human(t.optString("priority")), Modifier.weight(1f), PRI[t.optString("priority")] ?: Brand.Ink)
            }
            if (t.optString("description").isNotBlank()) Text(t.optString("description"), style = MaterialTheme.typography.bodyMedium, color = Brand.Body)
            if (vm.error.isNotEmpty()) Banner(vm.error, true)
            if (t.optJSONArray("can")?.length() ?: 0 > 0) {
                OutlinedTextField(note, { note = it }, label = { Text(if (t.can("done")) "Note (optional)" else "Note") }, shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth(), minLines = 2)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (t.can("start")) OutlinedButton({ vm.taskAct(t, "start", note) }, enabled = !vm.busy, shape = RoundedCornerShape(14.dp)) { Text("Start") }
                    if (t.can("done")) Button({ vm.taskAct(t, "done", note) }, enabled = !vm.busy, shape = RoundedCornerShape(14.dp), colors = ButtonDefaults.buttonColors(containerColor = Brand.Success)) { Text("Mark done") }
                    if (t.can("close")) Button({ vm.taskAct(t, "close", note) }, enabled = !vm.busy, shape = RoundedCornerShape(14.dp), colors = ButtonDefaults.buttonColors(containerColor = Brand.Success)) { Text("Checked — close") }
                    if (t.can("reopen")) OutlinedButton({ vm.taskAct(t, "reopen", note) }, enabled = !vm.busy && note.isNotBlank(), shape = RoundedCornerShape(14.dp)) { Text("Reopen") }
                    if (t.can("comment")) OutlinedButton({ vm.taskAct(t, "comment", note) }, enabled = !vm.busy && note.isNotBlank(), shape = RoundedCornerShape(14.dp)) { Text("Comment") }
                    if (t.can("cancel")) TextButton({ vm.taskAct(t, "cancel", note) }, enabled = !vm.busy && note.isNotBlank()) { Text("Cancel task", color = Brand.Danger) }
                }
            }
            Text("Activity", style = MaterialTheme.typography.titleSmall)
            t.rows("updates").reversed().forEach { u -> Row(verticalAlignment = Alignment.Top) {
                Box(Modifier.padding(top = 6.dp).size(9.dp).clip(CircleShape).background(if (u.optString("kind") == "closed") Brand.Success else Brand.Primary)); Spacer(Modifier.width(10.dp))
                Column { Text("${human(u.optString("kind"))} · ${u.optString("by")}", style = MaterialTheme.typography.bodyMedium); if (u.optString("note").isNotBlank()) Text("“${u.optString("note")}”", style = MaterialTheme.typography.bodySmall, color = Brand.Body)
                    Text(shortDate(u.optString("at")), style = MaterialTheme.typography.labelSmall, color = Brand.Muted) }
            } }
        }
    }
}

@Composable private fun Fact(k: String, v: String, modifier: Modifier, color: Color = Brand.Ink) {
    Column(modifier.clip(RoundedCornerShape(12.dp)).background(Color(0xFFF7F8FC)).padding(10.dp)) {
        Text(k, style = MaterialTheme.typography.labelSmall, color = Brand.Muted); Text(v, style = MaterialTheme.typography.bodyMedium, color = color, maxLines = 2, overflow = TextOverflow.Ellipsis)
    }
}

/** Assign in three taps: what, who (recent first), when (Tomorrow 6 PM by default). */
@Composable private fun AssignSheet(vm: BridgeViewModel, close: () -> Unit) {
    var title by remember { mutableStateOf("") }
    var who by remember { mutableStateOf<JSONObject?>(null) }
    var q by remember { mutableStateOf("") }
    var whenKey by remember { mutableStateOf("tomorrow") }
    var pri by remember { mutableStateOf("normal") }
    LaunchedEffect(q) { delay(300); vm.loadPeople(q) }
    val ist = ZoneId.of("Asia/Kolkata")
    fun dueIso(): String? { val n = ZonedDateTime.now(ist); return when (whenKey) {
        "today" -> n.withHour(18).withMinute(0).withSecond(0).withNano(0).toOffsetDateTime().toString()
        "week" -> n.plusDays((7 - n.dayOfWeek.value).toLong().coerceAtLeast(1)).withHour(18).withMinute(0).withSecond(0).withNano(0).toOffsetDateTime().toString()
        else -> null } }  // null → server default: tomorrow 6 PM
    ModalBottomSheet(close, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = Color.White, shape = RoundedCornerShape(topStart = 30.dp, topEnd = 30.dp)) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 22.dp).padding(bottom = 28.dp).navigationBarsPadding().imePadding(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("Assign task", style = MaterialTheme.typography.titleLarge)
            OutlinedTextField(title, { title = it.take(200) }, label = { Text("What needs to be done") }, shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().testTag("taskTitle"), minLines = 2)
            Text("Assign to", style = MaterialTheme.typography.labelLarge, color = Brand.Body)
            if (who != null) Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Brand.PrimarySoft).padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(who!!.optString("name"), style = MaterialTheme.typography.titleSmall, color = Brand.Primary, modifier = Modifier.weight(1f)); TextButton({ who = null }) { Text("Change") } }
            else {
                OutlinedTextField(q, { q = it }, placeholder = { Text("Search a person") }, leadingIcon = { Icon(Icons.Default.Search, null) }, singleLine = true, shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth())
                vm.people.take(6).forEach { p -> Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).clickable { who = p }.padding(vertical = 8.dp, horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(34.dp).clip(CircleShape).background(Brand.PrimarySoft), contentAlignment = Alignment.Center) { Text(p.optString("name").split(" ").mapNotNull { it.firstOrNull()?.uppercase() }.take(2).joinToString(""), color = Brand.Primary, style = MaterialTheme.typography.labelMedium) }
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) { Text(p.optString("name") + if (p.optBoolean("self")) " (me)" else "", style = MaterialTheme.typography.bodyMedium); Text(p.optString("jobTitle").ifEmpty { p.optString("role") } + if (p.optBoolean("recent")) " · recent" else "", style = MaterialTheme.typography.labelSmall, color = Brand.Muted) }
                } }
            }
            Text("Due", style = MaterialTheme.typography.labelLarge, color = Brand.Body)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { listOf("today" to "Today 6 PM", "tomorrow" to "Tomorrow 6 PM", "week" to "This week").forEach { (k, l) -> FilterChip(whenKey == k, { whenKey = k }, { Text(l) }, shape = CircleShape) } }
            Text("Priority", style = MaterialTheme.typography.labelLarge, color = Brand.Body)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { listOf("normal", "high", "urgent", "low").forEach { k -> FilterChip(pri == k, { pri = k }, { Text(human(k)) }, shape = CircleShape) } }
            if (vm.error.isNotEmpty()) Banner(vm.error, true)
            Button({ who?.let { vm.assignTask(title.trim(), it.optString("id"), dueIso(), pri, close) } }, Modifier.fillMaxWidth().height(52.dp).testTag("assignSend"), enabled = !vm.busy && title.isNotBlank() && who != null,
                shape = RoundedCornerShape(16.dp)) { Icon(Icons.Default.Send, null); Spacer(Modifier.width(8.dp)); Text("Assign") }
        }
    }
}
