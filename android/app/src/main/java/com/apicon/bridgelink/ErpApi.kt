package com.apicon.bridgelink

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

class ApiFailure(val status: Int, val code: String, message: String) : Exception(message)

class ErpApi(private val vault: SessionVault) {
    private val client = OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS)
        .followRedirects(false).followSslRedirects(false).build()
    suspend fun call(path: String, body: JSONObject? = null, authenticated: Boolean = true): JSONObject = withContext(Dispatchers.IO) {
        execute(path, body, authenticated, true)
    }
    @Synchronized private fun execute(path: String, body: JSONObject?, authenticated: Boolean, retry: Boolean): JSONObject {
        val session = vault.read()
        val builder = Request.Builder().url(BuildConfig.API_BASE + path).header("X-Client", "android")
        if (authenticated) builder.header("Authorization", "Bearer ${session.optString("access")}")
        if (body != null) builder.post(body.toString().toRequestBody("application/json".toMediaType()))
        client.newCall(builder.build()).execute().use { response ->
            val data = runCatching { JSONObject(response.body?.string() ?: "{}") }.getOrDefault(JSONObject())
            if (response.code == 401 && authenticated && retry && session.optString("refresh").isNotEmpty()) {
                val refresh = execute("auth/refresh", JSONObject().put("refresh", session.getString("refresh")), false, false)
                session.put("access", refresh.getString("access"))
                session.put("refresh", refresh.optString("refresh", session.getString("refresh")))
                session.put("sessionExpiresAt", refresh.optString("sessionExpiresAt", session.optString("sessionExpiresAt")))
                vault.write(session)
                return execute(path, body, true, false)
            }
            if (!response.isSuccessful) throw ApiFailure(response.code, data.optString("code"), data.optString("message", "Request failed (${response.code})"))
            return data
        }
    }
}
