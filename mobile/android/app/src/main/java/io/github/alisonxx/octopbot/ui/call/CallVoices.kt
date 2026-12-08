package io.github.alisonxx.octopbot.ui.call

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.selection.selectable
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import coil3.compose.SubcomposeAsyncImage
import io.github.alisonxx.octopbot.call.CallVoiceCatalog
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.call.CallProtocol
import io.github.alisonxx.octopbot.net.ServerBackend
import io.github.alisonxx.octopbot.ui.theme.LocalPalette
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/** Plays a voice's preview clip, cached in cacheDir by voice id; one at a time. */
class VoicePreviewPlayer(private val context: Context, private val server: ServerBackend) {
    var playing by mutableStateOf<String?>(null)
        private set
    var loading by mutableStateOf<String?>(null)
        private set
    private var player: MediaPlayer? = null
    private var job: Job? = null

    fun toggle(id: String, scope: CoroutineScope, onError: (Throwable) -> Unit) {
        val again = playing == id || loading == id
        stop()
        if (again) return
        loading = id
        job = scope.launch {
            val file = runCatching { cached(id) }.onFailure(onError).getOrNull()
            loading = null
            if (file == null) return@launch
            runCatching {
                MediaPlayer().apply {
                    setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                    setDataSource(file.path)
                    setOnCompletionListener { if (player === it) stop() }
                    prepare()
                    start()
                }
            }.onSuccess {
                player = it
                playing = id
            }.onFailure(onError)
        }
    }

    fun stop() {
        job?.cancel()
        job = null
        loading = null
        playing = null
        player?.let { runCatching { it.stop() }; it.release() }
        player = null
    }

    private suspend fun cached(id: String): File = withContext(Dispatchers.IO) {
        val folder = File(context.cacheDir, "call-voices").apply { mkdirs() }
        val file = File(folder, id.replace(Regex("[^A-Za-z0-9._-]"), "_") + ".m4a")
        if (!file.isFile || file.length() == 0L) {
            val bytes = server.callVoicePreview(id)
            File(folder, file.name + ".part").apply { writeBytes(bytes) }.renameTo(file)
        }
        file
    }
}

/**
 * Pick the call voice: the account default ([botId] null, Settings) or one Bot's ([botId], with "Account
 * default" on top). Choosing saves at once; the next call uses it.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CallVoiceSheet(server: ServerBackend, botId: String?, onDismiss: () -> Unit, onError: (Throwable) -> Unit) {
    val palette = LocalPalette.current
    ModalBottomSheet(onDismissRequest = onDismiss, containerColor = palette.surface) {
        Column(
            Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .navigationBarsPadding()
                .padding(horizontal = 16.dp),
        ) {
            Text(stringResource(R.string.call_voice_title), style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(horizontal = 4.dp, vertical = 8.dp))
            CallVoicePicker(server, botId, onError)
            Spacer(Modifier.height(12.dp))
        }
    }
}

/** The voice list with portraits and previews; used by the sheet and Settings → Voice calls. */
@Composable
fun CallVoicePicker(server: ServerBackend, botId: String?, onError: (Throwable) -> Unit) {
    val context = LocalContext.current
    val palette = LocalPalette.current
    val scope = rememberCoroutineScope()
    val preview = remember(server) { VoicePreviewPlayer(context.applicationContext, server) }
    DisposableEffect(preview) { onDispose { preview.stop() } }
    var voices by remember { mutableStateOf<CallProtocol.Voices?>(null) }
    var failed by remember { mutableStateOf(false) }
    /** The saved choice; null = account default (Bot only). */
    var selected by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(server, botId) {
        runCatching {
            val list = server.callVoices()
            CallVoiceCatalog.put(server, list)
            selected = if (botId == null) list.default else server.callSettings(botId).let { if (it.voiceIsDefault) null else it.voice }
            voices = list
        }.onFailure { failed = true }
    }

    fun pick(id: String?) {
        val before = selected
        selected = id
        scope.launch {
            runCatching {
                if (botId == null) server.setDefaultCallVoice(id ?: return@runCatching) else server.setCallVoice(botId, id)
            }.onFailure {
                selected = before
                onError(it)
            }
        }
    }

    val list = voices
    when {
        failed -> Text(stringResource(R.string.call_voice_failed), color = palette.secondary, modifier = Modifier.padding(16.dp))
        list == null -> Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(Modifier.size(24.dp), strokeWidth = 2.dp)
        }
        else -> Column {
            if (botId != null) {
                val defaultVoice = list.voices.firstOrNull { it.id == list.default }
                VoiceRow(
                    title = stringResource(R.string.call_voice_follow_default),
                    subtitle = defaultVoice?.name,
                    avatar = defaultVoice,
                    selected = selected == null,
                    previewing = null,
                    onClick = { pick(null) },
                    onPreview = null,
                )
            }
            for (voice in list.voices) {
                VoiceRow(
                    title = voice.name,
                    subtitle = listOfNotNull(
                        voice.style?.takeIf { it.isNotBlank() },
                        stringResource(if (voice.female) R.string.call_voice_female else R.string.call_voice_male),
                    ).joinToString(" · "),
                    avatar = voice,
                    selected = selected == voice.id,
                    previewing = when (voice.id) {
                        preview.playing -> true
                        preview.loading -> null
                        else -> false
                    },
                    onClick = { pick(voice.id) },
                    onPreview = { preview.toggle(voice.id, scope, onError) },
                    previewLabel = stringResource(R.string.call_voice_preview, voice.name),
                    stopLabel = stringResource(R.string.call_voice_stop, voice.name),
                )
            }
            Text(
                stringResource(R.string.call_voice_footer),
                style = MaterialTheme.typography.bodySmall,
                color = palette.secondary,
                modifier = Modifier.padding(horizontal = 4.dp, vertical = 12.dp),
            )
        }
    }
}

/** A voice's portrait (round), or its initial while loading / without one. */
@Composable
fun VoiceAvatar(voice: CallProtocol.Voice?, size: Dp, modifier: Modifier = Modifier) {
    val palette = LocalPalette.current
    val url = voice?.id?.let { CallVoiceCatalog.avatar(it) }
    val initial: @Composable () -> Unit = {
        Box(Modifier.size(size).clip(CircleShape).background(palette.raised), contentAlignment = Alignment.Center) {
            if (voice == null) {
                Icon(Icons.Rounded.GraphicEq, contentDescription = null, tint = palette.secondary, modifier = Modifier.size(size * 0.5f))
            } else {
                Text(voice.name.take(1), style = MaterialTheme.typography.titleMedium, color = palette.secondary)
            }
        }
    }
    Box(modifier.size(size)) {
        if (url == null) {
            initial()
        } else {
            SubcomposeAsyncImage(
                model = url,
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier.size(size).clip(CircleShape),
                loading = { initial() },
                error = { initial() },
            )
        }
    }
}

/** [previewing]: true playing, false idle, null loading. */
@Composable
private fun VoiceRow(
    title: String,
    subtitle: String?,
    avatar: CallProtocol.Voice?,
    selected: Boolean,
    previewing: Boolean?,
    onClick: () -> Unit,
    onPreview: (() -> Unit)?,
    previewLabel: String? = null,
    stopLabel: String? = null,
) {
    val palette = LocalPalette.current
    val accent = MaterialTheme.colorScheme.primary
    val selectedLabel = stringResource(R.string.call_voice_selected)
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(if (selected) accent.copy(alpha = 0.1f) else androidx.compose.ui.graphics.Color.Transparent)
            .selectable(selected = selected, role = Role.RadioButton, onClick = onClick)
            .semantics { if (selected) stateDescription = selectedLabel }
            .padding(start = 10.dp, top = 6.dp, bottom = 6.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box {
            VoiceAvatar(avatar, 48.dp, Modifier.then(if (selected) Modifier.border(2.dp, accent, CircleShape) else Modifier))
            if (selected) {
                Icon(
                    Icons.Rounded.Check,
                    contentDescription = null,
                    tint = palette.onAccent,
                    modifier = Modifier.align(Alignment.BottomEnd).size(18.dp).clip(CircleShape).background(accent).padding(2.dp),
                )
            }
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f).padding(vertical = 6.dp)) {
            Text(title, style = MaterialTheme.typography.bodyLarge, fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal)
            subtitle?.takeIf { it.isNotBlank() }?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = palette.secondary) }
        }
        if (onPreview != null) {
            // A clear play/stop pill rather than a bare glyph.
            Row(
                Modifier
                    .clip(CircleShape)
                    .background(if (previewing == true) accent else palette.raised)
                    .clickable(role = Role.Button, onClick = onPreview)
                    .semantics { contentDescription = (if (previewing == true) stopLabel else previewLabel).orEmpty() }
                    .heightIn(min = 36.dp)
                    .padding(horizontal = 12.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                when (previewing) {
                    null -> CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                    true -> Icon(Icons.Rounded.Stop, contentDescription = null, tint = palette.onAccent, modifier = Modifier.size(18.dp))
                    false -> Icon(Icons.Rounded.PlayArrow, contentDescription = null, tint = palette.text, modifier = Modifier.size(18.dp))
                }
            }
        }
    }
}

/** Bot profile: "Call voice" → the sheet for this Bot. */
@Composable
fun CallVoicePanel(server: ServerBackend, botId: String, onError: (Throwable) -> Unit) {
    val palette = LocalPalette.current
    var open by remember { mutableStateOf(false) }
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(palette.surface)
            .clickable { open = true }
            .padding(horizontal = 16.dp, vertical = 15.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.Start,
    ) {
        Icon(Icons.Rounded.GraphicEq, contentDescription = null, tint = palette.secondary, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(12.dp))
        Text(stringResource(R.string.call_voice_title), style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
        Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, contentDescription = null, tint = palette.secondary)
    }
    if (open) CallVoiceSheet(server, botId, onDismiss = { open = false }, onError = onError)
}
