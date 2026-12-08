package io.github.alisonxx.octopbot.app

import android.app.Application
import androidx.appcompat.app.AppCompatDelegate
import io.github.alisonxx.octopbot.device.DeviceConnectors
import io.github.alisonxx.octopbot.device.HealthSync
import io.github.alisonxx.octopbot.net.DeviceConversations
import io.github.alisonxx.octopbot.BuildConfig
import io.github.alisonxx.octopbot.net.Http
import io.github.alisonxx.octopbot.net.ServerBackend
import io.github.alisonxx.octopbot.net.PhoneModels
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import android.os.Build
import io.github.alisonxx.octopbot.notify.NotificationInbox
import io.github.alisonxx.octopbot.notify.ReplyNotifier
import io.github.alisonxx.octopbot.notify.UmengPush
import kotlinx.coroutines.flow.MutableStateFlow
import io.github.alisonxx.octopbot.store.AppStore
import io.github.alisonxx.octopbot.store.LocalBots
import io.github.alisonxx.octopbot.update.Updater
import kotlinx.coroutines.MainScope

class OctopApplication : Application() {
    lateinit var store: AppStore
        private set
    lateinit var localBots: LocalBots
        private set
    lateinit var notifier: ReplyNotifier
        private set
    lateinit var updater: Updater
        private set
    lateinit var device: DeviceConnectors
        private set
    /** Health check-ins with the signed-in server (mobile/PROTOCOL.md §D). */
    lateinit var healthSync: HealthSync
        private set
    /** Model keys and local model servers kept on this phone. */
    lateinit var phoneModels: PhoneModels
        private set
    /** Conversations of phone-only use (no account). */
    lateinit var deviceConversations: DeviceConversations
        private set
    /** Scheduled-task notifications from the signed-in server (mobile/PROTOCOL.md §N). */
    lateinit var inbox: NotificationInbox
        private set
    /** This phone's Umeng push token, once Umeng gives one. */
    val pushToken = MutableStateFlow<String?>(null)

    override fun onCreate() {
        super.onCreate()
        UmengPush.onLaunch(this) { pushToken.value = it }
        // Umeng's own process (":channel") needs only the SDK.
        if (Build.VERSION.SDK_INT >= 28 && getProcessName() != packageName) return
        store = AppStore(this)
        localBots = LocalBots(this, store)
        notifier = ReplyNotifier(this)
        device = DeviceConnectors(this, store)
        healthSync = HealthSync(this, store, device.health, notifier)
        inbox = NotificationInbox(this, notifier)
        phoneModels = PhoneModels(this)
        deviceConversations = DeviceConversations(java.io.File(filesDir, "device-conversations.json"))
        updater = Updater(this, store, MainScope()).also { it.watchForeground() }
        Http.locale = AppLocale::current
        if (BuildConfig.DEBUG) {
            ServerBackend.debugCallBase = java.io.File(filesDir, "voice-call-base.txt").takeIf { it.isFile }?.readText()?.trim()?.ifEmpty { null }
        }
        // Apply the saved appearance before the first activity draws (a tiny DataStore read).
        AppCompatDelegate.setDefaultNightMode(runBlocking { store.settings.first() }.appearance.nightMode)
    }
}
