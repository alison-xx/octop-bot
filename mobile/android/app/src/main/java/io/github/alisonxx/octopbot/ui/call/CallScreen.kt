package io.github.alisonxx.octopbot.ui.call

import android.content.res.Resources
import android.os.SystemClock
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateContentSize
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material.icons.rounded.Bluetooth
import androidx.compose.material.icons.rounded.CallEnd
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Headphones
import androidx.compose.material.icons.rounded.Headset
import androidx.compose.material.icons.rounded.Hearing
import androidx.compose.material.icons.rounded.Info
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import androidx.compose.material.icons.rounded.KeyboardArrowUp
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.MicOff
import androidx.compose.material.icons.rounded.MoreHoriz
import androidx.compose.material.icons.rounded.PhoneInTalk
import androidx.compose.material.icons.rounded.SignalCellularAlt
import androidx.compose.material.icons.rounded.SignalCellularAlt1Bar
import androidx.compose.material.icons.rounded.SignalCellularAlt2Bar
import androidx.compose.material.icons.rounded.Speaker
import androidx.compose.material.icons.rounded.StopCircle
import androidx.compose.material.icons.rounded.Usb
import androidx.compose.material.icons.rounded.Warning
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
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
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import coil3.compose.SubcomposeAsyncImage
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.AppViewModel
import io.github.alisonxx.octopbot.call.AudioRoute
import io.github.alisonxx.octopbot.call.CallBot
import io.github.alisonxx.octopbot.call.CallError
import io.github.alisonxx.octopbot.call.CallFrame
import io.github.alisonxx.octopbot.call.CallManager
import io.github.alisonxx.octopbot.call.CallOverlayRules
import io.github.alisonxx.octopbot.call.CallPrefs
import io.github.alisonxx.octopbot.call.CallPhase
import io.github.alisonxx.octopbot.call.CallProtocol
import io.github.alisonxx.octopbot.call.CallRoutes
import io.github.alisonxx.octopbot.call.CallState
import io.github.alisonxx.octopbot.call.CallTask
import io.github.alisonxx.octopbot.call.CallTaskStatus
import io.github.alisonxx.octopbot.call.CallUiState
import io.github.alisonxx.octopbot.call.CallVoiceCatalog
import io.github.alisonxx.octopbot.call.CaptionLine
import io.github.alisonxx.octopbot.call.RouteKind
import io.github.alisonxx.octopbot.character.BotCharacter
import io.github.alisonxx.octopbot.model.Look
import io.github.alisonxx.octopbot.ui.common.accentOf
import io.github.alisonxx.octopbot.ui.common.openCheckout
import io.github.alisonxx.octopbot.ui.theme.LocalPalette
import io.github.alisonxx.octopbot.ui.theme.OctopTheme
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlin.math.PI
import kotlin.math.sin

private val HangupRed = Color(0xFFFF3B30)
private val WarningAmber = Color(0xFFFFB020)
private val DoneGreen = Color(0xFF34C759)

/** What the call screen can do. */
class CallActions(
    val onMinimize: () -> Unit,
    val onClose: () -> Unit,
    val onMute: () -> Unit,
    /** Speaker ⇄ earpiece (or headset). */
    val onSpeaker: () -> Unit,
    val onRoute: (AudioRoute) -> Unit,
    val onCaptions: () -> Unit,
    val onHangup: () -> Unit,
    val onInterrupt: () -> Unit,
    val onOpenVoices: () -> Unit,
    val onVoice: (String) -> Unit,
    /** Top up after running out of credits; null without a Lynxce wallet. */
    val onRecharge: (() -> Unit)? = null,
    /** Settings → Voice calls (the own key is missing or rejected). */
    val onOpenSettings: (() -> Unit)? = null,
    /** The task chip: stop the running task, or answer one waiting for approval. */
    val onCancelTask: () -> Unit = {},
    val onConfirmTask: (Boolean) -> Unit = {},
)

/** The full-screen call with a Bot; the call itself keeps running when this screen is left. */
@Composable
fun CallScreen(model: AppViewModel, onClose: () -> Unit, onOpenSettings: () -> Unit) {
    val state by CallManager.state.collectAsStateWithLifecycle()
    val pip by CallManager.pictureInPicture.collectAsStateWithLifecycle()
    val catalog by CallVoiceCatalog.catalog.collectAsStateWithLifecycle()
    val recharging by model.recharging.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val server = model.server
    val bot = state.bot
    // Leave once: dismissing the ended call also empties [bot] below.
    var left by remember { mutableStateOf(false) }
    fun leave() {
        if (left) return
        left = true
        onClose()
    }
    LaunchedEffect(bot) { if (bot == null) leave() }
    DisposableEffect(Unit) {
        CallManager.screenVisible.value = true
        onDispose { CallManager.screenVisible.value = false }
    }
    LaunchedEffect(server) { server?.let { CallVoiceCatalog.load(it) } }
    if (bot == null) return

    fun close() {
        leave()
        CallManager.dismiss()
    }
    LaunchedEffect(state.serial, state.phase) {
        if (state.phase != CallPhase.Ended) return@LaunchedEffect
        // Out of credits or a key problem waits for a choice; anything else closes by itself.
        val code = state.error?.code
        if (code != CallProtocol.INSUFFICIENT_CREDITS && !CallProtocol.isKeyError(code)) {
            delay(1_500)
            close()
        }
    }
    // Leaving with back keeps the call going (the notification brings it back).
    BackHandler { if (state.phase == CallPhase.Ended) close() else leave() }
    // The floating window, explained once when the first call connects without the permission.
    val floating by CallPrefs.floatingWindow(context).collectAsStateWithLifecycle()
    val overlayPermitted = rememberOverlayPermitted()
    var explainOverlay by remember { mutableStateOf(false) }
    LaunchedEffect(state.phase == CallPhase.Live) {
        if (state.phase == CallPhase.Live && CallOverlayRules.explain(floating != false, overlayPermitted, CallPrefs.overlayAsked(context))) {
            CallPrefs.setOverlayAsked(context)
            explainOverlay = true
        }
    }
    // Dialogs are windows of their own: in picture-in-picture they would cover the call.
    if (explainOverlay && !pip) {
        OverlayExplainDialog(
            onAllow = {
                explainOverlay = false
                openOverlaySettings(context)
            },
            onLater = { explainOverlay = false },
        )
    }
    val voice = catalog?.voices?.voices?.firstOrNull { it.id == state.voice }
    OctopTheme(accent = accentOf(bot.look)) {
        CallContent(
            state = state,
            bot = bot,
            level = { CallManager.level },
            voiceName = voice?.name,
            voiceAvatar = CallVoiceCatalog.avatar(state.voice),
            voices = catalog?.voices?.voices,
            recharging = recharging,
            pip = pip,
            actions = CallActions(
                onMinimize = ::leave,
                onClose = ::close,
                onMute = CallManager::toggleMute,
                onSpeaker = { CallManager.toggleSpeaker(context) },
                onRoute = { CallManager.setRoute(context, it) },
                onCaptions = CallManager::toggleCaptions,
                onHangup = CallManager::hangup,
                onInterrupt = { if (state.phase == CallPhase.Live && state.state == CallState.BotSpeaking) CallManager.interrupt() },
                onOpenVoices = { if (catalog == null && server != null) scope.launch { CallVoiceCatalog.load(server) } },
                onVoice = { CallManager.changeVoice(it) },
                onRecharge = if (model.creditAccount != null) {
                    { model.recharge { openCheckout(context, it) } }
                } else {
                    null
                },
                onOpenSettings = {
                    close()
                    onOpenSettings()
                },
                onCancelTask = CallManager::cancelTask,
                onConfirmTask = CallManager::confirmTask,
            ),
        )
    }
}

/** The look of the orb around the portrait. */
internal enum class Orb { Dialing, Listening, Hearing, Thinking, Speaking, Quiet }

internal fun orbOf(state: CallUiState): Orb = when {
    state.phase == CallPhase.Connecting -> Orb.Dialing
    state.phase != CallPhase.Live || state.paused -> Orb.Quiet
    state.state == CallState.BotSpeaking -> Orb.Speaking
    state.state == CallState.Thinking -> Orb.Thinking
    state.muted -> Orb.Quiet
    state.state == CallState.UserSpeaking -> Orb.Hearing
    else -> Orb.Listening
}

@Composable
fun CallContent(
    state: CallUiState,
    bot: CallBot,
    level: () -> Float,
    voiceName: String?,
    voiceAvatar: String?,
    voices: List<CallProtocol.Voice>?,
    recharging: Boolean,
    actions: CallActions,
    pip: Boolean = false,
) {
    val palette = LocalPalette.current
    val accent = MaterialTheme.colorScheme.primary
    var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    LaunchedEffect(state.phase) {
        while (state.phase != CallPhase.Ended) {
            now = SystemClock.elapsedRealtime()
            delay(250)
        }
    }
    // The orb follows the voice every frame, read only while drawing so nothing recomposes.
    val halo = remember { mutableFloatStateOf(0f) }
    LaunchedEffect(Unit) {
        while (true) {
            withFrameNanos { }
            halo.floatValue += (level() - halo.floatValue) * 0.25f
        }
    }
    val live by animateFloatAsState(if (state.phase == CallPhase.Live) 1f else 0.45f, tween(600), label = "live")
    var routeSheet by remember { mutableStateOf(false) }
    // Entering picture-in-picture closes the sheet; its scrim would fill the small window.
    LaunchedEffect(pip) { if (pip) routeSheet = false }
    val routeAction = {
        // Speaker ⇄ earpiece flips at once; with a headset around, choose from the list.
        if (state.routes.any { CallRoutes.isHeadset(it.kind) } || state.routes.size > 2) routeSheet = true else actions.onSpeaker()
    }
    Box(
        Modifier
            .fillMaxSize()
            .background(palette.background)
            .background(Brush.radialGradient(listOf(accent.copy(alpha = 0.22f * live), Color.Transparent))),
    ) {
        if (pip) {
            PipContent(state, bot, voiceAvatar, halo, now)
            return@Box
        }
        BoxWithConstraints(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding()) {
            val width = maxWidth
            val height = maxHeight
            val landscape = width > height
            Column(Modifier.fillMaxSize()) {
                TopBar(state, now, voices, actions, onRoutes = { routeSheet = true })
                Banners(state)
                if (landscape) {
                    Row(Modifier.fillMaxWidth().weight(1f), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f).fillMaxHeight(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
                            Portrait(state, bot, voiceName, voiceAvatar, halo, actions, size = minOf(height * 0.42f, 180.dp))
                        }
                        Column(Modifier.weight(1f).fillMaxHeight().padding(end = 12.dp), verticalArrangement = Arrangement.Bottom) {
                            BottomPanel(state, bot, recharging, actions, routeAction, captionsMax = height * 0.4f)
                        }
                    }
                } else {
                    Spacer(Modifier.weight(1f))
                    Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                        Portrait(state, bot, voiceName, voiceAvatar, halo, actions, size = minOf(width * 0.5f, 210.dp))
                    }
                    Spacer(Modifier.weight(1f))
                    BottomPanel(state, bot, recharging, actions, routeAction, captionsMax = height * 0.3f)
                }
            }
        }
    }
    if (routeSheet && !pip) RouteSheet(state.routes, state.route, onPick = { routeSheet = false; actions.onRoute(it) }, onDismiss = { routeSheet = false })
}

@Composable
private fun TopBar(state: CallUiState, now: Long, voices: List<CallProtocol.Voice>?, actions: CallActions, onRoutes: () -> Unit) {
    val palette = LocalPalette.current
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(onClick = actions.onMinimize) {
            Icon(Icons.Rounded.KeyboardArrowDown, contentDescription = stringResource(R.string.call_minimize))
        }
        Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (state.phase == CallPhase.Live || state.phase == CallPhase.Reconnecting) {
                    NetworkIcon(state.network)
                    Spacer(Modifier.width(6.dp))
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
                )
            }
        }
        CallMenu(state.voice, voices, enabled = state.phase == CallPhase.Live, actions, onRoutes, routesEnabled = state.routes.isNotEmpty() && state.phase != CallPhase.Ended)
    }
}

@Composable
private fun NetworkIcon(network: CallProtocol.Network) {
    val (icon, tint, label) = when (network) {
        CallProtocol.Network.Good -> Triple(Icons.Rounded.SignalCellularAlt, Color(0xFF34C759), R.string.call_network_good)
        CallProtocol.Network.Fair -> Triple(Icons.Rounded.SignalCellularAlt2Bar, WarningAmber, R.string.call_network_fair)
        CallProtocol.Network.Poor -> Triple(Icons.Rounded.SignalCellularAlt1Bar, HangupRed, R.string.call_network_poor)
    }
    Icon(icon, contentDescription = stringResource(label), tint = tint, modifier = Modifier.size(16.dp))
}

@Composable
private fun Banners(state: CallUiState) {
    val resources = LocalResources.current
    val text = when {
        state.phase == CallPhase.Ended -> null
        state.paused -> resources.getString(R.string.call_status_paused)
        state.phase == CallPhase.Reconnecting || state.notice?.code == "reconnecting" -> resources.getString(R.string.call_reconnecting)
        state.weakNetwork -> resources.getString(R.string.call_poor_network)
        else -> state.notice?.takeUnless { it.code == "reconnected" }?.let { noticeText(resources, it) }
    }
    AnimatedVisibility(text != null, enter = fadeIn() + expandVertically(), exit = fadeOut() + shrinkVertically()) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp), horizontalArrangement = Arrangement.Center) {
            Text(
                text.orEmpty(),
                style = MaterialTheme.typography.labelLarge,
                color = Color.Black,
                textAlign = TextAlign.Center,
                modifier = Modifier
                    .semantics { liveRegion = LiveRegionMode.Polite }
                    .clip(RoundedCornerShape(18.dp))
                    .background(WarningAmber)
                    .padding(horizontal = 14.dp, vertical = 6.dp),
            )
        }
    }
}

/** The voice's portrait in its orb, the Bot's own avatar as a badge, then the name and what is happening. */
@Composable
private fun Portrait(
    state: CallUiState,
    bot: CallBot,
    voiceName: String?,
    voiceAvatar: String?,
    halo: androidx.compose.runtime.State<Float>,
    actions: CallActions,
    size: Dp,
) {
    val palette = LocalPalette.current
    val resources = LocalResources.current
    val orb = orbOf(state)
    // Connected: the portrait settles in; a cut-in: a quick squeeze so the tap visibly landed.
    val scale = remember { Animatable(0.86f) }
    LaunchedEffect(state.phase == CallPhase.Connecting) {
        scale.animateTo(if (state.phase == CallPhase.Connecting) 0.9f else 1f, spring(dampingRatio = 0.55f, stiffness = 260f))
    }
    LaunchedEffect(state.interrupts) {
        if (state.interrupts == 0) return@LaunchedEffect
        scale.animateTo(0.92f, tween(70))
        scale.animateTo(1f, spring(dampingRatio = 0.4f, stiffness = 500f))
    }
    val stateLabel = stringResource(
        when (orb) {
            Orb.Speaking -> R.string.call_state_speaking
            Orb.Thinking -> R.string.call_state_thinking
            Orb.Hearing -> R.string.call_state_hearing
            else -> R.string.call_state_listening
        },
    )
    val description = if (voiceName != null) stringResource(R.string.call_avatar_description, bot.name, voiceName) else bot.name
    val interruptLabel = stringResource(R.string.call_status_speaking)
    Box(
        Modifier
            .size(size * 1.45f)
            .clickable(
                interactionSource = remember { MutableInteractionSource() },
                indication = null,
                onClick = actions.onInterrupt,
            )
            .semantics(mergeDescendants = true) {
                contentDescription = description
                stateDescription = stateLabel
                if (orb == Orb.Speaking) onClick(label = interruptLabel) { actions.onInterrupt(); true }
            },
        contentAlignment = Alignment.Center,
    ) {
        OrbCanvas(orb, halo, Modifier.size(size * 1.45f))
        Box(Modifier.size(size).scale(scale.value)) {
            Avatar(voiceAvatar, bot, size)
            if (voiceAvatar != null) {
                // Which Bot this is: its own avatar in the corner.
                Box(
                    Modifier
                        .align(Alignment.BottomEnd)
                        .size(size * 0.3f)
                        .clip(CircleShape)
                        .background(palette.raised)
                        .border(3.dp, palette.background, CircleShape),
                    contentAlignment = Alignment.Center,
                ) {
                    BotCharacter(bot.look, size * 0.24f, seed = bot.id)
                }
            }
        }
    }
    Spacer(Modifier.height(12.dp))
    Text(bot.name, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center)
    voiceName?.let {
        Text(it, style = MaterialTheme.typography.bodySmall, color = palette.secondary, textAlign = TextAlign.Center)
    }
    Spacer(Modifier.height(4.dp))
    AnimatedContent(statusText(resources, state), transitionSpec = { fadeIn(tween(220)) togetherWith fadeOut(tween(160)) }, label = "status") { text ->
        Text(
            text,
            style = MaterialTheme.typography.bodyMedium,
            color = palette.secondary,
            textAlign = TextAlign.Center,
            modifier = Modifier.padding(horizontal = 24.dp).semantics { liveRegion = LiveRegionMode.Polite },
        )
    }
}

@Composable
internal fun Avatar(url: String?, bot: CallBot, size: Dp) {
    val palette = LocalPalette.current
    val fallback: @Composable () -> Unit = {
        Box(Modifier.size(size).clip(CircleShape).background(palette.raised), contentAlignment = Alignment.Center) {
            BotCharacter(bot.look, size * 0.78f, seed = bot.id)
        }
    }
    if (url == null) return fallback()
    SubcomposeAsyncImage(
        model = url,
        contentDescription = null,
        contentScale = ContentScale.Crop,
        modifier = Modifier.size(size).clip(CircleShape).background(palette.raised),
        loading = { fallback() },
        error = { fallback() },
    )
}

/** Rings drawn behind the portrait; each state moves differently, and the voice level drives their size. */
@Composable
internal fun OrbCanvas(orb: Orb, halo: androidx.compose.runtime.State<Float>, modifier: Modifier) {
    val accent = MaterialTheme.colorScheme.primary
    val quiet = LocalPalette.current.secondary
    val color by animateColorAsState(if (orb == Orb.Quiet) quiet else accent, tween(400), label = "orb")
    val time = rememberInfiniteTransition(label = "orb-time")
    val t by time.animateFloat(0f, 1f, infiniteRepeatable(tween(2400, easing = LinearEasing), RepeatMode.Restart), label = "t")
    Canvas(modifier) {
        val center = Offset(size.width / 2, size.height / 2)
        val base = size.minDimension / 2 / 1.45f
        val level = halo.value.coerceIn(0f, 1f)
        when (orb) {
            Orb.Dialing -> for (i in 0 until 3) {
                // Ripples spreading out while it rings.
                val p = (t + i / 3f) % 1f
                drawCircle(color.copy(alpha = 0.35f * (1 - p)), radius = base * (1f + 0.42f * p), center = center, style = Stroke(width = 3.dp.toPx()))
            }
            Orb.Listening, Orb.Hearing -> {
                val breathe = 0.5f + 0.5f * sin(2 * PI.toFloat() * t)
                val gain = if (orb == Orb.Hearing) 0.42f else 0.2f
                val grow = 1.05f + 0.03f * breathe + level * gain
                drawCircle(Brush.radialGradient(listOf(color.copy(alpha = 0.28f), Color.Transparent), center, base * grow * 1.25f), radius = base * grow * 1.25f, center = center)
                drawCircle(color.copy(alpha = 0.55f), radius = base * grow, center = center, style = Stroke(width = (2 + level * 5).dp.toPx()))
            }
            Orb.Thinking -> {
                // Two arcs circling: working on it.
                val sweep = 70f
                val r = base * 1.12f
                val topLeft = Offset(center.x - r, center.y - r)
                for (i in 0 until 2) {
                    drawArc(
                        color.copy(alpha = 0.85f - i * 0.35f),
                        startAngle = 360f * t + i * 180f,
                        sweepAngle = sweep,
                        useCenter = false,
                        topLeft = topLeft,
                        size = Size(r * 2, r * 2),
                        style = Stroke(width = 4.dp.toPx(), cap = StrokeCap.Round),
                    )
                }
                drawCircle(color.copy(alpha = 0.12f), radius = base * 1.2f, center = center)
            }
            Orb.Speaking -> {
                // A bright glow with waves riding the Bot's voice.
                drawCircle(Brush.radialGradient(listOf(color.copy(alpha = 0.5f), Color.Transparent), center, base * (1.3f + level * 0.3f)), radius = base * (1.3f + level * 0.3f), center = center)
                for (i in 0 until 3) {
                    val p = (t * 2 + i / 3f) % 1f
                    val r = base * (1.04f + p * (0.2f + level * 0.35f))
                    drawCircle(color.copy(alpha = (0.6f + level * 0.4f) * (1 - p)), radius = r, center = center, style = Stroke(width = 3.dp.toPx()))
                }
            }
            Orb.Quiet -> drawCircle(color.copy(alpha = 0.35f), radius = base * 1.05f, center = center, style = Stroke(width = 2.dp.toPx()))
        }
    }
}

/** Captions, then the controls (or, once ended, why and what next). */
@Composable
private fun ColumnScope.BottomPanel(
    state: CallUiState,
    bot: CallBot,
    recharging: Boolean,
    actions: CallActions,
    onRoute: () -> Unit,
    captionsMax: Dp,
) {
    if (state.phase == CallPhase.Ended) {
        EndedPanel(state, recharging, actions)
        return
    }
    Captions(state.lines, bot.name, expanded = state.captions, onToggle = actions.onCaptions, maxHeight = captionsMax)
    TaskChip(state.task, state.taskPending, actions)
    Controls(state, actions, onRoute)
}

/** What the Bot is doing for this call: progress, a question, or how it went. */
@Composable
private fun TaskChip(task: CallTask?, pending: Boolean, actions: CallActions) {
    val palette = LocalPalette.current
    // Keep the last task on screen while the chip folds away.
    var shown by remember { mutableStateOf(task) }
    if (task != null) shown = task
    AnimatedVisibility(task != null, enter = fadeIn() + expandVertically(), exit = fadeOut() + shrinkVertically()) {
        val current = shown ?: return@AnimatedVisibility
        val summary = current.summary.trim()
        val detail = when (current.status) {
            CallTaskStatus.Running -> current.step.ifBlank { stringResource(R.string.call_task_working) }
            CallTaskStatus.Confirm -> if (summary.isEmpty()) stringResource(R.string.call_task_needs_ok_plain) else stringResource(R.string.call_task_needs_ok, summary)
            CallTaskStatus.Done -> summary.ifEmpty { stringResource(R.string.call_task_done) }
            CallTaskStatus.Failed -> if (summary.isEmpty()) stringResource(R.string.call_task_failed) else stringResource(R.string.call_task_failed_detail, summary)
            CallTaskStatus.Cancelled -> stringResource(R.string.call_task_stopped)
        }
        Column(
            Modifier
                .fillMaxWidth()
                .padding(start = 16.dp, end = 16.dp, top = 10.dp)
                .clip(RoundedCornerShape(20.dp))
                .background(palette.surface.copy(alpha = 0.72f))
                .animateContentSize()
                .padding(start = 14.dp, end = 10.dp, top = 10.dp, bottom = 10.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(22.dp), contentAlignment = Alignment.Center) {
                    when (current.status) {
                        CallTaskStatus.Running -> CircularProgressIndicator(Modifier.size(18.dp), color = MaterialTheme.colorScheme.primary, strokeWidth = 2.dp)
                        CallTaskStatus.Confirm -> Icon(Icons.Rounded.Info, contentDescription = null, tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(20.dp))
                        CallTaskStatus.Done -> Icon(Icons.Rounded.CheckCircle, contentDescription = stringResource(R.string.call_task_done), tint = DoneGreen, modifier = Modifier.size(20.dp))
                        CallTaskStatus.Failed -> Icon(Icons.Rounded.Warning, contentDescription = null, tint = WarningAmber, modifier = Modifier.size(20.dp))
                        CallTaskStatus.Cancelled -> Icon(Icons.Rounded.StopCircle, contentDescription = null, tint = palette.secondary, modifier = Modifier.size(20.dp))
                    }
                }
                Spacer(Modifier.width(10.dp))
                Column(Modifier.weight(1f).semantics(mergeDescendants = true) { liveRegion = LiveRegionMode.Polite }) {
                    Text(current.title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(
                        detail,
                        style = MaterialTheme.typography.bodyMedium,
                        color = palette.secondary,
                        maxLines = if (current.status.finished || current.status == CallTaskStatus.Confirm) 2 else 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                if (current.status == CallTaskStatus.Running) {
                    Spacer(Modifier.width(8.dp))
                    Box(Modifier.alpha(if (pending) 0.5f else 1f)) {
                        PillButton(stringResource(R.string.call_task_stop), filled = false, enabled = !pending, onClick = actions.onCancelTask)
                    }
                }
            }
            if (current.status == CallTaskStatus.Confirm) {
                Row(
                    Modifier.fillMaxWidth().padding(top = 10.dp).alpha(if (pending) 0.5f else 1f),
                    horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.End),
                ) {
                    PillButton(stringResource(R.string.call_task_refuse), filled = false, enabled = !pending, onClick = { actions.onConfirmTask(false) })
                    PillButton(stringResource(R.string.call_task_approve), filled = true, enabled = !pending, onClick = { actions.onConfirmTask(true) })
                }
            }
        }
    }
}

/** Collapsed: the newest line. Expanded: the conversation so far, newest at the bottom. */
@Composable
private fun Captions(lines: List<CaptionLine>, botName: String, expanded: Boolean, onToggle: () -> Unit, maxHeight: Dp) {
    val palette = LocalPalette.current
    val list = rememberLazyListState()
    LaunchedEffect(lines.size, lines.lastOrNull()?.text, expanded) {
        if (expanded && lines.isNotEmpty()) list.animateScrollToItem(lines.lastIndex)
    }
    Column(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp)
            .clip(RoundedCornerShape(20.dp))
            .background(palette.surface.copy(alpha = 0.72f))
            .padding(start = 14.dp, end = 4.dp, top = 4.dp, bottom = 10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.call_captions), style = MaterialTheme.typography.labelMedium, color = palette.secondary, modifier = Modifier.weight(1f))
            IconButton(onClick = onToggle) {
                Icon(
                    if (expanded) Icons.Rounded.KeyboardArrowDown else Icons.Rounded.KeyboardArrowUp,
                    contentDescription = stringResource(if (expanded) R.string.call_captions_collapse else R.string.call_captions_expand),
                    tint = palette.secondary,
                )
            }
        }
        if (lines.isEmpty()) {
            Text(stringResource(R.string.call_captions_waiting), style = MaterialTheme.typography.bodyMedium, color = palette.secondary, modifier = Modifier.padding(end = 10.dp))
        } else if (!expanded) {
            val line = lines.last()
            CaptionText(line, botName, maxLines = 2, modifier = Modifier.padding(end = 10.dp).semantics { liveRegion = LiveRegionMode.Polite })
        } else {
            LazyColumn(
                state = list,
                modifier = Modifier.fillMaxWidth().heightIn(max = maxHeight).padding(end = 10.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                items(lines, key = { (if (it.fromUser) "u:" else "b:") + it.id }) { line -> CaptionText(line, botName) }
            }
        }
    }
}

@Composable
private fun CaptionText(line: CaptionLine, botName: String, modifier: Modifier = Modifier, maxLines: Int = Int.MAX_VALUE) {
    val palette = LocalPalette.current
    Column(modifier.fillMaxWidth(), horizontalAlignment = if (line.fromUser) Alignment.End else Alignment.Start) {
        Text(
            if (line.fromUser) stringResource(R.string.call_card_you) else botName,
            style = MaterialTheme.typography.labelSmall,
            color = palette.secondary,
        )
        Text(
            line.text,
            style = MaterialTheme.typography.bodyLarge,
            color = if (line.final || !line.fromUser) palette.text else palette.secondary,
            textAlign = if (line.fromUser) TextAlign.End else TextAlign.Start,
            maxLines = maxLines,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

/** One hand: mute · hang up (big, centre) · output. */
@Composable
private fun Controls(state: CallUiState, actions: CallActions, onRoute: () -> Unit) {
    val resources = LocalResources.current
    val route = state.route
    val routeName = route?.let { routeName(resources, it) } ?: resources.getString(if (state.speaker) R.string.call_route_speaker else R.string.call_route_earpiece)
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 20.dp),
        horizontalArrangement = Arrangement.SpaceEvenly,
        verticalAlignment = Alignment.Top,
    ) {
        RoundToggle(
            icon = if (state.muted) Icons.Rounded.MicOff else Icons.Rounded.Mic,
            label = stringResource(if (state.muted) R.string.call_unmute else R.string.call_mute),
            semanticsLabel = stringResource(R.string.call_mute),
            on = state.muted,
            onClick = actions.onMute,
            enabled = state.phase != CallPhase.Ending,
        )
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            val label = stringResource(R.string.call_hangup)
            Box(
                Modifier
                    .size(78.dp)
                    .clip(CircleShape)
                    .background(HangupRed.copy(alpha = if (state.phase == CallPhase.Ending) 0.5f else 1f))
                    .clickable(enabled = state.phase != CallPhase.Ending, role = Role.Button, onClickLabel = label, onClick = actions.onHangup)
                    .semantics { contentDescription = label },
                contentAlignment = Alignment.Center,
            ) {
                Icon(Icons.Rounded.CallEnd, contentDescription = null, tint = Color.White, modifier = Modifier.size(34.dp))
            }
            Spacer(Modifier.height(6.dp))
            Text(label, style = MaterialTheme.typography.labelMedium, color = LocalPalette.current.secondary, modifier = Modifier.clearAndSetSemantics { })
        }
        RoundButton(
            icon = routeIcon(route?.kind ?: if (state.speaker) RouteKind.Speaker else RouteKind.Earpiece),
            label = routeName,
            description = stringResource(R.string.call_route_current, routeName),
            on = state.speaker,
            onClick = onRoute,
            enabled = state.phase != CallPhase.Ending,
        )
    }
}

@Composable
private fun RoundToggle(icon: ImageVector, label: String, semanticsLabel: String, on: Boolean, onClick: () -> Unit, enabled: Boolean) {
    val palette = LocalPalette.current
    val resources = LocalResources.current
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier
                .size(64.dp)
                .clip(CircleShape)
                .background(if (on) palette.text else palette.raised)
                .toggleable(value = on, enabled = enabled, role = Role.Switch, onValueChange = { onClick() })
                .semantics {
                    contentDescription = semanticsLabel
                    stateDescription = resources.getString(if (on) R.string.call_status_muted else R.string.call_status_listening)
                },
            contentAlignment = Alignment.Center,
        ) {
            Icon(icon, contentDescription = null, tint = if (on) palette.background else palette.text, modifier = Modifier.size(28.dp))
        }
        Spacer(Modifier.height(6.dp))
        Text(label, style = MaterialTheme.typography.labelMedium, color = palette.secondary, modifier = Modifier.clearAndSetSemantics { })
    }
}

@Composable
private fun RoundButton(icon: ImageVector, label: String, description: String, on: Boolean, onClick: () -> Unit, enabled: Boolean) {
    val palette = LocalPalette.current
    Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.widthIn(max = 104.dp)) {
        Box(
            Modifier
                .size(64.dp)
                .clip(CircleShape)
                .background(if (on) palette.text else palette.raised)
                .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
                .semantics { contentDescription = description },
            contentAlignment = Alignment.Center,
        ) {
            Icon(icon, contentDescription = null, tint = if (on) palette.background else palette.text, modifier = Modifier.size(28.dp))
        }
        Spacer(Modifier.height(6.dp))
        Text(
            label,
            style = MaterialTheme.typography.labelMedium,
            color = palette.secondary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.clearAndSetSemantics { },
        )
    }
}

fun routeIcon(kind: RouteKind): ImageVector = when (kind) {
    RouteKind.Speaker -> Icons.AutoMirrored.Rounded.VolumeUp
    RouteKind.Earpiece -> Icons.Rounded.PhoneInTalk
    RouteKind.Wired -> Icons.Rounded.Headset
    RouteKind.Bluetooth -> Icons.Rounded.Bluetooth
    RouteKind.Usb -> Icons.Rounded.Usb
    RouteKind.HearingAid -> Icons.Rounded.Hearing
    RouteKind.Other -> Icons.Rounded.Speaker
}

/** "扬声器", "听筒", "有线耳机", or the headset's own name. */
fun routeName(resources: Resources, route: AudioRoute): String =
    CallRoutes.productLabel(route, android.os.Build.MODEL) ?: resources.getString(
        when (route.kind) {
            RouteKind.Speaker -> R.string.call_route_speaker
            RouteKind.Earpiece -> R.string.call_route_earpiece
            RouteKind.Wired -> R.string.call_route_wired
            RouteKind.Bluetooth -> R.string.call_route_bluetooth
            RouteKind.Usb -> R.string.call_route_usb
            RouteKind.HearingAid -> R.string.call_route_hearing
            RouteKind.Other -> R.string.call_route_other
        },
    )

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun RouteSheet(routes: List<AudioRoute>, current: AudioRoute?, onPick: (AudioRoute) -> Unit, onDismiss: () -> Unit) {
    val palette = LocalPalette.current
    val resources = LocalResources.current
    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = palette.surface) {
        Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(bottom = 12.dp)) {
            Text(stringResource(R.string.call_route_title), style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(horizontal = 24.dp, vertical = 8.dp))
            routes.forEachIndexed { index, route ->
                if (index > 0) HorizontalDivider(Modifier.padding(start = 64.dp), color = palette.hairline)
                val selected = route.id == current?.id
                val name = routeName(resources, route)
                val selectedLabel = stringResource(R.string.call_voice_selected)
                Row(
                    Modifier
                        .fillMaxWidth()
                        .clickable(role = Role.RadioButton) { onPick(route) }
                        .semantics { if (selected) stateDescription = selectedLabel }
                        .padding(horizontal = 24.dp, vertical = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(routeIcon(route.kind), contentDescription = null, tint = if (selected) MaterialTheme.colorScheme.primary else palette.text)
                    Spacer(Modifier.width(16.dp))
                    Text(name, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
                    if (selected) Icon(Icons.Rounded.Check, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
                }
            }
        }
    }
}

/** "…": switch the voice mid-call, or pick an output. */
@Composable
private fun CallMenu(current: String?, voices: List<CallProtocol.Voice>?, enabled: Boolean, actions: CallActions, onRoutes: () -> Unit, routesEnabled: Boolean) {
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(
            onClick = {
                actions.onOpenVoices()
                open = true
            },
            enabled = enabled || routesEnabled,
        ) {
            Icon(Icons.Rounded.MoreHoriz, contentDescription = stringResource(R.string.call_more))
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            if (routesEnabled) {
                DropdownMenuItem(
                    text = { Text(stringResource(R.string.call_route_title)) },
                    leadingIcon = { Icon(Icons.Rounded.Headphones, contentDescription = null) },
                    onClick = {
                        open = false
                        onRoutes()
                    },
                )
                HorizontalDivider()
            }
            if (!enabled) return@DropdownMenu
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
                    leadingIcon = { VoiceAvatar(voice, 28.dp) },
                    trailingIcon = { if (voice.id == current) Icon(Icons.Rounded.Check, contentDescription = stringResource(R.string.call_voice_selected)) },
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
private fun EndedPanel(state: CallUiState, recharging: Boolean, actions: CallActions) {
    val palette = LocalPalette.current
    val resources = LocalResources.current
    val credits = state.error?.code == CallProtocol.INSUFFICIENT_CREDITS
    val keyProblem = CallProtocol.isKeyError(state.error?.code)
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 24.dp, vertical = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        endText(resources, state)?.let {
            Text(
                it,
                style = MaterialTheme.typography.bodyMedium,
                color = palette.secondary,
                textAlign = TextAlign.Center,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
            )
        }
        if (credits || keyProblem) {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                val primary = if (credits) actions.onRecharge else actions.onOpenSettings
                primary?.let { go ->
                    PillButton(
                        stringResource(if (credits) R.string.credits_recharge else R.string.call_open_settings),
                        filled = true,
                        enabled = !(credits && recharging),
                        onClick = go,
                    )
                }
                PillButton(stringResource(R.string.common_close), filled = false, onClick = actions.onClose)
            }
        }
    }
}

@Composable
internal fun PillButton(text: String, filled: Boolean, enabled: Boolean = true, onClick: () -> Unit) {
    val palette = LocalPalette.current
    Text(
        text,
        style = MaterialTheme.typography.labelLarge,
        color = if (filled) palette.background else palette.text,
        textAlign = TextAlign.Center,
        modifier = Modifier
            .clip(CircleShape)
            .background(if (filled) palette.text else palette.raised)
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .heightIn(min = 44.dp)
            .padding(horizontal = 20.dp, vertical = 11.dp),
    )
}

/** Picture-in-picture: the portrait, what is happening and the timer. */
@Composable
private fun PipContent(state: CallUiState, bot: CallBot, voiceAvatar: String?, halo: androidx.compose.runtime.State<Float>, now: Long) {
    val palette = LocalPalette.current
    val resources = LocalResources.current
    Column(Modifier.fillMaxSize().padding(8.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
        Box(contentAlignment = Alignment.Center) {
            OrbCanvas(orbOf(state), halo, Modifier.size(96.dp))
            Avatar(voiceAvatar, bot, 64.dp)
        }
        Text(CallProtocol.clock(state.seconds(now)), style = MaterialTheme.typography.labelLarge.copy(fontFeatureSettings = "tnum"), fontWeight = FontWeight.SemiBold)
        Text(statusText(resources, state), style = MaterialTheme.typography.labelSmall, color = palette.secondary, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

private fun statusText(resources: Resources, state: CallUiState): String = resources.getString(
    when (state.phase) {
        CallPhase.Connecting -> R.string.call_connecting
        CallPhase.Reconnecting -> R.string.call_reconnecting
        CallPhase.Ending -> R.string.call_ending
        CallPhase.Ended -> R.string.call_ended
        CallPhase.Live -> when {
            state.paused -> R.string.call_status_paused
            state.state == CallState.BotSpeaking -> R.string.call_status_speaking
            state.state == CallState.Thinking -> R.string.call_status_thinking
            state.muted -> R.string.call_status_muted
            state.state == CallState.UserSpeaking -> R.string.call_status_hearing
            else -> R.string.call_status_listening
        }
    },
)

private fun noticeText(resources: Resources, notice: CallFrame.Notice): String = when (notice.code) {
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

/** A fatal call error: ours for the key problems (they must say it is the key), else the server's message. */
fun callErrorText(resources: Resources, error: CallError): String {
    when (error.code) {
        CallProtocol.VOICE_CALL_KEY_REQUIRED -> return resources.getString(R.string.call_error_key_required)
        CallProtocol.VOICE_CALL_KEY_INVALID -> return resources.getString(R.string.call_error_key_invalid)
        CallProtocol.VOICE_CALL_KEY_NO_BALANCE -> return resources.getString(R.string.call_error_key_no_balance)
    }
    return error.message ?: resources.getString(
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
}

/** Why the call button is grey (`unavailable_code`). */
fun callUnavailableText(resources: Resources, code: String?): String = resources.getString(
    when (code) {
        CallProtocol.LYNXCE_ACCOUNT_REQUIRED -> R.string.call_unavailable_account
        CallProtocol.VOICE_CALL_UNAVAILABLE -> R.string.call_unavailable_service
        CallProtocol.AGENT_NOT_RUNNING -> R.string.call_unavailable_agent
        CallProtocol.VOICE_CALL_KEY_REQUIRED -> R.string.call_key_required_title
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
                lines = listOf(
                    CaptionLine("u1", true, "这把李白出什么装？", true),
                    CaptionLine("b1", false, "先出暗影战斧，再补一把无尽战刃……", false),
                ),
            ),
            bot = bot,
            level = { 0.4f },
            voiceName = "安倩",
            voiceAvatar = null,
            voices = null,
            recharging = false,
            actions = CallActions({}, {}, {}, {}, {}, {}, {}, {}, {}, {}),
        )
    }
}
