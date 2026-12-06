package com.apicon.bridgelink

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File

class VaultTest {
    @Test fun tokensAreEncryptedAndCorruptionDoesNotRestoreSession() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val vault = SessionVault(context)
        try {
            vault.write(JSONObject().put("access", "private-test-token"))
            val stored = File(context.noBackupFilesDir, "session.enc")
            assertFalse(stored.readText().contains("private-test-token"))
            assertEquals("private-test-token", vault.read().getString("access"))
            stored.writeText("corrupted")
            assertEquals(0, vault.read().length())
        } finally { vault.clear() }
    }
}
