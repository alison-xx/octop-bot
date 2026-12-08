package io.github.alisonxx.octopbot.ui.call

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.LifecycleResumeEffect
import io.github.alisonxx.octopbot.R

/** The system's "Display over other apps" page for this app. */
fun openOverlaySettings(context: Context) {
    val intent = Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + context.packageName))
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    runCatching { context.startActivity(intent) }
        .recoverCatching { context.startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
}

/** Whether the app may draw over others, read again each time the screen comes back (after the system page). */
@Composable
fun rememberOverlayPermitted(): Boolean {
    val context = LocalContext.current
    var permitted by remember { mutableStateOf(Settings.canDrawOverlays(context)) }
    LifecycleResumeEffect(Unit) {
        permitted = Settings.canDrawOverlays(context)
        onPauseOrDispose { }
    }
    return permitted
}

/** Why the app wants to draw over others, before sending the user to the system page. */
@Composable
fun OverlayExplainDialog(onAllow: () -> Unit, onLater: () -> Unit) {
    AlertDialog(
        onDismissRequest = onLater,
        title = { Text(stringResource(R.string.call_overlay_explain_title)) },
        text = { Text(stringResource(R.string.call_overlay_explain_body)) },
        confirmButton = { TextButton(onClick = onAllow) { Text(stringResource(R.string.call_overlay_explain_allow)) } },
        dismissButton = { TextButton(onClick = onLater) { Text(stringResource(R.string.call_overlay_explain_later)) } },
    )
}
