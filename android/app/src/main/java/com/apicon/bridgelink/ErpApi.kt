package com.apicon.bridgelink

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.UUID
import java.util.concurrent.TimeUnit

class ApiFailure(val status: Int, val code: String, message: String) : Exception(message) {
    /** 409: the record changed on the server (stale version) — the screen must refresh, never retry blindly. */
    val conflict get() = status == 409
}

class ErpApi(private val vault: SessionVault) {
    private val client = OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS).readTimeout(75, TimeUnit.SECONDS)
        .followRedirects(false).followSslRedirects(false).build()

    /** POST when a body is given (legacy signature used by sign-in). */
    suspend fun call(path: String, body: JSONObject? = null, authenticated: Boolean = true): JSONObject =
        send(if (body == null) "GET" else "POST", path, body, authenticated)

    /** Any verb. Writes carry an Idempotency-Key so a retried tap can never apply twice. */
    suspend fun send(method: String, path: String, body: JSONObject? = null, authenticated: Boolean = true,
                     idempotencyKey: String? = if (method == "GET") null else UUID.randomUUID().toString()): JSONObject =
        withContext(Dispatchers.IO) { execute(method, path, body, authenticated, true, idempotencyKey) }

    private val refreshLock = Any()
    private fun execute(method: String, path: String, body: JSONObject?, authenticated: Boolean, retry: Boolean, key: String?): JSONObject {
        val session = vault.read()
        val builder = Request.Builder().url(BuildConfig.API_BASE + path).header("X-Client", "android").header("X-App-Version", BuildConfig.VERSION_CODE.toString())
        if (authenticated) builder.header("Authorization", "Bearer ${session.optString("access")}")
        if (key != null) builder.header("Idempotency-Key", key)
        val payload = (body ?: JSONObject()).toString().toRequestBody("application/json".toMediaType())
        when (method) { "GET" -> builder.get(); "POST" -> builder.post(payload); "PUT" -> builder.put(payload); "PATCH" -> builder.patch(payload); "DELETE" -> builder.delete() }
        client.newCall(builder.build()).execute().use { response ->
            val data = runCatching { JSONObject(response.body?.string() ?: "{}") }.getOrDefault(JSONObject())
            if (response.code == 401 && authenticated && retry && session.optString("refresh").isNotEmpty()) {
                synchronized(refreshLock) {  // one refresh at a time; parallel callers reuse the rotated token
                    val current = vault.read()
                    if (current.optString("access") == session.optString("access")) {
                        val refresh = execute("POST", "auth/refresh", JSONObject().put("refresh", current.getString("refresh")), false, false, null)
                        current.put("access", refresh.getString("access"))
                        current.put("refresh", refresh.optString("refresh", current.getString("refresh")))
                        current.put("sessionExpiresAt", refresh.optString("sessionExpiresAt", current.optString("sessionExpiresAt")))
                        vault.write(current)
                    }
                }
                return execute(method, path, body, true, false, key)
            }
            if (!response.isSuccessful) {
                val fields = data.optJSONObject("fieldErrors")
                val detail = fields?.keys()?.asSequence()?.joinToString(" · ") { k -> "$k: ${fields.opt(k)}" }.orEmpty()
                throw ApiFailure(response.code, data.optString("code"), listOf(data.optString("message", "Request failed (${response.code})"), detail).filter { it.isNotBlank() }.joinToString(" — "))
            }
            return data
        }
    }
}
