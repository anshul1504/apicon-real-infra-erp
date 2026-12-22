package com.apicon.bridgelink

import android.app.Application
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.async
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

fun json(vararg fields: Pair<String, Any?>) = JSONObject().apply { fields.forEach { put(it.first, it.second) } }
fun JSONObject.rows(key: String): List<JSONObject> = optJSONArray(key)?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } } ?: emptyList()

data class ChatOpt(val label: String, val ask: String? = null, val go: String? = null, val tab: String? = null, val next: String? = null, val mod: String? = null)
/** local = guided-menu turn shown on the phone only; never sent to the assistant API. */
data class ChatMsg(val role: String, val text: String, val options: List<ChatOpt> = emptyList(), val local: Boolean = false, val failed: Boolean = false, val provider: String = "")
data class SiteChoice(val entityId: String, val projectId: String, val siteId: String, val label: String)
class BridgeViewModel(app: Application) : AndroidViewModel(app) {
    private val vault = SessionVault(app)
    private val api = ErpApi(vault)
    private val prefs = app.getSharedPreferences("device", 0)
    private val deviceId = prefs.getString("id", null) ?: UUID.randomUUID().toString().also { prefs.edit().putString("id", it).apply() }
    var signedIn by mutableStateOf(false); private set
    var busy by mutableStateOf(false); private set
    var error by mutableStateOf(""); private set
    var notice by mutableStateOf(""); private set
    var page by mutableStateOf("login"); private set
    var me by mutableStateOf(JSONObject()); private set
    var challenge by mutableStateOf(JSONObject()); private set
    var contexts by mutableStateOf(emptyList<SiteChoice>()); private set
    var selected by mutableStateOf<SiteChoice?>(null); private set
    var actions by mutableStateOf(emptyList<JSONObject>()); private set
    var approvals by mutableStateOf(emptyList<JSONObject>()); private set
    var qr by mutableStateOf(""); private set
    private var pendingQr: String? = null
    private var pendingAt = 0L
    var resendAt by mutableLongStateOf(0L); private set
    // ---- app shell (signed in) ----
    var tab by mutableStateOf("home"); private set
    var dashboard by mutableStateOf(JSONObject()); private set
    /** Unread counts for the Workspace tiles (Team Chat, Mail). */
    var badges by mutableStateOf(mapOf<String, Int>()); private set
    var notifications by mutableStateOf(JSONObject()); private set
    var notifyTab by mutableStateOf("all"); private set
    var results by mutableStateOf(emptyList<JSONObject>()); private set
    var searched by mutableStateOf(""); private set
    var notifyPrefs by mutableStateOf(JSONObject()); private set
    var history by mutableStateOf(emptyList<JSONObject>()); private set
    var historyKind by mutableStateOf("waiting"); private set
    var loadingTab by mutableStateOf(false); private set
    // ---- work tasks (assign → start → done → check & close) ----
    var tasks by mutableStateOf(JSONObject()); private set
    var taskBox by mutableStateOf("mine"); private set
    var taskStatus by mutableStateOf("active"); private set
    var taskDetail by mutableStateOf<JSONObject?>(null); private set
    var people by mutableStateOf(emptyList<JSONObject>()); private set
    fun loadTasks(box: String = taskBox, status: String = taskStatus) { taskBox = box; taskStatus = status; quiet { tasks = api.call("work-tasks?box=$box&status=$status") } }
    fun openTask(id: String) = quiet { taskDetail = api.call("work-tasks/$id") }
    fun closeTask() { taskDetail = null }
    fun loadPeople(q: String = "") = quiet { people = api.call("work-tasks/people?q=" + java.net.URLEncoder.encode(q, "UTF-8")).rows("items") }
    fun taskAct(t: JSONObject, action: String, note: String = "", assigneeId: String? = null) = run {
        val body = json("action" to action, "expectedVersion" to t.optInt("version"), "note" to note)
        if (assigneeId != null) body.put("assigneeId", assigneeId)
        taskDetail = api.send("POST", "work-tasks/${t.optString("id")}/act", body)
        notice = when (action) { "start" -> "Started"; "done" -> "Marked done — your manager will check"; "close" -> "Checked & closed"; "reopen" -> "Reopened"; "comment" -> "Comment added"; else -> "Updated" }
        tasks = api.call("work-tasks?box=$taskBox&status=$taskStatus")
    }
    fun assignTask(title: String, assigneeId: String, dueAt: String?, priority: String, done: () -> Unit) = run {
        val body = json("title" to title, "assigneeId" to assigneeId, "priority" to priority)
        if (dueAt != null) body.put("dueAt", dueAt)
        val t = api.send("POST", "work-tasks", body)
        notice = "Assigned ${t.optString("documentNo")} to ${t.optJSONObject("assignee")?.optString("name")}"
        taskBox = "assigned"; tasks = api.call("work-tasks?box=assigned&status=active"); done()
    }
    // ---- native ERP registers (every module) ----
    var modules by mutableStateOf(emptyList<JSONObject>()); private set
    /** Navigation stack inside the Modules tab: "register:<resource>" / "record:<resource>:<id>". */
    var stack by mutableStateOf(emptyList<String>()); private set
    var regData by mutableStateOf(JSONObject()); private set
    var regItems by mutableStateOf(emptyList<JSONObject>()); private set
    var regQuery by mutableStateOf(""); private set
    var regStatus by mutableStateOf(""); private set
    var regLoading by mutableStateOf(false); private set
    var recordData by mutableStateOf(JSONObject()); private set
    fun loadModules() = quiet { modules = api.call("mobile/modules" + (selected?.let { "?entity=${it.entityId}" } ?: "")).rows("items") }
    /** Opens a record natively (from Approvals, Search, Ask Span …) inside the Modules tab. */
    fun openNative(resource: String, id: String) {
        tab = "modules"; error = ""; notice = ""; if (modules.isEmpty()) loadModules()
        stack = emptyList(); openRecord(resource, id)
    }
    fun pushModule(key: String) { stack = stack + "module:$key" }
    fun openRegister(resource: String) { stack = stack + "register:$resource"; regQuery = ""; regStatus = ""; regItems = emptyList(); regData = JSONObject(); fetchRegister(resource, true) }
    fun registerFilter(resource: String, q: String? = null, status: String? = null) { q?.let { regQuery = it }; status?.let { regStatus = it }; fetchRegister(resource, true) }
    fun moreRegister(resource: String) { if (!regLoading && regData.optString("nextCursor").let { it.isNotEmpty() && it != "null" }) fetchRegister(resource, false) }
    private fun fetchRegister(resource: String, reset: Boolean) {
        regLoading = true
        quiet {
            try {
                val cur = if (reset) "" else "&cursor=" + regData.optString("nextCursor")
                val d = api.call("mobile/registers/$resource?limit=30$cur&q=" + java.net.URLEncoder.encode(regQuery, "UTF-8") + "&status=" + regStatus +
                    (selected?.let { "&entity=${it.entityId}" } ?: ""))
                regItems = if (reset) d.rows("items") else regItems + d.rows("items"); regData = d
            } finally { regLoading = false }
        }
    }
    fun openRecord(resource: String, id: String) { stack = stack + "record:$resource:$id"; recordData = JSONObject(); quiet { recordData = api.call("mobile/records/$resource/$id") } }
    fun reloadRecord() { stack.lastOrNull()?.takeIf { it.startsWith("record:") }?.split(":")?.let { (_, r, i) -> quiet { recordData = api.call("mobile/records/$r/$i") } } }
    fun back(): Boolean {
        if (stack.isEmpty()) return false
        stack = stack.dropLast(1)
        stack.lastOrNull()?.let { top -> if (top.startsWith("register:")) fetchRegister(top.removePrefix("register:"), true) }
        return true
    }
    // ---- in-app ERP viewer (web routes open inside the app, never in an external browser) ----
    var webPath by mutableStateOf<String?>(null); private set
    var webSession by mutableStateOf(JSONObject()); private set
    /** Opens an ERP route in the in-app viewer with a freshly validated session (refreshes the access token if needed). */
    fun openInApp(path: String) {
        if (LinkPolicy.webRoute(path, BuildConfig.WEB_BASE) == null) return
        quiet {
            api.call("me")  // forces a token refresh when the access token has expired
            val v = vault.read()
            webSession = json("access" to v.optString("access"), "entity" to (selected?.entityId ?: ""), "project" to (selected?.projectId ?: ""), "site" to (selected?.siteId ?: ""))
            webPath = path
        }
    }
    fun closeWeb() { webPath = null }
    // ---- Ask Span (assistant) ----
    var chat by mutableStateOf(emptyList<ChatMsg>()); private set
    var chatBusy by mutableStateOf(false); private set
    var aiOn by mutableStateOf<Boolean?>(null); private set

    // ---- MB-ADMIN: server-driven app control (Settings → Mobile app on the web) ----
    var cfg by mutableStateOf(JSONObject()); private set
    /** Full-screen block: update | maintenance | access. Null = app usable. */
    var gate by mutableStateOf<Pair<String, String>?>(null); private set
    fun feature(k: String) = cfg.optJSONObject("features")?.optBoolean(k, true) ?: true
    private fun applyCfg(c: JSONObject) {
        cfg = c
        gate = when {
            c.optBoolean("updateRequired") -> "update" to c.optString("updateMessage").ifBlank { "A newer version of BridgeLink is required. Please update to continue." }
            c.optBoolean("maintenance") && !c.optBoolean("maintenanceBypass") && signedIn -> "maintenance" to c.optString("maintenanceMessage").ifBlank { "The app is under maintenance. Please try again later." }
            signedIn && c.has("appAccess") && !c.optBoolean("appAccess", true) -> "access" to "Your role cannot use the mobile app. Please use the web ERP."
            else -> null
        }
    }
    fun retryGate() { gate = null; loadConfig(); if (signedIn) quiet { loadDashboard() } }
    fun loadConfig() { viewModelScope.launch { try { applyCfg(api.call("mobile/config", authenticated = vault.read().optString("access").isNotEmpty())) } catch (e: ApiFailure) { gateFrom(e) } catch (_: Exception) {} } }
    /** The server refused the call because of an admin app rule — show the block screen instead of a raw error. */
    private fun gateFrom(e: ApiFailure): Boolean {
        val kind = when (e.code) { "APP_UPDATE_REQUIRED" -> "update"; "APP_MAINTENANCE" -> "maintenance"; "APP_ACCESS_OFF" -> "access"; else -> return false }
        if (kind == "maintenance" && !signedIn) return false  // sign-in screen shows the message as an error
        gate = kind to (e.message ?: ""); return true
    }

    init { loadConfig(); if (vault.read().optString("access").isNotEmpty()) run { loadHome() } }
    private fun run(block: suspend () -> Unit) {
        if (busy) return
        viewModelScope.launch {
            busy = true; error = ""; notice = ""
            try { block() } catch (e: ApiFailure) {
                if (gateFrom(e)) return@launch
                val expired = e.status == 401 && vault.read().optString("access").isNotEmpty()
                error = if (expired) "Your session has ended. Please sign in again." else (e.message ?: "Request failed")
                if (expired) { vault.clear(); signedIn = false; me = JSONObject(); contexts = emptyList(); selected = null; approvals = emptyList(); actions = emptyList(); page = "login" }
            } catch (_: java.io.IOException) { error = "Cannot connect. Check your internet connection and try again." }
            catch (_: Exception) { error = "Unable to complete this action. Please try again." }
            finally { busy = false }
        }
    }
    fun navigate(target: String) { page = target; error = ""; notice = "" }
    fun clearMessages() { error = ""; notice = "" }
    fun select(site: SiteChoice) { selected = site }
    private fun setChallenge(data: JSONObject, purpose: String) {
        challenge = data; resendAt = System.currentTimeMillis() + data.optLong("resendIn", 60) * 1000
        page = if (purpose == "reset") "reset" else "verify"
    }
    fun login(email: String, password: String, emailOnly: Boolean) = run {
        val data = api.call(if (emailOnly) "auth/otp/request" else "auth/login", json("email" to email.trim(), "password" to password, "deviceId" to deviceId), false)
        if (data.has("access")) finishLogin(data) else setChallenge(data, "login")
    }
    fun verify(code: String) = run {
        finishLogin(api.call("auth/otp/verify", json("challengeId" to challenge.getString("challengeId"), "code" to code, "deviceId" to deviceId), false))
    }
    fun resend() = run {
        if (System.currentTimeMillis() < resendAt) { notice = "Please wait before requesting another code."; return@run }
        val target = page
        setChallenge(api.call("auth/otp/resend", json("challengeId" to challenge.getString("challengeId")), false), if (target == "reset") "reset" else "login")
        notice = "A new code has been requested. Check your email."
    }
    fun forgot(email: String) = run { setChallenge(api.call("auth/password/forgot", json("email" to email.trim()), false), "reset") }
    fun reset(code: String, password: String) = run {
        api.call("auth/password/reset", json("challengeId" to challenge.getString("challengeId"), "code" to code, "newPassword" to password), false)
        challenge = JSONObject(); page = "login"; notice = "Password updated. Sign in with your new password."
    }
    private suspend fun finishLogin(data: JSONObject) { vault.write(data); challenge = JSONObject(); loadHome() }
    private fun choices(data: List<JSONObject>) = data.flatMap { e -> e.rows("projects").flatMap { p -> p.rows("sites").map { s ->
        SiteChoice(e.getString("id"), p.getString("id"), s.getString("id"), "${e.getString("code")} · ${p.getString("name")} / ${s.getString("name")}")
    } } }
    private suspend fun loadHome() {
        val profile = api.call("me")
        val permitted = choices(api.call("contexts").rows("items"))
        me = profile; contexts = permitted; selected = selected?.let { c -> permitted.find { it.siteId == c.siteId } } ?: permitted.firstOrNull(); signedIn = true; page = "home"
        loadConfig()
        quiet { loadDashboard() }  // the shell opens at once; tiles fill in as data arrives
        val resume = pendingQr
        if (resume != null && System.currentTimeMillis() - pendingAt < 600_000) {
            pendingQr = null
            resolveQr(resume)
        }
    }
    fun refreshHome() = run { loadHome() }

    // ---- dashboard / approvals / notifications / search / settings ----
    private fun ctxQuery(): String = selected?.let { "?entity=${it.entityId}&project=${it.projectId}" } ?: ""
    private suspend fun loadDashboard() = kotlinx.coroutines.coroutineScope {
        val d = async { api.call("dashboard/role" + ctxQuery()) }
        val a = async { api.call("me/approvals").rows("items") }
        val n = async { api.call("notifications?tab=$notifyTab&limit=40") }
        val chatN = async { runCatching { api.call("chat/unread").optInt("total") }.getOrDefault(0) }
        val mailN = async { runCatching { api.call("mail/unread").optInt("total") }.getOrDefault(0) }
        approvals = a.await(); notifications = n.await(); dashboard = d.await()
        badges = mapOf("chat" to chatN.await(), "mail" to mailN.await())
    }
    fun open(target: String) {
        tab = target; error = ""; notice = ""
        when (target) {
            "home" -> { loadConfig(); quiet { loadDashboard() } }
            "approvals" -> quiet { approvals = api.call("me/approvals").rows("items"); if (historyKind != "waiting") history = api.call("me/approvals/history?kind=$historyKind").rows("items") }
            "alerts" -> quiet { notifications = api.call("notifications?tab=$notifyTab&limit=40") }
            "profile" -> quiet { notifyPrefs = api.call("notifications/preferences") }
            "modules" -> { stack = emptyList(); if (modules.isEmpty()) loadModules() }
            "tasks" -> loadTasks()
            "span" -> if (aiOn == null) quiet { aiOn = api.call("assistant/status").optBoolean("ai") }
        }
    }
    /** Background refresh: keeps the current screen, shows a slim progress bar, never blocks taps. */
    private fun quiet(block: suspend () -> Unit) {
        viewModelScope.launch {
            loadingTab = true
            try { block() } catch (e: ApiFailure) { if (!gateFrom(e)) { error = e.message ?: "Request failed"; if (e.status == 401) logout() } }
            catch (_: java.io.IOException) { error = "You are offline. Showing the last loaded data." }
            catch (_: Exception) { error = "Could not refresh. Pull to try again." }
            finally { loadingTab = false }
        }
    }
    fun pickContext(site: SiteChoice) { selected = site; quiet { loadDashboard() } }
    fun approvalsKind(kind: String) { historyKind = kind; quiet { if (kind != "waiting") history = api.call("me/approvals/history?kind=$kind").rows("items") } }
    /** MB-02: decide on the phone through the record's own transitions API (same RBAC, version check, domain effects as the web). */
    fun decide(task: JSONObject, action: String, note: String, done: () -> Unit) = run {
        val path = task.optString("decideApi").takeIf { it.isNotEmpty() && it != "null" }
        if (path == null) { error = "Open this document in the ERP to decide."; return@run }
        try {
            api.send("POST", path, json("action" to action, "expectedVersion" to task.optInt("version"), "note" to note))
            notice = "${task.optString("documentNo")} — ${if (action == "approve") "approved" else if (action == "return") "returned" else "rejected"}"
            done()
        } catch (e: ApiFailure) {
            if (e.conflict) { notice = "This document changed since you opened it. The list is refreshed — review it again."; done() } else throw e
        } finally { approvals = api.call("me/approvals").rows("items"); if (stack.lastOrNull()?.startsWith("record:") == true) reloadRecord() }
    }
    fun alertsTab(t: String) { notifyTab = t; quiet { notifications = api.call("notifications?tab=$t&limit=40") } }
    fun markRead(id: String?) = quiet {
        api.send("POST", "notifications/read", if (id == null) json("all" to true) else JSONObject().put("ids", org.json.JSONArray().put(id)))
        notifications = api.call("notifications?tab=$notifyTab&limit=40")
    }
    fun search(q: String) {
        val text = q.trim(); searched = text
        if (text.length < 2) { results = emptyList(); return }
        quiet { results = api.call("search?q=" + java.net.URLEncoder.encode(text, "UTF-8") + (selected?.let { "&entity=${it.entityId}" } ?: "")).rows("items") }
    }
    fun savePrefs(changes: Map<String, Any?>) = quiet {
        val body = JSONObject()
        listOf("emailEnabled", "emailApprovals", "emailReminders", "emailAlerts", "emailDigest", "reminderEveryHours", "digestTime", "digestDays", "quietStart", "quietEnd")
            .forEach { k -> body.put(k, if (changes.containsKey(k)) (changes[k] ?: JSONObject.NULL) else notifyPrefs.opt(k) ?: JSONObject.NULL) }
        notifyPrefs = api.send("PUT", "notifications/preferences", body)
        notice = "Settings saved"
    }
    /** Ask Span: same /assistant/chat contract as the web (role-scoped tools, audit, rate limit). */
    fun ask(text: String) {
        val q = text.trim()
        if (q.isEmpty() || chatBusy) return
        chat = chat + ChatMsg("user", q)
        chatBusy = true
        viewModelScope.launch {
            try {
                val msgs = org.json.JSONArray()
                chat.filter { !it.local && !it.failed }.takeLast(20).dropWhile { it.role != "user" }
                    .forEach { msgs.put(json("role" to it.role, "content" to it.text.take(4000))) }
                val out = api.call("assistant/chat", json("messages" to msgs, "where" to "android/${selected?.label ?: ""}".take(200)))
                chat = chat + ChatMsg("assistant", out.optString("reply"), provider = out.optString("provider"))
            } catch (e: ApiFailure) {
                chat = chat + ChatMsg("assistant", if (e.status == 429) "Too many questions in a short time. Please wait a few minutes." else (e.message ?: "Span could not answer right now."), failed = true)
                if (e.status == 401) logout()
            } catch (_: java.io.IOException) { chat = chat + ChatMsg("assistant", "You are offline. Connect and ask again.", failed = true) }
            catch (_: Exception) { chat = chat + ChatMsg("assistant", "Span could not answer right now. Try again.", failed = true) }
            finally { chatBusy = false }
        }
    }
    fun guided(userLabel: String?, reply: ChatMsg) { chat = chat + listOfNotNull(userLabel?.let { ChatMsg("user", it, local = true) }) + reply }
    fun newChat() { chat = emptyList() }
    fun retryLast() {
        val i = chat.indexOfLast { it.role == "user" && !it.local }
        if (i < 0 || chatBusy) return
        val q = chat[i].text; chat = chat.take(i); ask(q)
    }
    fun openQr(raw: String) {
        val safeCode = LinkPolicy.qrCode(raw, BuildConfig.WEB_BASE)
        if (safeCode == null) { error = "Use a BridgeLink QR from this server, or enter its printed code."; return }
        if (busy) { pendingQr = safeCode; pendingAt = System.currentTimeMillis(); return }
        run { openQrNow(safeCode) }
    }
    private suspend fun openQrNow(raw: String) {
        val code = LinkPolicy.qrCode(raw, BuildConfig.WEB_BASE)
        if (code == null) { error = "Use a BridgeLink QR from this server, or enter its printed code."; return }
        val landing = api.call("qr/$code", authenticated = false)
        if (!landing.optBoolean("valid")) { error = landing.optString("message", "QR code is not active."); return }
        if (!signedIn) { pendingQr = code; pendingAt = System.currentTimeMillis(); page = "login"; notice = "Sign in to continue with your scanned QR." }
        else resolveQr(code)
    }
    private suspend fun resolveQr(code: String) {
        val result = api.call("qr/$code/actions")
        val permitted = choices(result.rows("contexts"))
        contexts = permitted
        selected = permitted.find { it.siteId == selected?.siteId } ?: permitted.firstOrNull()
        qr = code; actions = result.rows("actions"); page = "actions"
    }
    fun inbox() = run { approvals = api.call("me/approvals").rows("items"); page = "inbox" }
    fun logout() = run {
        val refresh = vault.read().optString("refresh")
        // Always discard local credentials, even if the server is unavailable.
        try { if (refresh.isNotEmpty()) api.call("auth/logout", json("refresh" to refresh), false) }
        finally { vault.clear(); signedIn = false; me = JSONObject(); contexts = emptyList(); selected = null; approvals = emptyList(); actions = emptyList(); challenge = JSONObject(); pendingQr = null; page = "login"; gate = null; tab = "home"; dashboard = JSONObject(); notifications = JSONObject(); results = emptyList(); history = emptyList(); chat = emptyList(); aiOn = null; webPath = null; webSession = JSONObject(); modules = emptyList(); stack = emptyList(); tasks = JSONObject(); taskDetail = null; people = emptyList() }
    }
}
