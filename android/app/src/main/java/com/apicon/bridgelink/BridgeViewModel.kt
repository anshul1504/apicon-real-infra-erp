package com.apicon.bridgelink

import android.app.Application
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.UUID

fun json(vararg fields: Pair<String, Any?>) = JSONObject().apply { fields.forEach { put(it.first, it.second) } }
fun JSONObject.rows(key: String): List<JSONObject> = optJSONArray(key)?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } } ?: emptyList()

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

    init { if (vault.read().optString("access").isNotEmpty()) run { loadHome() } }
    private fun run(block: suspend () -> Unit) {
        if (busy) return
        viewModelScope.launch {
            busy = true; error = ""; notice = ""
            try { block() } catch (e: ApiFailure) {
                error = e.message ?: "Request failed"
                if (e.status == 401 && signedIn) { vault.clear(); signedIn = false; me = JSONObject(); contexts = emptyList(); selected = null; approvals = emptyList(); actions = emptyList(); page = "login" }
            } catch (_: java.io.IOException) { error = "Cannot connect. Check your internet connection and try again." }
            catch (_: Exception) { error = "Unable to complete this action. Please try again." }
            finally { busy = false }
        }
    }
    fun navigate(target: String) { page = target; error = ""; notice = "" }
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
        me = profile; contexts = permitted; selected = permitted.firstOrNull(); signedIn = true; page = "home"
        val resume = pendingQr
        if (resume != null && System.currentTimeMillis() - pendingAt < 600_000) {
            pendingQr = null
            resolveQr(resume)
        }
    }
    fun refreshHome() = run { loadHome() }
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
        finally { vault.clear(); signedIn = false; me = JSONObject(); contexts = emptyList(); selected = null; approvals = emptyList(); actions = emptyList(); challenge = JSONObject(); pendingQr = null; page = "login" }
    }
}
