package io.github.alisonxx.octopbot.ui.onboarding

import android.net.Uri
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.OctopApplication
import io.github.alisonxx.octopbot.app.describe
import io.github.alisonxx.octopbot.net.ApiException
import io.github.alisonxx.octopbot.net.EnterpriseLogin
import io.github.alisonxx.octopbot.net.ServerBackend
import io.github.alisonxx.octopbot.net.ServerProtocol
import io.github.alisonxx.octopbot.ui.common.BackButton
import io.github.alisonxx.octopbot.ui.common.TopBar
import io.github.alisonxx.octopbot.ui.common.TopBarTitle
import io.github.alisonxx.octopbot.ui.theme.LocalPalette
import io.github.alisonxx.octopbot.ui.theme.OctopTheme
import kotlinx.coroutines.launch

private enum class Step { Address, Lynxce, Unsupported, Browser, Password, Mfa }

/** URL → probe (https, then http when no scheme was typed) → Lynxce sign-in, or the server's own accounts on a private deployment. */
@Composable
fun ServerConnectScreen(onBack: () -> Unit, onConnected: (ServerBackend) -> Unit, enterprise: Boolean = false) {
    val resources = LocalResources.current
    val context = LocalContext.current
    val store = remember(context) { (context.applicationContext as OctopApplication).store }
    val scope = rememberCoroutineScope()
    var step by rememberSaveable { mutableStateOf(Step.Address) }
    var address by rememberSaveable { mutableStateOf("") }
    var base by rememberSaveable { mutableStateOf("") }
    var unclaimed by rememberSaveable { mutableStateOf(false) }
    // A multi-tenant server (Octop Bot cloud): any Lynxce account signs in, there is no owner.
    var multiTenant by rememberSaveable { mutableStateOf(false) }
    val lynxce = rememberLynxceSignInState()
    // Set up earlier with a local password: asked once, to bind the Lynxce owner.
    var legacy by rememberSaveable { mutableStateOf(false) }
    var legacyPassword by rememberSaveable { mutableStateOf("") }
    // A private company deployment: the server's own (or its directory's) account.
    var username by rememberSaveable { mutableStateOf("") }
    var password by rememberSaveable { mutableStateOf("") }
    var mfaCode by rememberSaveable { mutableStateOf("") }
    var mfa by remember { mutableStateOf<ServerBackend.Companion.MfaChallenge?>(null) }
    var busy by rememberSaveable { mutableStateOf(false) }
    var error by rememberSaveable { mutableStateOf<String?>(null) }
    val focus = remember { FocusRequester() }

    LaunchedEffect(Unit) {
        if (address.isEmpty()) store.lastServer()?.let { address = it }
        // The challenge is not saved with the screen: after the process was recreated, sign in again.
        if (step == Step.Mfa && mfa == null) step = Step.Password
    }
    // After probing, the first field of the sign-in step takes focus.
    LaunchedEffect(step) {
        if (step == Step.Lynxce || step == Step.Password || step == Step.Mfa) runCatching { focus.requestFocus() }
    }

    fun run(describe: (Throwable) -> String = { resources.describe(it) }, action: suspend () -> Unit) {
        if (busy) return
        busy = true
        error = null
        scope.launch {
            runCatching { action() }.onFailure { error = describe(it) }
            busy = false
        }
    }

    fun next() {
        when (step) {
            Step.Address -> {
                if (ServerProtocol.normalizeUrl(address) == null) {
                    error = resources.getString(R.string.server_address_invalid)
                    return
                }
                run {
                    val probe = ServerBackend.probe(address.trim())
                    store.setLastServer(address.trim())
                    base = probe.base
                    lynxce.password = ""
                    legacyPassword = ""
                    password = ""
                    mfaCode = ""
                    mfa = null
                    val mode = probe.mode
                    unclaimed = mode is ServerBackend.Companion.SignInMode.Lynxce && !mode.claimed
                    multiTenant = mode is ServerBackend.Companion.SignInMode.Lynxce && mode.cloud
                    legacy = mode == ServerBackend.Companion.SignInMode.Legacy
                    step = when (mode) {
                        ServerBackend.Companion.SignInMode.Unsupported -> Step.Unsupported
                        ServerBackend.Companion.SignInMode.Browser -> Step.Browser
                        ServerBackend.Companion.SignInMode.Password -> Step.Password
                        else -> Step.Lynxce
                    }
                }
            }
            // The server localizes its own errors (wrong code, owner mismatch, throttling), so its message wins.
            Step.Lynxce -> run({ failure ->
                // An enterprise space the probe missed: its members sign in in the browser.
                if ((failure as? ApiException)?.code == EnterpriseLogin.BROWSER_REQUIRED) step = Step.Browser
                lynxce.signInFailed(failure)
                resources.describeLynxce(failure, serverMessageFirst = true)
            }) {
                if (!lynxce.canSubmit) return@run
                val old = legacyPassword.takeIf { legacy }
                val backend = if (lynxce.useCode) {
                    ServerBackend.signInWithLynxceCode(base, lynxce.account, lynxce.code, store, old)
                } else {
                    ServerBackend.signInWithLynxce(base, lynxce.account.trim(), lynxce.password, store, old)
                }
                onConnected(backend)
            }
            // Captcha-protected sign-in needs the web page; the server's own wording ("captcha token") is for developers.
            Step.Password -> run({ failure ->
                if ((failure as? ApiException)?.code == "CAPTCHA_REQUIRED") resources.getString(R.string.server_captcha_unsupported)
                else resources.describe(failure)
            }) {
                val (backend, challenge) = ServerBackend.signInWithPassword(base, username.trim(), password, store)
                if (backend != null) onConnected(backend) else {
                    mfa = challenge
                    mfaCode = ""
                    step = Step.Mfa
                }
            }
            Step.Mfa -> run {
                val challenge = mfa ?: return@run
                onConnected(ServerBackend.verifyMfa(base, challenge, mfaCode, store, username.trim()))
            }
            Step.Unsupported -> Unit
            Step.Browser -> {
                error = null
                EnterpriseLogin.returns.value = null
                runCatching {
                    CustomTabsIntent.Builder().setShowTitle(true).build().launchUrl(context, Uri.parse(EnterpriseLogin.startUrl(base)))
                }.onFailure { error = resources.getString(R.string.enterprise_login_error_generic) }
            }
        }
    }

    // The browser's return (EnterpriseLoginReturnActivity → MainActivity): exchange the one-time code.
    LaunchedEffect(Unit) {
        EnterpriseLogin.returns.collect { url ->
            if (url == null || step != Step.Browser) return@collect
            EnterpriseLogin.returns.value = null
            when (val outcome = EnterpriseLogin.outcome(url)) {
                is EnterpriseLogin.Outcome.Code -> run { onConnected(ServerBackend.signInWithEnterpriseCode(base, outcome.code, store)) }
                is EnterpriseLogin.Outcome.Failed -> error = resources.getString(EnterpriseLogin.message(outcome.reason))
                null -> Unit
            }
        }
    }

    val ready = !busy && when (step) {
        Step.Address -> address.isNotBlank()
        Step.Lynxce -> lynxce.canSubmit && (!legacy || legacyPassword.isNotEmpty())
        Step.Unsupported -> false
        Step.Browser -> true
        Step.Password -> username.isNotBlank() && password.isNotEmpty()
        Step.Mfa -> mfa != null && mfaCode.isNotBlank()
    }

    Column(Modifier.fillMaxSize().imePadding()) {
        TopBar(leading = {
            BackButton {
                if (step == Step.Address) onBack() else {
                    step = if (step == Step.Mfa) Step.Password else Step.Address
                    error = null
                }
            }
        }) { TopBarTitle(stringResource(if (enterprise) R.string.enterprise_space else R.string.server_title)) }
        Column(
            Modifier
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 24.dp, vertical = 16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            when (step) {
                Step.Address -> {
                    FormField(
                        value = address,
                        onValueChange = { address = it },
                        label = stringResource(R.string.server_address),
                        placeholder = stringResource(R.string.server_address_placeholder),
                        keyboardType = KeyboardType.Uri,
                        imeAction = ImeAction.Go,
                        onDone = ::next,
                        enabled = !busy,
                    )
                    Hint(stringResource(if (enterprise) R.string.enterprise_form_footer else R.string.server_address_footer))
                }
                Step.Lynxce -> {
                    Text(base, style = MaterialTheme.typography.titleMedium)
                    Hint(stringResource(if (multiTenant) R.string.server_sign_in_lynxce_cloud else R.string.server_sign_in_lynxce))
                    if (unclaimed) Hint(stringResource(R.string.server_unclaimed))
                    if (legacy) {
                        Hint(stringResource(R.string.server_legacy_hint))
                        FormField(
                            value = legacyPassword,
                            onValueChange = { legacyPassword = it },
                            label = stringResource(R.string.server_legacy_password),
                            password = true,
                            enabled = !busy,
                        )
                    }
                    LynxceSignInFields(
                        state = lynxce,
                        busy = busy,
                        error = error,
                        onError = { error = it },
                        onRequestCode = { ServerBackend.requestLynxceCode(base, it.value) },
                        onSubmit = ::next,
                        modifier = Modifier.focusRequester(focus),
                        serverMessageFirst = true,
                    )
                    LynxceModeSwitch(lynxce, busy, onSwitched = { error = null }, modifier = Modifier.align(Alignment.CenterHorizontally))
                }
                Step.Unsupported -> {
                    Text(base, style = MaterialTheme.typography.titleMedium)
                    Hint(stringResource(R.string.server_unsupported))
                }
                Step.Browser -> {
                    Text(base, style = MaterialTheme.typography.titleMedium)
                    Hint(stringResource(R.string.enterprise_login_footer))
                }
                Step.Password -> {
                    Text(base, style = MaterialTheme.typography.titleMedium)
                    Hint(stringResource(R.string.server_sign_in_password))
                    FormField(
                        value = username,
                        onValueChange = { username = it },
                        label = stringResource(R.string.server_username),
                        modifier = Modifier.focusRequester(focus),
                        enabled = !busy,
                    )
                    FormField(
                        value = password,
                        onValueChange = { password = it },
                        label = stringResource(R.string.server_password),
                        password = true,
                        imeAction = ImeAction.Go,
                        onDone = ::next,
                        enabled = !busy,
                    )
                }
                Step.Mfa -> {
                    Text(base, style = MaterialTheme.typography.titleMedium)
                    val methods = mfa?.methods.orEmpty()
                    Hint(
                        stringResource(
                            if ("totp" in methods || "recovery" in methods) R.string.server_mfa_hint else R.string.server_mfa_unsupported,
                        ),
                    )
                    FormField(
                        value = mfaCode,
                        onValueChange = { mfaCode = it },
                        label = stringResource(R.string.server_mfa_code),
                        modifier = Modifier.focusRequester(focus),
                        imeAction = ImeAction.Go,
                        onDone = ::next,
                        enabled = !busy,
                    )
                }
            }
            // The Lynxce fields show their own error line.
            if (step != Step.Lynxce) error?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium) }
        }
        Button(
            onClick = ::next,
            enabled = ready,
            modifier = Modifier
                .navigationBarsPadding()
                .padding(horizontal = 24.dp, vertical = 16.dp)
                .fillMaxWidth()
                .heightIn(min = 52.dp),
        ) {
            if (busy) {
                CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = MaterialTheme.colorScheme.onPrimary)
            } else {
                Text(
                    stringResource(
                        when (step) {
                            Step.Address -> R.string.server_next
                            Step.Browser -> R.string.enterprise_login_button
                            else -> R.string.onboarding_sign_in
                        },
                    ),
                    style = MaterialTheme.typography.titleMedium,
                    textAlign = TextAlign.Center,
                )
            }
        }
    }
}

@Composable
private fun Hint(text: String) {
    Text(text, style = MaterialTheme.typography.bodyMedium, color = LocalPalette.current.secondary)
}

@Preview(showBackground = true, backgroundColor = 0xFF000000)
@Composable
private fun ServerConnectPreview() {
    OctopTheme(dark = true) { ServerConnectScreen(onBack = {}, onConnected = {}) }
}
