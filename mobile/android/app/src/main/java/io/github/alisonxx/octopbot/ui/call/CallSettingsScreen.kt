package io.github.alisonxx.octopbot.ui.call

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.ErrorOutline
import androidx.compose.material.icons.rounded.PhoneInTalk
import androidx.compose.material.icons.rounded.Visibility
import androidx.compose.material.icons.rounded.VisibilityOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.AppViewModel
import io.github.alisonxx.octopbot.call.CallPrefs
import io.github.alisonxx.octopbot.call.CallProtocol
import io.github.alisonxx.octopbot.net.ApiException
import io.github.alisonxx.octopbot.net.ServerBackend
import io.github.alisonxx.octopbot.ui.common.BackButton
import io.github.alisonxx.octopbot.ui.common.TopBar
import io.github.alisonxx.octopbot.ui.common.TopBarTitle
import io.github.alisonxx.octopbot.ui.common.openCheckout
import io.github.alisonxx.octopbot.ui.theme.LocalPalette
import kotlinx.coroutines.launch

private val SwitchGreen = Color(0xFF34C759)
private val ErrorRed = Color(0xFFFF453A)

/** The key test's outcome, shown under the key field. */
private sealed interface KeyStatus {
    data object Testing : KeyStatus
    data object Ok : KeyStatus
    data class Failed(val text: String) : KeyStatus
}

/**
 * Settings → Voice calls: the account's call voice (portraits and previews), "Bot says hello first", the
 * output a call starts on, and in local mode the user's own 千问 key (kept on the server, never on the phone).
 */
@Composable
fun CallSettingsScreen(model: AppViewModel, onBack: () -> Unit) {
    val server = model.server ?: return
    val palette = LocalPalette.current
    val context = LocalContext.current
    val resources = LocalResources.current
    val scope = rememberCoroutineScope()
    var prefs by remember { mutableStateOf<CallProtocol.Preferences?>(null) }
    var speakerDefault by remember { mutableStateOf(CallPrefs.speakerByDefault(context)) }
    LaunchedEffect(server) { runCatching { server.callPreferences() }.onSuccess { prefs = it }.onFailure(model::failed) }

    Column(Modifier.fillMaxSize().background(palette.background)) {
        TopBar(leading = { BackButton(onBack) }) { TopBarTitle(stringResource(R.string.call_settings_title)) }
        Column(
            Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .imePadding()
                .navigationBarsPadding()
                .padding(horizontal = 16.dp)
                .padding(bottom = 24.dp),
        ) {
            prefs?.let { ModeLine(it.mode) }
            Section(stringResource(R.string.call_settings_voice)) {
                Column(Modifier.padding(6.dp)) { CallVoicePicker(server, null, model::failed) }
            }
            Section(null, footer = stringResource(R.string.call_settings_greeting_footer)) {
                val current = prefs
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clickable(enabled = current != null, role = Role.Switch) {
                            current ?: return@clickable
                            setGreeting(server, current, !current.greeting, scope, onDone = { prefs = it }, onError = model::failed)
                            prefs = current.copy(greeting = !current.greeting)
                        }
                        .heightIn(min = 56.dp)
                        .padding(horizontal = 16.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(stringResource(R.string.call_settings_greeting), style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
                    Switch(
                        checked = current?.greeting ?: true,
                        enabled = current != null,
                        onCheckedChange = null,
                        colors = SwitchDefaults.colors(checkedThumbColor = Color.White, checkedTrackColor = SwitchGreen, checkedBorderColor = SwitchGreen),
                    )
                }
            }
            Section(stringResource(R.string.call_settings_output), footer = stringResource(R.string.call_settings_output_footer)) {
                Column(Modifier.selectableGroup()) {
                    OutputRow(Icons.AutoMirrored.Rounded.VolumeUp, stringResource(R.string.call_route_speaker), speakerDefault) {
                        speakerDefault = true
                        CallPrefs.setSpeakerByDefault(context, true)
                    }
                    HorizontalDivider(Modifier.padding(start = 52.dp), color = palette.hairline.copy(alpha = 0.6f))
                    OutputRow(Icons.Rounded.PhoneInTalk, stringResource(R.string.call_route_earpiece), !speakerDefault) {
                        speakerDefault = false
                        CallPrefs.setSpeakerByDefault(context, false)
                    }
                }
            }
            FloatingSection()
            prefs?.takeIf { it.ownKey.allowed }?.let { current ->
                OwnKeySection(server, current, onPrefs = { prefs = it }, onError = model::failed, onHelp = { url -> openCheckout(context, url) }, resources = resources)
            }
        }
    }
}

private fun setGreeting(
    server: ServerBackend,
    current: CallProtocol.Preferences,
    greeting: Boolean,
    scope: kotlinx.coroutines.CoroutineScope,
    onDone: (CallProtocol.Preferences) -> Unit,
    onError: (Throwable) -> Unit,
) {
    scope.launch {
        runCatching { server.setCallGreeting(greeting) }
            .onSuccess(onDone)
            .onFailure {
                onDone(current)
                onError(it)
            }
    }
}

/** The floating call window over other apps: on by default; needs "Display over other apps". */
@Composable
private fun FloatingSection() {
    val context = LocalContext.current
    val palette = LocalPalette.current
    val enabled by CallPrefs.floatingWindow(context).collectAsStateWithLifecycle()
    val on = enabled != false
    val permitted = rememberOverlayPermitted()
    var explain by remember { mutableStateOf(false) }
    Section(null, footer = stringResource(R.string.call_settings_floating_footer)) {
        Row(
            Modifier
                .fillMaxWidth()
                .clickable(role = Role.Switch) {
                    CallPrefs.setFloatingWindow(context, !on)
                    if (!on && !permitted) explain = true
                }
                .heightIn(min = 56.dp)
                .padding(horizontal = 16.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(stringResource(R.string.call_settings_floating), style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
            Switch(
                checked = on,
                onCheckedChange = null,
                colors = SwitchDefaults.colors(checkedThumbColor = Color.White, checkedTrackColor = SwitchGreen, checkedBorderColor = SwitchGreen),
            )
        }
        if (on && !permitted) {
            HorizontalDivider(Modifier.padding(start = 16.dp), color = palette.hairline.copy(alpha = 0.6f))
            Row(
                Modifier
                    .fillMaxWidth()
                    .clickable(role = Role.Button) { openOverlaySettings(context) }
                    .heightIn(min = 48.dp)
                    .padding(horizontal = 16.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(Icons.Rounded.ErrorOutline, contentDescription = null, tint = palette.secondary, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text(stringResource(R.string.call_settings_floating_needs), style = MaterialTheme.typography.bodyMedium, color = palette.secondary, modifier = Modifier.weight(1f))
                Text(stringResource(R.string.call_overlay_explain_allow), style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
            }
        }
    }
    if (explain) {
        OverlayExplainDialog(
            onAllow = {
                explain = false
                CallPrefs.setOverlayAsked(context)
                openOverlaySettings(context)
            },
            onLater = {
                explain = false
                CallPrefs.setOverlayAsked(context)
            },
        )
    }
}

@Composable
private fun ModeLine(mode: String) {
    val palette = LocalPalette.current
    Text(
        stringResource(
            when (mode) {
                CallProtocol.MODE_LYNXCE -> R.string.call_settings_mode_lynxce
                CallProtocol.MODE_OWN_KEY -> R.string.call_settings_mode_own_key
                else -> R.string.call_settings_mode_none
            },
        ),
        style = MaterialTheme.typography.bodyMedium,
        color = if (mode == "none") ErrorRed else palette.secondary,
        modifier = Modifier.padding(start = 16.dp, top = 8.dp, end = 16.dp),
    )
}

@Composable
private fun Section(title: String?, footer: String? = null, content: @Composable ColumnScope.() -> Unit) {
    val palette = LocalPalette.current
    Column(Modifier.padding(top = 22.dp)) {
        title?.let {
            Text(
                it,
                style = MaterialTheme.typography.labelLarge,
                color = palette.secondary,
                modifier = Modifier.padding(start = 16.dp, bottom = 6.dp).semantics { heading() },
            )
        }
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(palette.surface), content = content)
        footer?.let {
            Text(it, style = MaterialTheme.typography.bodySmall, color = palette.secondary, modifier = Modifier.padding(start = 16.dp, top = 6.dp, end = 16.dp))
        }
    }
}

@Composable
private fun OutputRow(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String, selected: Boolean, onClick: () -> Unit) {
    val palette = LocalPalette.current
    Row(
        Modifier
            .fillMaxWidth()
            .selectable(selected = selected, role = Role.RadioButton, onClick = onClick)
            .heightIn(min = 52.dp)
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, contentDescription = null, tint = palette.secondary, modifier = Modifier.size(22.dp))
        Spacer(Modifier.width(14.dp))
        Text(label, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
        if (selected) Icon(Icons.Rounded.CheckCircle, contentDescription = null, tint = SwitchGreen)
    }
}

/** 语音通话 · 千问 API Key: paste, save, test, remove. The key lives only in this field until it is saved. */
@Composable
private fun OwnKeySection(
    server: ServerBackend,
    prefs: CallProtocol.Preferences,
    onPrefs: (CallProtocol.Preferences) -> Unit,
    onError: (Throwable) -> Unit,
    onHelp: (String) -> Unit,
    resources: android.content.res.Resources,
) {
    val palette = LocalPalette.current
    val scope = rememberCoroutineScope()
    var key by remember { mutableStateOf("") }
    var visible by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf<KeyStatus?>(null) }
    var confirmRemove by remember { mutableStateOf(false) }
    val own = prefs.ownKey
    val whitespace = key.trim().any { it.isWhitespace() }

    fun keyFailure(code: String?, message: String?): String = when (code) {
        CallProtocol.VOICE_CALL_KEY_INVALID -> resources.getString(R.string.call_error_key_invalid)
        CallProtocol.VOICE_CALL_KEY_NO_BALANCE -> resources.getString(R.string.call_error_key_no_balance)
        CallProtocol.VOICE_CALL_KEY_REQUIRED -> resources.getString(R.string.call_error_key_required)
        else -> message ?: resources.getString(R.string.call_error_network)
    }

    Section(stringResource(R.string.call_key_section), footer = stringResource(R.string.call_key_footer)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(
                if (own.configured) stringResource(R.string.call_key_saved, own.keyHint ?: "••••") else stringResource(R.string.call_key_none),
                style = MaterialTheme.typography.bodyLarge,
                color = if (own.configured) palette.text else palette.secondary,
            )
            OutlinedTextField(
                value = key,
                onValueChange = {
                    key = it
                    status = null
                },
                label = { Text(stringResource(R.string.call_key_label)) },
                placeholder = { Text(stringResource(R.string.call_key_placeholder)) },
                singleLine = true,
                isError = whitespace,
                supportingText = if (whitespace) ({ Text(stringResource(R.string.call_key_whitespace)) }) else null,
                visualTransformation = if (visible) VisualTransformation.None else PasswordVisualTransformation(),
                // Not KeyboardType.Password: autofill would offer saved passwords here, or to save the key.
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii, autoCorrectEnabled = false),
                trailingIcon = {
                    IconButton(onClick = { visible = !visible }) {
                        Icon(
                            if (visible) Icons.Rounded.VisibilityOff else Icons.Rounded.Visibility,
                            contentDescription = stringResource(if (visible) R.string.call_key_hide else R.string.call_key_show),
                        )
                    }
                },
                modifier = Modifier.fillMaxWidth(),
            )
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                PillButton(stringResource(R.string.call_key_save), filled = true, enabled = key.isNotBlank() && !whitespace && !saving) {
                    saving = true
                    scope.launch {
                        runCatching { server.saveCallKey(key) }
                            .onSuccess {
                                onPrefs(it)
                                key = ""
                                visible = false
                                status = null
                            }
                            .onFailure {
                                if ((it as? ApiException)?.status == 422) status = KeyStatus.Failed(resources.getString(R.string.call_key_whitespace)) else onError(it)
                            }
                        saving = false
                    }
                }
                PillButton(stringResource(R.string.call_key_test), filled = false, enabled = (key.isNotBlank() && !whitespace || own.configured) && status != KeyStatus.Testing) {
                    status = KeyStatus.Testing
                    scope.launch {
                        status = runCatching { server.testCallKey(key.takeIf { it.isNotBlank() }) }
                            .fold(
                                onSuccess = { if (it.ok) KeyStatus.Ok else KeyStatus.Failed(keyFailure(it.code, it.message)) },
                                onFailure = { KeyStatus.Failed(keyFailure(null, it.message)) },
                            )
                    }
                }
                if (own.configured) {
                    PillButton(stringResource(R.string.call_key_remove), filled = false, enabled = !saving) { confirmRemove = true }
                }
            }
            when (val shown = status) {
                null -> Unit
                KeyStatus.Testing -> CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                KeyStatus.Ok -> StatusLine(Icons.Rounded.CheckCircle, stringResource(R.string.call_key_test_ok), SwitchGreen)
                is KeyStatus.Failed -> StatusLine(Icons.Rounded.ErrorOutline, shown.text, ErrorRed)
            }
            prefs.keyHelpUrl?.let { url ->
                TextButton(onClick = { onHelp(url) }, modifier = Modifier.padding(start = 0.dp)) {
                    Text(stringResource(R.string.call_key_get))
                    Spacer(Modifier.width(4.dp))
                    Icon(Icons.AutoMirrored.Rounded.OpenInNew, contentDescription = null, modifier = Modifier.size(16.dp))
                }
            }
        }
    }
    if (confirmRemove) {
        AlertDialog(
            onDismissRequest = { confirmRemove = false },
            title = { Text(stringResource(R.string.call_key_remove_title)) },
            text = { Text(stringResource(R.string.call_key_remove_body)) },
            confirmButton = {
                TextButton(onClick = {
                    confirmRemove = false
                    scope.launch {
                        runCatching { server.removeCallKey() }.onSuccess {
                            onPrefs(it)
                            status = null
                        }.onFailure(onError)
                    }
                }) { Text(stringResource(R.string.call_key_remove), color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { confirmRemove = false }) { Text(stringResource(R.string.common_cancel)) } },
        )
    }
}

@Composable
private fun StatusLine(icon: androidx.compose.ui.graphics.vector.ImageVector, text: String, color: Color) {
    Row(verticalAlignment = Alignment.Top, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }) {
        Icon(icon, contentDescription = null, tint = color, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(8.dp))
        Text(text, style = MaterialTheme.typography.bodyMedium, color = color)
    }
}
