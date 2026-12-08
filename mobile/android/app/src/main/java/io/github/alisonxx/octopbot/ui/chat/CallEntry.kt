package io.github.alisonxx.octopbot.ui.chat

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.AppViewModel
import io.github.alisonxx.octopbot.call.CallManager
import io.github.alisonxx.octopbot.call.CallProtocol
import io.github.alisonxx.octopbot.model.BotProfile
import io.github.alisonxx.octopbot.net.ChatBackend
import io.github.alisonxx.octopbot.net.ServerBackend
import io.github.alisonxx.octopbot.ui.call.callUnavailableText

internal val CallGreen = Color(0xFF34C759)

/** The composer's phone button (in voice mode's place). */
class CallEntry(val available: Boolean, val active: Boolean, val onClick: () -> Unit)

/**
 * Server Bots only (Octop Bot cloud or a self-hosted server): asks the server whether this Bot can take calls,
 * then dials straight into the call screen. null hides the button (phone-local Bots, direct Lynxce, older servers).
 */
@Composable
fun rememberCallEntry(model: AppViewModel, backend: ChatBackend, bot: BotProfile, threadId: String?, onCall: () -> Unit): CallEntry? {
    val server = backend as? ServerBackend
    if (server == null || bot.isLocal) return null
    val context = LocalContext.current
    val resources = LocalResources.current
    val call by CallManager.state.collectAsStateWithLifecycle()
    var settings by remember(bot.id) { mutableStateOf<CallProtocol.Settings?>(null) }
    var missing by remember(bot.id) { mutableStateOf(false) }
    LaunchedEffect(server, bot.id, bot.canSend) {
        runCatching { server.callSettings(bot.id) }
            .onSuccess { settings = it; missing = false }
            // 404: a server without calls; anything else may pass, so keep the button and try again on tap.
            .onFailure { missing = (it as? io.github.alisonxx.octopbot.net.ApiException)?.status == 404 }
    }
    if (missing) return null

    fun dial() {
        val current = settings ?: return
        CallManager.start(context, server, bot, threadId, current.creditsPerMinute)
        onCall()
    }
    val permissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { granted ->
        if (granted[Manifest.permission.RECORD_AUDIO] == true) dial() else model.notice(resources.getString(R.string.call_mic_denied))
    }
    val active = call.active
    return CallEntry(
        available = settings?.available == true,
        active = active && call.bot?.id == bot.id,
    ) {
        val current = settings
        when {
            // One call at a time: the button goes back to it.
            active -> onCall()
            current == null -> model.notice(resources.getString(R.string.call_unavailable))
            !current.available -> model.notice(callUnavailableText(resources, current.unavailableCode))
            else -> {
                val needed = buildList {
                    if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                        add(Manifest.permission.RECORD_AUDIO)
                    }
                    // The ongoing-call notification (Android 13+); the call works without it.
                    if (Build.VERSION.SDK_INT >= 33 &&
                        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED &&
                        Manifest.permission.RECORD_AUDIO in this
                    ) {
                        add(Manifest.permission.POST_NOTIFICATIONS)
                    }
                }
                if (needed.isEmpty()) dial() else permissions.launch(needed.toTypedArray())
            }
        }
    }
}
