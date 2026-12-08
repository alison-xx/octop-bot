package io.github.alisonxx.octopbot.call

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.os.Build
import android.os.IBinder
import android.provider.Settings
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.Person
import androidx.core.app.ServiceCompat
import androidx.core.graphics.drawable.IconCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.ProcessLifecycleOwner
import io.github.alisonxx.octopbot.MainActivity
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.AppLocale
import io.github.alisonxx.octopbot.character.characterBitmap
import io.github.alisonxx.octopbot.ui.call.CallFloatingWindow
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/**
 * Keeps a call alive in the background: a microphone foreground service with an ongoing-call notification
 * (Bot, timer, mute and hang up; visible on the lock screen). The call itself lives in [CallManager].
 */
class CallService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var avatar: Pair<String, Bitmap>? = null
    private var foreground = false
    private var overlay: CallFloatingWindow? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_START -> {
                // Android requires startForeground soon after startForegroundService, before any real work.
                val type = if (Build.VERSION.SDK_INT >= 30) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0
                val started = runCatching {
                    ServiceCompat.startForeground(this, NOTIFICATION_ID, notification(CallManager.state.value), type)
                }
                if (started.isFailure) {
                    // Not allowed (no microphone permission, or the app was not visible). A service started with
                    // startForegroundService that stops without entering the foreground crashes the app, so enter
                    // it briefly with a type that needs no permission, then leave and end the call.
                    val fallback = if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SHORT_SERVICE else 0
                    runCatching { ServiceCompat.startForeground(this, NOTIFICATION_ID, notification(CallManager.state.value), fallback) }
                    ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
                    CallManager.startFailed()
                    stopSelf()
                    return START_NOT_STICKY
                }
                if (!foreground) {
                    foreground = true
                    watch()
                    watchOverlay()
                }
                CallManager.begin(this)
            }
            ACTION_HANGUP, ACTION_MUTE -> {
                // A stale button (small window, old notification) after the call: nothing to do, don't linger.
                if (!foreground) {
                    stopSelf()
                    return START_NOT_STICKY
                }
                if (intent?.action == ACTION_HANGUP) CallManager.hangup() else CallManager.toggleMute()
            }
        }
        return START_NOT_STICKY
    }

    private fun watch() {
        scope.launch {
            CallManager.state
                .map { NotificationKey(it.bot, it.phase, it.muted, it.startedAtWall) }
                .distinctUntilChanged()
                .collect { key ->
                    if (key.phase == CallPhase.Ended) {
                        ServiceCompat.stopForeground(this@CallService, ServiceCompat.STOP_FOREGROUND_REMOVE)
                        stopSelf()
                    } else {
                        runCatching { NotificationManagerCompat.from(this@CallService).notify(NOTIFICATION_ID, notification(CallManager.state.value)) }
                    }
                }
        }
    }

    /**
     * The floating window: only for a connected call while the app is out of sight, the setting is on and the
     * system allows drawing over other apps. Without that permission the ongoing notification carries the call.
     */
    private fun watchOverlay() {
        scope.launch {
            combine(
                CallManager.screenVisible,
                ProcessLifecycleOwner.get().lifecycle.currentStateFlow.map { it.isAtLeast(Lifecycle.State.RESUMED) },
            ) { visible, front -> visible && front }
                .distinctUntilChanged()
                .collect { CallManager.setOnScreen(it) }
        }
        scope.launch {
            combine(
                CallManager.state.map { it.phase }.distinctUntilChanged(),
                ProcessLifecycleOwner.get().lifecycle.currentStateFlow.map { it.isAtLeast(Lifecycle.State.STARTED) }.distinctUntilChanged(),
                CallPrefs.floatingWindow(this@CallService).map { it != false },
            ) { phase, appForeground, enabled ->
                CallOverlayRules.visible(phase, appForeground, enabled, Settings.canDrawOverlays(this@CallService))
            }
                .distinctUntilChanged()
                .collect { show ->
                    if (show) {
                        val window = overlay ?: CallFloatingWindow(this@CallService).also { overlay = it }
                        if (!window.show()) window.hide()
                    } else {
                        overlay?.hide()
                    }
                }
        }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        overlay?.resettle()
    }

    override fun onDestroy() {
        overlay?.destroy()
        overlay = null
        scope.cancel()
        // The system stopped the service under us: don't leave a call running without it.
        if (CallManager.state.value.active) CallManager.hangup()
        super.onDestroy()
    }

    private data class NotificationKey(val bot: CallBot?, val phase: CallPhase, val muted: Boolean, val startedAt: Long?)

    private fun notification(state: CallUiState): Notification {
        val resources = AppLocale.resources(this)
        createChannel(this)
        val bot = state.bot
        val name = bot?.name ?: resources.getString(R.string.app_name)
        val open = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java)
                .setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                .putExtra(MainActivity.EXTRA_CALL, true),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val hangup = PendingIntent.getService(this, 1, Intent(this, CallService::class.java).setAction(ACTION_HANGUP), PendingIntent.FLAG_IMMUTABLE)
        val mute = PendingIntent.getService(this, 2, Intent(this, CallService::class.java).setAction(ACTION_MUTE), PendingIntent.FLAG_IMMUTABLE)
        val status = resources.getString(
            when (state.phase) {
                CallPhase.Connecting -> R.string.call_connecting
                CallPhase.Reconnecting -> R.string.call_reconnecting
                CallPhase.Ending, CallPhase.Ended -> R.string.call_ending
                CallPhase.Live -> if (state.muted) R.string.call_notify_muted else R.string.call_notify_live
            },
        )
        val icon = bot?.let { avatarFor(it) }
        val person = Person.Builder().setName(name).setImportant(true).apply { icon?.let { setIcon(IconCompat.createWithBitmap(it)) } }.build()
        val muteAction = NotificationCompat.Action.Builder(
            IconCompat.createWithResource(this, if (state.muted) R.drawable.ic_call_mic_off else R.drawable.ic_call_mic),
            resources.getString(if (state.muted) R.string.call_unmute else R.string.call_mute),
            mute,
        ).build()
        fun base() = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(name)
            .setContentText(status)
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .apply {
                icon?.let { setLargeIcon(it) }
                state.startedAtWall?.takeIf { state.phase == CallPhase.Live }?.let {
                    setWhen(it)
                    setShowWhen(true)
                    setUsesChronometer(true)
                }
            }
        return runCatching {
            base()
                .setStyle(NotificationCompat.CallStyle.forOngoingCall(person, hangup))
                .addAction(muteAction)
                .build()
        }.getOrElse {
            // Older AndroidX or a device that refuses the call style: a plain ongoing notification.
            base()
                .addAction(muteAction)
                .addAction(NotificationCompat.Action.Builder(null as IconCompat?, resources.getString(R.string.call_hangup), hangup).build())
                .build()
        }
    }

    private fun avatarFor(bot: CallBot): Bitmap? {
        val key = bot.look.shape + "/" + bot.look.color
        avatar?.takeIf { it.first == key }?.let { return it.second }
        return runCatching { characterBitmap(this, bot.look, AVATAR_PX, 0xFF1E1E22.toInt()) }.getOrNull()?.also { avatar = key to it }
    }

    companion object {
        const val ACTION_START = "io.github.alisonxx.octopbot.call.START"
        const val ACTION_HANGUP = "io.github.alisonxx.octopbot.call.HANGUP"
        const val ACTION_MUTE = "io.github.alisonxx.octopbot.call.MUTE"
        private const val CHANNEL = "calls"
        private const val NOTIFICATION_ID = 7301
        private const val AVATAR_PX = 192

        /** (Re)create the channel so its name follows the in-app language. Silent: the call itself is the sound. */
        fun createChannel(context: Context) {
            val resources = AppLocale.resources(context)
            val channel = NotificationChannel(CHANNEL, resources.getString(R.string.call_channel), NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = resources.getString(R.string.call_channel_description)
                setSound(null, null)
                enableVibration(false)
                lockscreenVisibility = Notification.VISIBILITY_PUBLIC
            }
            context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
        }
    }
}
