package com.apicon.bridgelink

import org.junit.Assert.*
import org.junit.Test

class LinkPolicyTest {
    private val base = "https://erp.apicon.in"
    @Test fun acceptsPrintedCodeAndSameOriginQr() {
        assertEquals("APICON-MAIN", LinkPolicy.qrCode("APICON-MAIN", base))
        assertEquals("APICON-MAIN", LinkPolicy.qrCode("https://erp.apicon.in/q/APICON-MAIN", base))
    }
    @Test fun rejectsOtherOriginsCredentialsAndSecrets() {
        listOf("https://evil.example/q/A", "http://erp.apicon.in/q/A", "https://erp.apicon.in:8443/q/A",
            "https://user@erp.apicon.in/q/A", "https://erp.apicon.in/q/A?token=secret", "https://erp.apicon.in/q/A#secret",
            "https://erp.apicon.in/q/%2e%2e", "https://erp.apicon.in/q/A/extra", "https://erp.apicon.in/other").forEach {
            assertNull(it, LinkPolicy.qrCode(it, base))
        }
    }
    @Test fun rejectsExternalAndMalformedActionRoutes() {
        listOf("//evil.example/path", "https://evil.example", "javascript:alert(1)", "/\\evil.example", "").forEach {
            assertNull(it, LinkPolicy.webRoute(it, base))
        }
        assertEquals("$base/inbox", LinkPolicy.webRoute("/inbox", base))
    }
}
