package io.github.alisonxx.octopbot.ui.call

import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.PixelFormat
import android.os.Build
import android.os.SystemClock
import android.view.Gravity
import android.view.MotionEvent
import android.view.ViewConfiguration
import android.view.WindowInsets
import android.view.WindowManager
import android.view.animation.DecelerateInterpolator
import android.widget.FrameLayout
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.CallEnd
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.MicOff
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.onLongClick
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.setViewTreeLifecycleOwner
import androidx.savedstate.SavedStateRegistry
import androidx.savedstate.SavedStateRegistryController
import androidx.savedstate.SavedStateRegistryOwner
import androidx.savedstate.setViewTreeSavedStateRegistryOwner
import coil3.compose.SubcomposeAsyncImage
import coil3.request.ImageRequest
import coil3.request.allowHardware
import io.github.alisonxx.octopbot.MainActivity
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.AppLocale
import io.github.alisonxx.octopbot.call.CallManager
import io.github.alisonxx.octopbot.character.BotCharacter
import io.github.alisonxx.octopbot.call.CallOverlayRules
import io.github.alisonxx.octopbot.call.CallPhase
import io.github.alisonxx.octopbot.call.CallProtocol
import io.github.alisonxx.octopbot.call.CallVoiceCatalog
import io.github.alisonxx.octopbot.ui.theme.LocalPalette
import io.github.alisonxx.octopbot.ui.theme.OctopTheme
import kotlinx.coroutines.delay

/**
 * The small call window over other apps (WeChat / 豆包 style), owned by the call service: the voice portrait with
 * the listening / thinking / speaking rings, the timer and an "执行中" badge. Drag it anywhere and it settles on
 * the nearer edge; tap returns to the call; long-press shows mute and hang up.
 */
internal class CallFloatingWindow(private val context: Context) : LifecycleOwner, SavedStateRegistryOwner {
    private val registry = LifecycleRegistry(this)
    private val saved = SavedStateRegistryController.create(this)
    override val lifecycle: Lifecycle get() = registry
    override val savedStateRegistry: SavedStateRegistry get() = saved.savedStateRegistry

    private val windows = context.getSystemService(WindowManager::class.java)
    private val density = context.resources.displayMetrics.density
    private var frame: DragFrame? = null
    private var settle: ValueAnimator? = null
    private val params = WindowManager.LayoutParams(
        WindowManager.LayoutParams.WRAP_CONTENT,
        WindowManager.LayoutParams.WRAP_CONTENT,
        WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
        // Never takes the keyboard or the back key from the app underneath. Hardware-accelerated: a service's
        // window would otherwise draw in software, which cannot draw Coil's hardware bitmaps.
        WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
            WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
        PixelFormat.TRANSLUCENT,
    ).apply {
        gravity = Gravity.TOP or Gravity.START
        if (Build.VERSION.SDK_INT >= 28) layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        title = "Octop call"
    }

    init {
        saved.performAttach()
        saved.performRestore(null)
        registry.currentState = Lifecycle.State.CREATED
    }

    val showing: Boolean get() = frame != null

    /** False when the system refused the window (permission withdrawn); the notification still has the call. */
    fun show(): Boolean {
        if (frame != null) return true
        val resources = AppLocale.resources(context)
        val labels = Labels(
            working = resources.getString(R.string.call_float_working),
            mute = resources.getString(R.string.call_mute),
            unmute = resources.getString(R.string.call_unmute),
            hangup = resources.getString(R.string.call_hangup),
            description = resources.getString(R.string.call_float_description),
            open = resources.getString(R.string.call_float_open),
            more = resources.getString(R.string.call_float_more),
        )
        val compose = ComposeView(context).apply {
            setContent {
                OctopTheme {
                    FloatingCall(labels, onOpen = ::openCall, onMute = { CallManager.toggleMute() }, onHangup = { CallManager.hangup() })
                }
            }
        }
        // Compose finds its lifecycle on the window's root view, which is the drag frame.
        val holder = DragFrame(context).apply {
            setViewTreeLifecycleOwner(this@CallFloatingWindow)
            setViewTreeSavedStateRegistryOwner(this@CallFloatingWindow)
            addView(compose)
        }
        if (spot == null) {
            val (w, h, _, _) = screen()
            spot = CallOverlayRules.Spot(w, (h * 0.28f).toInt()) // right edge, upper third; snapped on first layout
        }
        params.x = spot!!.x
        params.y = spot!!.y
        if (runCatching { windows.addView(holder, params) }.isFailure) return false
        frame = holder
        registry.currentState = Lifecycle.State.RESUMED
        holder.post { settle(animate = false) }
        return true
    }

    fun hide() {
        settle?.cancel()
        frame?.let { runCatching { windows.removeView(it) } }
        frame = null
        if (registry.currentState.isAtLeast(Lifecycle.State.CREATED)) registry.currentState = Lifecycle.State.CREATED
    }

    fun destroy() {
        hide()
        registry.currentState = Lifecycle.State.DESTROYED
    }

    /** After a rotation: back onto the nearer edge of the new screen. */
    fun resettle() {
        frame?.post { settle(animate = false) }
    }

    private fun openCall() {
        val intent = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(MainActivity.EXTRA_CALL, true)
        runCatching { context.startActivity(intent) }
    }

    private data class Screen(val width: Int, val height: Int, val top: Int, val bottom: Int)

    private fun screen(): Screen {
        if (Build.VERSION.SDK_INT >= 30) {
            val metrics = windows.currentWindowMetrics
            val bars = metrics.windowInsets.getInsetsIgnoringVisibility(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
            return Screen(metrics.bounds.width(), metrics.bounds.height(), bars.top, bars.bottom)
        }
        val dm = context.resources.displayMetrics
        return Screen(dm.widthPixels, dm.heightPixels, (24 * density).toInt(), (48 * density).toInt())
    }

    private fun settle(animate: Boolean) {
        val view = frame ?: return
        val s = screen()
        val target = CallOverlayRules.snap(params.x, params.y, view.width, view.height, s.width, s.height, (8 * density).toInt(), s.top, s.bottom)
        spot = target
        settle?.cancel()
        if (!animate) {
            move(target.x, target.y)
            return
        }
        val fromX = params.x
        val fromY = params.y
        settle = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 220
            interpolator = DecelerateInterpolator()
            addUpdateListener {
                val f = it.animatedValue as Float
                move((fromX + (target.x - fromX) * f).toInt(), (fromY + (target.y - fromY) * f).toInt())
            }
            start()
        }
    }

    private fun move(x: Int, y: Int) {
        val view = frame ?: return
        params.x = x
        params.y = y
        runCatching { windows.updateViewLayout(view, params) }
    }

    /**
     * Moves the window with the finger in screen coordinates (the window moves under the finger, so local ones
     * would wobble). A touch that never passes the slop goes to the content as a tap or long-press.
     */
    private inner class DragFrame(context: Context) : FrameLayout(context) {
        private val slop = ViewConfiguration.get(context).scaledTouchSlop
        private var downX = 0f
        private var downY = 0f
        private var startX = 0
        private var startY = 0
        private var dragging = false

        @SuppressLint("ClickableViewAccessibility")
        override fun dispatchTouchEvent(event: MotionEvent): Boolean {
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    settle?.cancel()
                    downX = event.rawX
                    downY = event.rawY
                    startX = params.x
                    startY = params.y
                    dragging = false
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = event.rawX - downX
                    val dy = event.rawY - downY
                    if (!dragging && dx * dx + dy * dy > slop * slop) {
                        dragging = true
                        // The content stops seeing this touch: no tap or long-press after a drag.
                        val cancel = MotionEvent.obtain(event).apply { action = MotionEvent.ACTION_CANCEL }
                        super.dispatchTouchEvent(cancel)
                        cancel.recycle()
                    }
                    if (dragging) {
                        move(startX + dx.toInt(), startY + dy.toInt())
                        return true
                    }
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> if (dragging) {
                    dragging = false
                    settle(animate = true)
                    return true
                }
            }
            return super.dispatchTouchEvent(event)
        }

        override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
            super.onSizeChanged(w, h, oldw, oldh)
            // Expanding near the bottom edge would push the buttons off screen.
            if (oldh != 0) post { settle(animate = true) }
        }
    }

    private data class Labels(
        val working: String,
        val mute: String,
        val unmute: String,
        val hangup: String,
        val description: String,
        val open: String,
        val more: String,
    )

    companion object {
        /** Where the window last rested, so it comes back to the same place during this process. */
        private var spot: CallOverlayRules.Spot? = null
    }

    @Composable
    private fun FloatingCall(labels: Labels, onOpen: () -> Unit, onMute: () -> Unit, onHangup: () -> Unit) {
        val state by CallManager.state.collectAsStateWithLifecycle()
        val catalog by CallVoiceCatalog.catalog.collectAsStateWithLifecycle()
        val bot = state.bot ?: return
        val palette = LocalPalette.current
        val url = catalog?.avatars?.get(state.voice)
        var expanded by remember { mutableStateOf(false) }
        var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
        LaunchedEffect(Unit) {
            while (true) {
                now = SystemClock.elapsedRealtime()
                delay(500)
            }
        }
        // Folds the buttons away again after a while, so the window stays small over a game.
        LaunchedEffect(expanded) {
            if (expanded) {
                delay(5_000)
                expanded = false
            }
        }
        val halo = remember { mutableFloatStateOf(0f) }
        LaunchedEffect(Unit) {
            while (true) {
                withFrameNanos { }
                halo.floatValue += (CallManager.level - halo.floatValue) * 0.25f
            }
        }
        val clock = CallProtocol.clock(state.seconds(now))
        Column(
            Modifier
                .padding(6.dp)
                .shadow(8.dp, RoundedCornerShape(22.dp))
                .clip(RoundedCornerShape(22.dp))
                .background(palette.surface)
                .border(1.dp, palette.hairline, RoundedCornerShape(22.dp))
                .semantics(mergeDescendants = !expanded) {
                    contentDescription = labels.description.format(clock)
                    onClick(label = labels.open) { onOpen(); true }
                    onLongClick(label = labels.more) { expanded = !expanded; true }
                }
                .pointerInput(Unit) { detectTapGestures(onTap = { onOpen() }, onLongPress = { expanded = !expanded }) }
                .padding(horizontal = 6.dp, vertical = 6.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Box(contentAlignment = Alignment.Center) {
                OrbCanvas(orbOf(state), halo, Modifier.size(62.dp))
                SoftwareAvatar(url, bot)
                if (state.working) {
                    Text(
                        labels.working,
                        color = MaterialTheme.colorScheme.onPrimary,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.SemiBold,
                        maxLines = 1,
                        modifier = Modifier
                            .align(Alignment.TopCenter)
                            .clip(RoundedCornerShape(50))
                            .background(MaterialTheme.colorScheme.primary)
                            .padding(horizontal = 5.dp, vertical = 1.dp),
                    )
                }
            }
            Text(
                if (state.phase == CallPhase.Reconnecting) "···" else clock,
                style = MaterialTheme.typography.labelMedium.copy(fontFeatureSettings = "tnum"),
                fontWeight = FontWeight.SemiBold,
                color = palette.text,
            )
            AnimatedVisibility(expanded) {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Spacer(Modifier.height(2.dp))
                    SmallButton(
                        icon = { Icon(if (state.muted) Icons.Rounded.MicOff else Icons.Rounded.Mic, null, tint = if (state.muted) Color.White else palette.text, modifier = Modifier.size(18.dp)) },
                        background = if (state.muted) palette.text.copy(alpha = 0.75f) else palette.raised,
                        label = if (state.muted) labels.unmute else labels.mute,
                        onClick = onMute,
                    )
                    SmallButton(
                        icon = { Icon(Icons.Rounded.CallEnd, null, tint = Color.White, modifier = Modifier.size(18.dp)) },
                        background = HangupRed,
                        label = labels.hangup,
                        onClick = onHangup,
                    )
                }
            }
        }
    }

    /**
     * The portrait without hardware bitmaps: an overlay window can be drawn in software (for a moment when the
     * app comes back), and a hardware bitmap there would crash the process and with it the call.
     */
    @Composable
    private fun SoftwareAvatar(url: String?, bot: io.github.alisonxx.octopbot.call.CallBot) {
        val palette = LocalPalette.current
        val size = 44.dp
        val fallback: @Composable () -> Unit = {
            Box(Modifier.size(size).clip(CircleShape).background(palette.raised), contentAlignment = Alignment.Center) {
                BotCharacter(bot.look, size * 0.78f, seed = bot.id)
            }
        }
        if (url == null) return fallback()
        val request = remember(url) { ImageRequest.Builder(context).data(url).allowHardware(false).build() }
        SubcomposeAsyncImage(
            model = request,
            contentDescription = null,
            contentScale = ContentScale.Crop,
            modifier = Modifier.size(size).clip(CircleShape).background(palette.raised),
            loading = { fallback() },
            error = { fallback() },
        )
    }

    @Composable
    private fun SmallButton(icon: @Composable () -> Unit, background: Color, label: String, onClick: () -> Unit) {
        Box(
            Modifier
                .size(36.dp)
                .clip(CircleShape)
                .background(background)
                .semantics { contentDescription = label }
                .clickable(role = Role.Button, onClick = onClick),
            contentAlignment = Alignment.Center,
        ) { icon() }
    }

    private val HangupRed = Color(0xFFFF3B30)
}
