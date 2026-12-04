package io.github.alisonxx.octopbot.notify

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.ProcessLifecycleOwner
import io.github.alisonxx.octopbot.MainActivity
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.app.AppLocale
import io.github.alisonxx.octopbot.device.CareMessage

/** Local notifications: a reply finished in the background, a health check-in, a polled scheduled-task result. */
class ReplyNotifier(private val context: Context) {
    init {
        updateChannel()
    }

    /** (Re)create the channel so its name follows the in-app language. */
    fun updateChannel() {
        val resources = AppLocale.resources(context)
        val channel = NotificationChannel(CHANNEL, resources.getString(R.string.notify_channel), NotificationManager.IMPORTANCE_DEFAULT)
        channel.description = resources.getString(R.string.notify_channel_description)
        context.getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }

    val isInForeground: Boolean
        get() = ProcessLifecycleOwner.get().lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)

    /** The caller skips it while the user reads that chat. */
    fun replyFinished(botId: String, threadId: String?, botName: String, text: String) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return
        val firstLine = text.lineSequence().map { it.trim().trimStart('#', '>', '-', '*', ' ') }.firstOrNull { it.isNotEmpty() } ?: return
        val open = Intent(context, MainActivity::class.java)
            .setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(MainActivity.EXTRA_BOT, botId)
            .putExtra(MainActivity.EXTRA_THREAD, threadId)
        val pending = PendingIntent.getActivity(
            context,
            (threadId ?: botId).hashCode(),
            open,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(botName)
            .setContentText(firstLine)
            .setStyle(NotificationCompat.BigTextStyle().bigText(firstLine))
            .setContentIntent(pending)
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(context).notify(botId.hashCode(), notification)
    }

    /** A health check-in from a Bot (mobile/PROTOCOL.md §D); one notification each, tap opens that Bot's chat. */
    fun checkIn(message: CareMessage, botName: String) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return
        val tag = message.messageId ?: "${message.agentId}.${message.pushedAt}"
        val open = Intent(context, MainActivity::class.java)
            .setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(MainActivity.EXTRA_BOT, message.agentId)
            .putExtra(MainActivity.EXTRA_THREAD, message.threadId)
        val pending = PendingIntent.getActivity(context, tag.hashCode(), open, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(botName)
            .setContentText(message.text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(message.text))
            .setContentIntent(pending)
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(context).notify(tag, 0, notification)
    }

    /** A scheduled task's result or question (mobile/PROTOCOL.md §N), polled from the server; tap opens that chat. */
    fun scheduled(item: ServerNotification) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return
        val open = Intent(context, MainActivity::class.java)
            .setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(MainActivity.EXTRA_BOT, item.agentId)
            .putExtra(MainActivity.EXTRA_THREAD, item.threadId)
        val pending = PendingIntent.getActivity(context, item.id.toInt(), open, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(item.title)
            .setContentText(item.body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(item.body))
            .setContentIntent(pending)
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(context).notify("octop.n", item.id.toInt(), notification)
    }

    private companion object {
        const val CHANNEL = "replies"
    }
}
