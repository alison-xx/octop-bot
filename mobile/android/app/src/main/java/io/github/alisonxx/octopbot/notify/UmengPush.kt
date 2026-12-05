package io.github.alisonxx.octopbot.notify

import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.core.content.edit
import com.umeng.commonsdk.UMConfigure
import com.umeng.message.PushAgent
import com.umeng.message.UmengNotificationClickHandler
import com.umeng.message.api.UPushRegisterCallback
import com.umeng.message.entity.UMessage
import io.github.alisonxx.octopbot.BuildConfig
import io.github.alisonxx.octopbot.MainActivity

/**
 * Umeng U-Push: offline notifications in mainland China (mobile/PROTOCOL.md §N). The keys come from the
 * build (`-PoctopBotUmengAppKey`, `-PoctopBotUmengMessageSecret`, or ~/.octop-bot-release/umeng.properties);
 * a build without them has no remote push and polls instead.
 *
 * The SDK only starts once the user is signed in (that is when the phone asks for notifications), and
 * from then on in every process at launch, as Umeng requires.
 */
object UmengPush {
    private const val TAG = "UmengPush"
    private const val CHANNEL = "octop"
    private const val PREFS = "umeng"
    private const val STARTED = "started"
    @Volatile private var running = false

    val isConfigured: Boolean get() = BuildConfig.UMENG_APP_KEY.isNotEmpty()

    /** Application.onCreate, every process: pre-initialise (collects nothing), and start if it ran before. */
    fun onLaunch(context: Context, onToken: (String) -> Unit) {
        if (!isConfigured) return
        // Push needs only the device token: no installed-app list, hardware ids, Wi-Fi MAC or install referrer.
        UMConfigure.enableAplCollection(false)
        UMConfigure.enableImeiCollection(false)
        UMConfigure.enableImsiCollection(false)
        UMConfigure.enableIccidCollection(false)
        UMConfigure.enableWiFiMacCollection(false)
        UMConfigure.enableInstallReferrerCollection(false)
        UMConfigure.preInit(context, BuildConfig.UMENG_APP_KEY, CHANNEL)
        if (context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(STARTED, false)) start(context, onToken)
    }

    /** Signed in: start the SDK and ask for this phone's token. */
    fun start(context: Context, onToken: (String) -> Unit) {
        if (!isConfigured || running) return
        running = true
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit { putBoolean(STARTED, true) }
        UMConfigure.submitPolicyGrantResult(context, true)
        UMConfigure.init(context, BuildConfig.UMENG_APP_KEY, CHANNEL, UMConfigure.DEVICE_TYPE_PHONE, BuildConfig.UMENG_MESSAGE_SECRET)
        val agent = PushAgent.getInstance(context)
        // U-Push's own quiet hours (23:00–07:00 by default) drop messages into a silent channel; the phone's
        // Do Not Disturb already covers that, and iOS has no such window.
        agent.setNoDisturbMode(0, 0, 0, 0)
        // No waking other apps and no Umeng-side targeting.
        agent.setPullUpEnable(false)
        agent.setSmartEnable(false)
        agent.setNotificationClickHandler(object : UmengNotificationClickHandler() {
            override fun launchApp(context: Context, msg: UMessage) = open(context, msg.extra.orEmpty())
            override fun openActivity(context: Context, msg: UMessage) = open(context, msg.extra.orEmpty())
        })
        agent.register(object : UPushRegisterCallback {
            override fun onSuccess(token: String) = onToken(token)
            override fun onFailure(code: String, message: String) {
                Log.w(TAG, "register failed: $code $message")
            }
        })
    }

    /** A tap: that Bot's chat (`agent_id`, plus `thread_id` for a reply or task result), else just the app. */
    fun open(context: Context, extra: Map<String, String>) {
        val intent = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        extra["agent_id"]?.takeIf { it.isNotEmpty() }?.let {
            intent.putExtra(MainActivity.EXTRA_BOT, it).putExtra(MainActivity.EXTRA_THREAD, extra["thread_id"])
        }
        context.startActivity(intent)
    }
}
