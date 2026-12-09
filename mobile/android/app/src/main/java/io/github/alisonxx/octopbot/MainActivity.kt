package io.github.alisonxx.octopbot

import android.app.PendingIntent
import android.app.PictureInPictureParams
import android.app.RemoteAction
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.drawable.Icon
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.util.Rational
import androidx.appcompat.app.AppCompatActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import io.github.alisonxx.octopbot.app.AppViewModel
import androidx.lifecycle.lifecycleScope
import io.github.alisonxx.octopbot.app.AppLocale
import io.github.alisonxx.octopbot.call.CallManager
import io.github.alisonxx.octopbot.call.CallOverlayRules
import io.github.alisonxx.octopbot.call.CallPhase
import io.github.alisonxx.octopbot.call.CallPrefs
import io.github.alisonxx.octopbot.call.CallService
import io.github.alisonxx.octopbot.net.EnterpriseLogin
import io.github.alisonxx.octopbot.ui.OctopBotApp
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

data class NotificationChat(val botId: String, val threadId: String?)

internal fun isRechargeReturn(url: String?) = url == "octop-bot://recharge/done"

/** AppCompat so per-app language and the appearance setting apply live on every supported Android. */
class MainActivity : AppCompatActivity() {
    private val model: AppViewModel by viewModels()
    /** A Bot to open, from a reply notification. */
    private val openBot = MutableStateFlow<NotificationChat?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        // Shown until the first frame only. The Compose launch screen below draws the same art in the same place,
        // so the system splash goes away at once instead of fading its icon out.
        installSplashScreen().setOnExitAnimationListener { it.remove() }
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        handleLaunchIntent(intent)
        setContent { OctopBotApp(model, openBot) }
        watchPictureInPicture()
    }

    // Picture-in-picture for the call screen: Home (or a game opening on top) shrinks the call to a small window.
    // When the floating call window (CallService) can show, it takes over and picture-in-picture stays off.

    private val pipSupported by lazy { packageManager.hasSystemFeature(PackageManager.FEATURE_PICTURE_IN_PICTURE) }
    @Volatile private var pipWanted = false
    /** "Display over other apps", checked again whenever the app comes back (the user may have just granted it). */
    private val overlayPermitted = MutableStateFlow(false)

    override fun onResume() {
        super.onResume()
        overlayPermitted.value = Settings.canDrawOverlays(this)
    }

    private fun watchPictureInPicture() {
        if (!pipSupported) return
        lifecycleScope.launch {
            combine(CallManager.screenVisible, CallManager.state, CallPrefs.floatingWindow(this@MainActivity), overlayPermitted) { visible, call, floating, permitted ->
                (visible && call.active && CallOverlayRules.pictureInPicture(floating != false, permitted)) to call.muted
            }
                .distinctUntilChanged()
                .collect { (wanted, muted) ->
                    pipWanted = wanted
                    runCatching { setPictureInPictureParams(pipParams(wanted, muted)) }
                }
        }
        // A call that ends inside the small window takes the window away with it (else it shows the chat).
        lifecycleScope.launch {
            CallManager.state.map { it.phase == CallPhase.Ended }.distinctUntilChanged().collect { ended ->
                if (ended && isInPictureInPictureMode) moveTaskToBack(false)
            }
        }
    }

    private fun pipParams(enabled: Boolean, muted: Boolean): PictureInPictureParams {
        val resources = AppLocale.resources(this)
        fun action(icon: Int, label: Int, action: String, code: Int) = RemoteAction(
            Icon.createWithResource(this, icon),
            resources.getString(label),
            resources.getString(label),
            PendingIntent.getService(this, code, Intent(this, CallService::class.java).setAction(action), PendingIntent.FLAG_IMMUTABLE),
        )
        return PictureInPictureParams.Builder()
            .setAspectRatio(Rational(3, 4))
            .setActions(
                if (!enabled) emptyList() else listOf(
                    action(if (muted) R.drawable.ic_call_mic_off else R.drawable.ic_call_mic, if (muted) R.string.call_unmute else R.string.call_mute, CallService.ACTION_MUTE, 12),
                    action(R.drawable.ic_call_end, R.string.call_hangup, CallService.ACTION_HANGUP, 11),
                ),
            )
            .apply { if (Build.VERSION.SDK_INT >= 31) setAutoEnterEnabled(enabled).setSeamlessResizeEnabled(false) }
            .build()
    }

    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        // Android 12+ enters by itself (auto-enter); older versions are asked here.
        if (pipSupported && pipWanted && Build.VERSION.SDK_INT < 31) {
            runCatching { enterPictureInPictureMode(pipParams(true, CallManager.state.value.muted)) }
        }
    }

    override fun onPictureInPictureModeChanged(isInPictureInPictureMode: Boolean, newConfig: Configuration) {
        super.onPictureInPictureModeChanged(isInPictureInPictureMode, newConfig)
        CallManager.pictureInPicture.value = isInPictureInPictureMode
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleLaunchIntent(intent)
    }

    private fun handleLaunchIntent(intent: Intent) {
        if (intent.action == Intent.ACTION_VIEW) {
            if (isRechargeReturn(intent.dataString)) model.appResumed(explicitReturn = true)
            if (EnterpriseLogin.isReturn(intent.dataString)) EnterpriseLogin.returns.value = intent.dataString
            return
        }
        // The ongoing-call notification: back to the call screen.
        if (intent.getBooleanExtra(EXTRA_CALL, false)) {
            CallManager.showRequests.value = true
            return
        }
        notificationChat(intent)?.let { openBot.value = it }
    }

    private fun notificationChat(intent: Intent): NotificationChat? =
        intent.getStringExtra(EXTRA_BOT)?.let { NotificationChat(it, intent.getStringExtra(EXTRA_THREAD)) }

    companion object {
        const val EXTRA_THREAD = "io.github.alisonxx.octopbot.THREAD"
        const val EXTRA_BOT = "io.github.alisonxx.octopbot.BOT"
        const val EXTRA_CALL = "io.github.alisonxx.octopbot.CALL"
    }
}
