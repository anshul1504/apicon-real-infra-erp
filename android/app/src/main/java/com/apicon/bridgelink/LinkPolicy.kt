package com.apicon.bridgelink

import java.net.URI

/** QR content is navigation data, never credentials or permission to act. */
object LinkPolicy {
    fun qrCode(raw: String, webBase: String): String? = runCatching {
        val value = raw.trim()
        if (value.matches(Regex("[A-Za-z0-9_-]{1,40}"))) return@runCatching value
        val uri = URI(value)
        val base = URI(webBase)
        require(uri.scheme == base.scheme && uri.host == base.host && uri.port == base.port)
        require(uri.rawUserInfo == null && uri.rawQuery == null && uri.rawFragment == null)
        val match = Regex("/q/([A-Za-z0-9_-]{1,40})").matchEntire(uri.rawPath ?: "")
        match?.groupValues?.get(1)
    }.getOrNull()

    fun webRoute(path: String, webBase: String): String? = runCatching {
        require(path.startsWith("/") && !path.startsWith("//") && !path.contains('\\'))
        val base = URI(webBase)
        val resolved = base.resolve(path)
        require(resolved.scheme == base.scheme && resolved.host == base.host && resolved.port == base.port && resolved.userInfo == null)
        resolved.toString()
    }.getOrNull()
}
