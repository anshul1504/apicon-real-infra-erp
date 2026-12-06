package com.apicon.bridgelink

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import org.junit.Rule
import org.junit.Test

/** No email is sent by these UI checks. Tests use the initial signed-out app. */
class ShellTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    @Test fun signInAndRecoveryUseSharedShell() {
        compose.onNodeWithText("Welcome back").assertIsDisplayed()
        compose.onNodeWithText("Forgot password?").performScrollTo().performClick()
        compose.onNodeWithText("Send reset code").assertIsDisplayed()
        compose.onNodeWithText("Back to sign in").performClick()
        compose.onNodeWithText("Welcome back").assertIsDisplayed()
    }
    @Test fun externalQrIsRejectedBeforeNavigation() {
        compose.onNodeWithText("Printed QR code or URL").performScrollTo().performTextInput("https://evil.example/q/A")
        compose.onNodeWithText("Open QR").performScrollTo().performClick()
        compose.onNodeWithText("Use a BridgeLink QR from this server, or enter its printed code.").assertExists()
        compose.onNodeWithText("Welcome back").assertExists()
    }
}
