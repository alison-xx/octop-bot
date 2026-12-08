package io.github.alisonxx.octopbot.ui.call

import android.content.Context
import android.content.res.Resources
import android.os.SystemClock
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material.icons.rounded.CallEnd
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.ClosedCaption
import androidx.compose.material.icons.rounded.ClosedCaptionDisabled
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.MicOff
import androidx.compose.material.icons.rounded.MoreHoriz
import androidx.compose.material.icons.rounded.PhoneInTalk
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.AppViewModel
import io.github.alisonxx.octopbot.call.CallBot
import io.github.alisonxx.octopbot.call.CallError
import io.github.alisonxx.octopbot.call.CallManager
import io.github.alisonxx.octopbot.call.CallPhase
import io.github.alisonxx.octopbot.call.CallProtocol
import io.github.alisonxx.octopbot.call.CallState
import io.github.alisonxx.octopbot.call.CallUiState
import io.github.alisonxx.octopbot.call.CaptionLine
import io.github.alisonxx.octopbot.character.BotCharacter
import io.github.alisonxx.octopbot.model.Look
import io.github.alisonxx.octopbot.net.LynxceProtocol
import io.github.alisonxx.octopbot.ui.common.accentOf
import io.github.alisonxx.octopbot.ui.common.openCheckout
import io.github.alisonxx.octopbot.ui.common.rememberHaptics
import io.github.alisonxx.octopbot.ui.theme.LocalPalette
import io.github.alisonxx.octopbot.ui.theme.OctopTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val HangupRed = Color(0xFFFF3B30)
private val WarningAmber = Color(0xFFFFB020)

/** What the call screen can do. */
class CallActions(
    val onMinimize: () -> Unit,
    val onClose: () -> Unit,
    val onMute: () -> Unit,
    val onSpeaker: () -> Unit,
    val onCaptions: () -> Unit,
    val onHangup: () -> Unit,
    val onInterrupt: () -> Unit,
    val onOpenVoices: () -> Unit,
    val onVoice: (String) -> Unit,
    /** Top up after running out of credits; null without a Lynxce wallet. */
    val onRecharge: (() -> Unit)? = null,
)

/** The full-screen call with a Bot; the call itself keeps running when this screen is left. */
@Composable
fun CallScreen(model: AppViewModel, onClose: () -> Unit) {
    val state by CallManager.state.collectAsStateWithLifecycle()
    val recharging by model.recharging.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val haptics = rememberHaptics()
    val scope = rememberCoroutineScope()
    val server = model.server
    var voices by remember { mutableStateOf<List<CallProtocol.Voice>?>(null) }
    val bot = state.bot
    // Leave once: dismissing the ended call also empties [bot] below.
    var left by remember { mutableStateOf(false) }
    fun leave() {
        if (left) return
        left = true
        onClose()
    }
    LaunchedEffect(bot) { if (bot == null) leave() }
    if (bot == null) return

    fun close() {
        leave()
        CallManager.dismiss()
    }
    // Light taps: connected, every cut-in, low balance, and the end.
    var wasLive by remember(state.serial) { mutableStateOf(false) }
    LaunchedEffect(state.phase) {
        if (state.phase == CallPhase.Live && !wasLive) {
            wasLive = true
            haptics.tap()
        }
    }
    LaunchedEffect(state.interrupts) { if (state.interrupts > 0) haptics.tap() }
    LaunchedEffect(state.alerts) { if (state.alerts > 0) haptics.longPress() }
    LaunchedEffect(state.serial, state.phase) {
        if (state.phase != CallPhase.Ended) return@LaunchedEffect
        haptics.done()
        // Out of credits waits for Top up or Close; anything else closes by itself.
        if (state.error?.code != CallProtocol.INSUFFICIENT_CREDITS) {
            delay(1_500)
            close()
        }
    }
    // Leaving with back keeps the call going (the notification brings it back).
    BackHandler { if (state.phase == CallPhase.Ended) close() else leave() }
    OctopTheme(accent = accentOf(bot.look)) {
        CallContent(
            state = state,
            bot = bot,
            level = { CallManager.level },
            headsetTip = rememberHeadsetTip(context),
            voices = voices,
            recharging = recharging,
            actions = CallActions(
                onMinimize = ::leave,
                onClose = ::close,
                onMute = { haptics.tap(); CallManager.toggleMute() },
                onSpeaker = { haptics.tap(); CallManager.toggleSpeaker() },
                onCaptions = CallManager::toggleCaptions,
                onHangup = { haptics.tap(); CallManager.hangup() },
                onInterrupt = { if (state.phase == CallPhase.Live && state.state != CallState.Listening) CallManager.interrupt() },
                onOpenVoices = {
                    if (voices == null && server != null) {
                        scope.launch { voices = runCatching { server.callVoices().voices }.getOrNull() }
                    }
                },
                onVoice = { CallManager.changeVoice(it) },
                onRecharge = if (model.creditAccount != null) ({ model.recharge { openCheckout(context, it) } }) else null,
            ),
        )
    }
}

/** "Headphones work best" on the first call only. */
@Composable
private fun rememberHeadsetTip(context: Context): Boolean = remember {
    val prefs = context.getSharedPreferences("octop_ui", Context.MODE_PRIVATE)
    val first = !prefs.getBoolean("call.headset_tip", false)
    if (first) prefs.edit().putBoolean("call.headset_tip", true).apply()
    first
}

@Composable
fun CallContent(
    state: CallUiState,
    bot: CallBot,
    level: () -> Float,
    headsetTip: Boolean,
    voices: List<CallProtocol.Voice>?,
    recharging: Boolean,
    actions: CallActions,
) {
    val palette = LocalPalette.current
    val resources = LocalResources.current
    val accent = MaterialTheme.colorScheme.primary
    var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    LaunchedEffect(state.phase) {
        while (state.phase != CallPhase.Ended) {
            now = SystemClock.elapsedRealtime()
            delay(250)
        }
    }
    // The halo follows the voice every frame, read only in the layer so nothing recomposes.
    var halo by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(Unit) {
        while (true) {
            withFrameNanos { }
            halo += (level() - halo) * 0.25f
        }
    }
    var showTip by remember { mutableStateOf(headsetTip) }
    LaunchedEffect(showTip) {
        if (showTip) {
            delay(6_000)
            showTip = false
        }
    }
    val ended = state.phase == CallPhase.Ended
    Box(
        Modifier
            .fillMaxSize()
            .background(palette.background)
            .background(Brush.radialGradient(listOf(accent.copy(alpha = 0.18f), Color.Transparent))),
    ) {
        Column(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding()) {
            // Top: minimize · timer · more
            Row(Modifier.fillMaxWidth().height(56.dp).padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = actions.onMinimize) {
                    Icon(Icons.Rounded.KeyboardArrowDown, contentDescription = stringResource(R.string.common_back))
                }
                Text(
                    when (state.phase) {
                        CallPhase.Connecting -> stringResource(R.string.call_connecting)
                        CallPhase.Ended -> stringResource(R.string.call_ended) + " · " + CallProtocol.clock(state.seconds(now))
                        else -> CallProtocol.clock(state.seconds(now))
                    },
                    style = MaterialTheme.typography.titleMedium.copy(fontFeatureSettings = "tnum"),
                    fontWeight = FontWeight.SemiBold,
                    textAlign = TextAlign.Center,
                    modifier = Modifier.weight(1f),
                )
                VoiceMenu(state.voice, voices, enabled = state.phase == CallPhase.Live, actions)
            }
            NetworkBar(state)
            state.notice?.takeUnless { it.code == "reconnecting" || it.code == "reconnected" }?.let { notice ->
                Banner(noticeText(resources, notice), WarningAmber)
            }
            Spacer(Modifier.weight(1f))
            Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(bot.name, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(4.dp))
                Text(
                    statusText(resources, state),
                    style = MaterialTheme.typography.bodyMedium,
                    color = palette.secondary,
                )
                Spacer(Modifier.height(28.dp))
                Box(
                    Modifier
                        .size(240.dp)
                        .clickable(
                            interactionSource = remember { MutableInteractionSource() },
                            indication = null,
                            onClick = actions.onInterrupt,
                        ),
                    contentAlignment = Alignment.Center,
                ) {
                    // Halo: grows with the voice.
                    Box(
                        Modifier
                            .size(200.dp)
                            .graphicsLayer {
                                val grow = 1f + halo * 0.35f
                                scaleX = grow
                                scaleY = grow
                                alpha = if (ended) 0f else 0.25f + halo * 0.5f
                            }
                            .clip(CircleShape)
                            .background(Brush.radialGradient(listOf(accent.copy(alpha = 0.55f), accent.copy(alpha = 0f)))),
                    )
                    BotCharacter(bot.look, 168.dp, motion = state.motion, seed = bot.id)
                }
                state.creditsPerMinute?.takeIf { state.phase == CallPhase.Connecting }?.let {
                    Text(
                        stringResource(R.string.call_credits_per_minute, LynxceProtocol.formatCredits(it)),
                        style = MaterialTheme.typography.bodySmall,
                        color = palette.secondary,
                    )
                }
            }
            Spacer(Modifier.weight(1f))
            if (ended) {
                EndedPanel(resources, state, recharging, actions)
            } else {
                AnimatedVisibility(state.captions && state.lines.isNotEmpty(), enter = fadeIn(), exit = fadeOut()) {
                    Captions(state.lines, bot.name)
                }
                AnimatedVisibility(showTip, enter = fadeIn(), exit = fadeOut()) {
                    Text(
                        stringResource(R.string.call_headset_tip),
                        style = MaterialTheme.typography.bodySmall,
                        color = palette.secondary,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 32.dp, vertical = 8.dp),
                    )
                }
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 20.dp),
                    horizontalArrangement = Arrangement.SpaceEvenly,
                ) {
                    RoundButton(
                        if (state.muted) Icons.Rounded.MicOff else Icons.Rounded.Mic,
                        stringResource(if (state.muted) R.string.call_unmute else R.string.call_mute),
                        on = state.muted,
                        onClick = actions.onMute,
                    )
                    RoundButton(
                        if (state.speaker) Icons.AutoMirrored.Rounded.VolumeUp else Icons.Rounded.PhoneInTalk,
                        stringResource(if (state.speaker) R.string.call_speaker else R.string.call_earpiece),
                        on = state.speaker,
                        onClick = actions.onSpeaker,
                    )
                    RoundButton(
                        if (state.captions) Icons.Rounded.ClosedCaption else Icons.Rounded.ClosedCaptionDisabled,
                        stringResource(R.string.call_captions),
                        on = state.captions,
                        onClick = actions.onCaptions,
                    )
                    RoundButton(
                        Icons.Rounded.CallEnd,
                        stringResource(R.string.call_hangup),
                        on = false,
                        danger = true,
                        enabled = state.phase != CallPhase.Ending,
                        onClick = actions.onHangup,
                    )
                }
            }
        }
    }
}

@Composable
private fun NetworkBar(state: CallUiState) {
    val text = when {
        state.phase == CallPhase.Reconnecting || state.notice?.code == "reconnecting" -> stringResource(R.string.call_reconnecting)
        state.weakNetwork -> stringResource(R.string.call_poor_network)
        else -> null
    }
    AnimatedVisibility(text != null, enter = fadeIn(), exit = fadeOut()) {
        Banner(text.orEmpty(), WarningAmber)
    }
}

@Composable
private fun Banner(text: String, color: Color) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp), horizontalArrangement = Arrangement.Center) {
        Text(
            text,
            style = MaterialTheme.typography.labelLarge,
            color = Color.Black,
            modifier = Modifier
                .clip(CircleShape)
                .background(color)
                .padding(horizontal = 14.dp, vertical = 6.dp),
        )
    }
}

/** The last lines of both sides; the newest at the bottom. */
@Composable
private fun Captions(lines: List<CaptionLine>, botName: String) {
    val palette = LocalPalette.current
    val list = rememberLazyListState()
    LaunchedEffect(lines.size, lines.lastOrNull()?.text) {
        if (lines.isNotEmpty()) list.scrollToItem(lines.lastIndex)
    }
    LazyColumn(
        state = list,
        modifier = Modifier
            .fillMaxWidth()
            .height(150.dp)
            .padding(horizontal = 24.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp, Alignment.Bottom),
    ) {
        items(lines, key = { (if (it.fromUser) "u:" else "b:") + it.id }) { line ->
            Column(Modifier.fillMaxWidth(), horizontalAlignment = if (line.fromUser) Alignment.End else Alignment.Start) {
                if (!line.fromUser) {
                    Text(botName, style = MaterialTheme.typography.labelSmall, color = palette.secondary)
                }
                Text(
                    line.text,
                    style = MaterialTheme.typography.bodyLarge,
                    color = if (line.final || !line.fromUser) palette.text else palette.secondary,
                    textAlign = if (line.fromUser) TextAlign.End else TextAlign.Start,
                    modifier = if (line.fromUser) {
                        Modifier.clip(RoundedCornerShape(16.dp)).background(palette.surface).padding(horizontal = 12.dp, vertical = 6.dp)
                    } else {
                        Modifier
                    },
                )
            }
        }
    }
}

@Composable
private fun RoundButton(
    icon: ImageVector,
    label: String,
    on: Boolean,
    onClick: () -> Unit,
    danger: Boolean = false,
    enabled: Boolean = true,
) {
    val palette = LocalPalette.current
    val background = when {
        danger -> HangupRed
        on -> palette.text
        else -> palette.raised
    }
    val tint = when {
        danger -> Color.White
        on -> palette.background
        else -> palette.text
    }
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier
                .size(64.dp)
                .clip(CircleShape)
                .background(background)
                .clickable(enabled = enabled, onClick = onClick),
            contentAlignment = Alignment.Center,
        ) {
            Icon(icon, contentDescription = label, tint = tint, modifier = Modifier.size(28.dp))
        }
        Spacer(Modifier.height(6.dp))
        Text(label, style = MaterialTheme.typography.labelMedium, color = palette.secondary)
    }
}

/** "…": switch the voice mid-call. */
@Composable
private fun VoiceMenu(current: String?, voices: List<CallProtocol.Voice>?, enabled: Boolean, actions: CallActions) {
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(
            onClick = {
                actions.onOpenVoices()
                open = true
            },
            enabled = enabled,
        ) {
            Icon(Icons.Rounded.MoreHoriz, contentDescription = stringResource(R.string.call_more))
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            Text(
                stringResource(R.string.call_voice_now),
                style = MaterialTheme.typography.labelMedium,
                color = LocalPalette.current.secondary,
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 6.dp),
            )
            if (voices == null) {
                Box(Modifier.width(200.dp).padding(16.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                }
            }
            voices?.forEach { voice ->
                DropdownMenuItem(
                    text = { Text(voiceLabel(voice)) },
                    trailingIcon = { if (voice.id == current) Icon(Icons.Rounded.Check, contentDescription = null) },
                    onClick = {
                        open = false
                        if (voice.id != current) actions.onVoice(voice.id)
                    },
                )
            }
        }
    }
}

@Composable
private fun EndedPanel(resources: Resources, state: CallUiState, recharging: Boolean, actions: CallActions) {
    val palette = LocalPalette.current
    val credits = state.error?.code == CallProtocol.INSUFFICIENT_CREDITS
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        endText(resources, state)?.let {
            Text(it, style = MaterialTheme.typography.bodyMedium, color = palette.secondary, textAlign = TextAlign.Center)
        }
        if (credits) {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                actions.onRecharge?.let { recharge ->
                    Text(
                        stringResource(R.string.credits_recharge),
                        style = MaterialTheme.typography.labelLarge,
                        color = palette.background,
                        modifier = Modifier
                            .clip(CircleShape)
                            .background(palette.text)
                            .clickable(enabled = !recharging, onClick = recharge)
                            .padding(horizontal = 20.dp, vertical = 10.dp),
                    )
                }
                Text(
                    stringResource(R.string.common_close),
                    style = MaterialTheme.typography.labelLarge,
                    color = palette.text,
                    modifier = Modifier
                        .clip(CircleShape)
                        .background(palette.raised)
                        .clickable(onClick = actions.onClose)
                        .padding(horizontal = 20.dp, vertical = 10.dp),
                )
            }
        }
    }
}

private fun statusText(resources: Resources, state: CallUiState): String = resources.getString(
    when (state.phase) {
        CallPhase.Connecting -> R.string.call_connecting
        CallPhase.Reconnecting -> R.string.call_reconnecting
        CallPhase.Ending -> R.string.call_ending
        CallPhase.Ended -> R.string.call_ended
        CallPhase.Live -> when (state.state) {
            CallState.Listening, CallState.UserSpeaking -> R.string.call_status_listening
            CallState.Thinking -> R.string.call_status_thinking
            CallState.BotSpeaking -> R.string.call_status_speaking
        }
    },
)

private fun noticeText(resources: Resources, notice: io.github.alisonxx.octopbot.call.CallFrame.Notice): String = when (notice.code) {
    "low_balance" -> resources.getString(R.string.call_low_balance, (notice.minutesLeft ?: 1).toInt())
    "time_limit" -> resources.getString(R.string.call_time_limit, ((notice.secondsLeft ?: 60) + 59).toInt() / 60)
    else -> resources.getString(R.string.call_reconnecting)
}

/** Why the call ended, when it wasn't a plain hang-up. */
private fun endText(resources: Resources, state: CallUiState): String? {
    state.error?.let { return callErrorText(resources, it) }
    return when (state.endReason) {
        "balance" -> resources.getString(R.string.call_error_credits)
        "time_limit" -> resources.getString(R.string.call_end_time_limit)
        "timeout" -> resources.getString(R.string.call_end_timeout)
        "error" -> resources.getString(R.string.call_error_network)
        else -> null
    }
}

/** A fatal call error: the server's localized message, else ours for the code. */
fun callErrorText(resources: Resources, error: CallError): String = error.message ?: resources.getString(
    when (error.code) {
        CallProtocol.INSUFFICIENT_CREDITS -> R.string.call_error_credits
        CallProtocol.VOICE_CALL_BUSY -> R.string.call_error_busy
        CallProtocol.AGENT_NOT_FOUND -> R.string.call_error_not_found
        CallProtocol.LYNXCE_ACCOUNT_REQUIRED -> R.string.call_unavailable_account
        CallProtocol.VOICE_CALL_UNAVAILABLE -> R.string.call_unavailable_service
        CallManager.MIC_FAILED -> R.string.call_error_mic
        CallManager.AUTH_FAILED -> R.string.call_error_auth
        else -> R.string.call_error_network
    },
)

/** Why the call button is grey (`unavailable_code`). */
fun callUnavailableText(resources: Resources, code: String?): String = resources.getString(
    when (code) {
        CallProtocol.LYNXCE_ACCOUNT_REQUIRED -> R.string.call_unavailable_account
        CallProtocol.VOICE_CALL_UNAVAILABLE -> R.string.call_unavailable_service
        CallProtocol.AGENT_NOT_RUNNING -> R.string.call_unavailable_agent
        else -> R.string.call_unavailable
    },
)

@Composable
internal fun voiceLabel(voice: CallProtocol.Voice): String {
    val gender = stringResource(if (voice.female) R.string.call_voice_female else R.string.call_voice_male)
    return listOfNotNull(voice.name, voice.style?.takeIf { it.isNotBlank() }, gender).joinToString(" · ")
}

@Preview(showBackground = true, backgroundColor = 0xFF000000, heightDp = 820)
@Composable
private fun CallPreview() {
    OctopTheme(dark = true) {
        val bot = CallBot("chief", "小章鱼", Look.chief)
        CallContent(
            state = CallUiState(
                bot = bot,
                phase = CallPhase.Live,
                startedAt = SystemClock.elapsedRealtime() - 192_000,
                state = CallState.BotSpeaking,
                weakNetwork = true,
                lines = listOf(
                    CaptionLine("u1", true, "这把李白出什么装？", true),
                    CaptionLine("b1", false, "先出暗影战斧，再补一把无尽战刃……", false),
                ),
            ),
            bot = bot,
            level = { 0.4f },
            headsetTip = true,
            voices = null,
            recharging = false,
            actions = CallActions({}, {}, {}, {}, {}, {}, {}, {}, {}),
        )
    }
}
