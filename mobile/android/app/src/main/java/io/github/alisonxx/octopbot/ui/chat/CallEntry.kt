package io.github.alisonxx.octopbot.ui.chat

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Key
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.Toll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.AppViewModel
import io.github.alisonxx.octopbot.call.CallManager
import io.github.alisonxx.octopbot.call.CallPrefs
import io.github.alisonxx.octopbot.call.CallProtocol
import io.github.alisonxx.octopbot.call.MicPermission
import io.github.alisonxx.octopbot.call.MicStep
import io.github.alisonxx.octopbot.model.BotProfile
import io.github.alisonxx.octopbot.net.ApiException
import io.github.alisonxx.octopbot.net.ChatBackend
import io.github.alisonxx.octopbot.net.LynxceProtocol
import io.github.alisonxx.octopbot.net.ServerBackend
import io.github.alisonxx.octopbot.ui.call.callUnavailableText
import io.github.alisonxx.octopbot.ui.common.LocalUiPrefs
import io.github.alisonxx.octopbot.ui.common.openCheckout
import io.github.alisonxx.octopbot.ui.theme.LocalPalette
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

internal val CallGreen = Color(0xFF34C759)

/** The composer's phone button (in voice mode's place). */
class CallEntry(val available: Boolean, val active: Boolean, val onClick: () -> Unit)

/** A sheet the call button opens instead of dialing. */
private sealed interface CallDialog {
    data object MicExplain : CallDialog
    data object MicDenied : CallDialog
    data class TopUp(val need: Double, val balance: Double) : CallDialog
    data object KeyRequired : CallDialog
}

/**
 * Server Bots only (Octop Bot cloud or a self-hosted server): asks the server whether this Bot can take calls,
 * then dials straight into the call screen. null hides the button (phone-local Bots, direct Lynxce, older servers).
 *
 * Before dialing: the call settings again (credits may have run out since), the microphone explainer, and in
 * local mode the 千问 key (mobile/PROTOCOL.md §V "Before dialing").
 */
@Composable
fun rememberCallEntry(model: AppViewModel, backend: ChatBackend, bot: BotProfile, threadId: String?, onCall: () -> Unit): CallEntry? {
    val server = backend as? ServerBackend
    if (server == null || bot.isLocal) return null
    val context = LocalContext.current
    val resources = LocalResources.current
    val haptics = LocalUiPrefs.current.haptics
    val scope = rememberCoroutineScope()
    val call by CallManager.state.collectAsStateWithLifecycle()
    var settings by remember(bot.id) { mutableStateOf<CallProtocol.Settings?>(null) }
    var missing by remember(bot.id) { mutableStateOf(false) }
    var dialog by remember { mutableStateOf<CallDialog?>(null) }
    var busy by remember { mutableStateOf(false) }
    LaunchedEffect(server, bot.id, bot.canSend) {
        runCatching { server.callSettings(bot.id) }
            .onSuccess { settings = it; missing = false }
            // 404: a server without calls; anything else may pass, so keep the button and try again on tap.
            .onFailure { missing = (it as? ApiException)?.status == 404 }
    }
    // Voice portraits for the call cards in this chat.
    LaunchedEffect(server) { io.github.alisonxx.octopbot.call.CallVoiceCatalog.load(server) }
    if (missing) return null

    fun dial() {
        val current = settings ?: return
        CallManager.start(context, server, bot, threadId, current, haptics)
        onCall()
    }
    val permissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { _ ->
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            dial()
            return@rememberLauncherForActivityResult
        }
        CallPrefs.addMicRefusal(context)
        val rationale = context.activity()?.let { ActivityCompat.shouldShowRequestPermissionRationale(it, Manifest.permission.RECORD_AUDIO) } == true
        // Refused for good ("don't ask again"): only the app's settings can grant it now.
        if (MicPermission.step(CallPrefs.micRefusals(context), rationale) == MicStep.OpenSettings) {
            dialog = CallDialog.MicDenied
        } else {
            model.notice(resources.getString(R.string.call_mic_denied))
        }
    }

    fun askMicrophone() {
        val needed = buildList {
            add(Manifest.permission.RECORD_AUDIO)
            // The ongoing-call notification (Android 13+); the call works without it.
            if (Build.VERSION.SDK_INT >= 33 &&
                ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
            ) {
                add(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
        permissions.launch(needed.toTypedArray())
    }

    fun proceed(current: CallProtocol.Settings) {
        when (val check = CallProtocol.dialCheck(current)) {
            CallProtocol.DialCheck.KeyRequired -> dialog = CallDialog.KeyRequired
            is CallProtocol.DialCheck.Unavailable -> model.notice(callUnavailableText(resources, check.code))
            is CallProtocol.DialCheck.TopUp -> dialog = CallDialog.TopUp(check.need, check.balance)
            CallProtocol.DialCheck.Dial -> {
                if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    dial()
                    return
                }
                val rationale = context.activity()?.let { ActivityCompat.shouldShowRequestPermissionRationale(it, Manifest.permission.RECORD_AUDIO) } == true
                dialog = when (MicPermission.step(CallPrefs.micRefusals(context), rationale)) {
                    MicStep.Explain -> CallDialog.MicExplain
                    MicStep.OpenSettings -> CallDialog.MicDenied
                }
            }
        }
    }

    dialog?.let { shown ->
        CallEntryDialog(
            dialog = shown,
            server = server,
            recharging = model.recharging.collectAsStateWithLifecycle().value,
            onDismiss = { dialog = null },
            onMicContinue = {
                dialog = null
                askMicrophone()
            },
            onOpenAppSettings = {
                dialog = null
                runCatching {
                    context.startActivity(
                        Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null))
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                    )
                }
            },
            onRecharge = model.creditAccount?.let {
                {
                    dialog = null
                    model.recharge { url -> openCheckout(context, url) }
                }
            },
            onOpenCallSettings = {
                dialog = null
                CallManager.settingsRequests.value = true
            },
        )
    }

    val active = call.active
    return CallEntry(
        available = settings?.available == true,
        active = active && call.bot?.id == bot.id,
    ) {
        when {
            // One call at a time: the button goes back to it.
            active -> onCall()
            busy -> Unit
            else -> scope.launch {
                busy = true
                // Fresh settings: the balance or the key may have changed since the chat opened.
                val fresh = withTimeoutOrNull(2_500) { runCatching { server.callSettings(bot.id) }.getOrNull() }
                fresh?.let { settings = it }
                busy = false
                val current = settings
                if (current == null) model.notice(resources.getString(R.string.call_unavailable)) else proceed(current)
            }
        }
    }
}

@Composable
private fun CallEntryDialog(
    dialog: CallDialog,
    server: ServerBackend,
    recharging: Boolean,
    onDismiss: () -> Unit,
    onMicContinue: () -> Unit,
    onOpenAppSettings: () -> Unit,
    onRecharge: (() -> Unit)?,
    onOpenCallSettings: () -> Unit,
) {
    val context = LocalContext.current
    val palette = LocalPalette.current
    when (dialog) {
        CallDialog.MicExplain -> AlertDialog(
            onDismissRequest = onDismiss,
            icon = { Icon(Icons.Rounded.Mic, contentDescription = null) },
            title = { Text(stringResource(R.string.call_mic_explain_title)) },
            text = { Text(stringResource(R.string.call_mic_explain_body)) },
            confirmButton = { TextButton(onClick = onMicContinue) { Text(stringResource(R.string.call_mic_continue)) } },
            dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.common_cancel)) } },
        )
        CallDialog.MicDenied -> AlertDialog(
            onDismissRequest = onDismiss,
            icon = { Icon(Icons.Rounded.Mic, contentDescription = null) },
            title = { Text(stringResource(R.string.call_mic_denied_title)) },
            text = { Text(stringResource(R.string.call_mic_denied_body)) },
            confirmButton = { TextButton(onClick = onOpenAppSettings) { Text(stringResource(R.string.call_open_app_settings)) } },
            dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.common_cancel)) } },
        )
        is CallDialog.TopUp -> AlertDialog(
            onDismissRequest = onDismiss,
            icon = { Icon(Icons.Rounded.Toll, contentDescription = null) },
            title = { Text(stringResource(R.string.call_topup_title)) },
            text = { Text(stringResource(R.string.call_topup_body, LynxceProtocol.formatCredits(dialog.need), LynxceProtocol.formatCredits(dialog.balance))) },
            confirmButton = {
                onRecharge?.let { TextButton(onClick = it, enabled = !recharging) { Text(stringResource(R.string.credits_recharge)) } }
            },
            dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.common_cancel)) } },
        )
        CallDialog.KeyRequired -> {
            var helpUrl by remember { mutableStateOf<String?>(null) }
            LaunchedEffect(server) { helpUrl = runCatching { server.callPreferences().keyHelpUrl }.getOrNull() }
            AlertDialog(
                onDismissRequest = onDismiss,
                icon = { Icon(Icons.Rounded.Key, contentDescription = null) },
                title = { Text(stringResource(R.string.call_key_required_title)) },
                text = {
                    Column {
                        Text(stringResource(R.string.call_key_required_body))
                        helpUrl?.let { url ->
                            Spacer(Modifier.height(12.dp))
                            TextButton(onClick = { openCheckout(context, url) }) {
                                Text(
                                    stringResource(R.string.call_key_get),
                                    color = palette.text,
                                    style = MaterialTheme.typography.bodyMedium.copy(textDecoration = TextDecoration.Underline),
                                )
                            }
                        }
                    }
                },
                confirmButton = { TextButton(onClick = onOpenCallSettings) { Text(stringResource(R.string.call_open_settings)) } },
                dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.common_cancel)) } },
            )
        }
    }
}

/** The activity behind a Compose context (for the permission rationale). */
private fun Context.activity(): Activity? {
    var current: Context? = this
    while (current is ContextWrapper) {
        if (current is Activity) return current
        current = current.baseContext
    }
    return null
}
