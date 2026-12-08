package io.github.alisonxx.octopbot.ui.chat

import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Call
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.call.CallProtocol
import io.github.alisonxx.octopbot.call.CallVoiceCatalog
import io.github.alisonxx.octopbot.model.VoiceCallRecord
import io.github.alisonxx.octopbot.ui.call.VoiceAvatar
import io.github.alisonxx.octopbot.ui.common.chatText
import io.github.alisonxx.octopbot.ui.theme.LocalPalette

/** One finished call in the chat: who you heard, how long, about how many credits, and what was said. */
@Composable
fun CallRecordCard(record: VoiceCallRecord, botName: String, modifier: Modifier = Modifier) {
    val palette = LocalPalette.current
    val catalog by CallVoiceCatalog.catalog.collectAsStateWithLifecycle()
    val voice = catalog?.voices?.voices?.firstOrNull { it.id == record.voice }
    var expanded by rememberSaveable(record.callId) { mutableStateOf(false) }
    var overflows by rememberSaveable(record.callId) { mutableStateOf(false) }
    val you = stringResource(R.string.call_card_you)
    val speakerFormat = stringResource(R.string.call_card_speaker)
    val duration = CallProtocol.clock(record.seconds)
    // Duration only: what a call cost is in 用量, not on the card.
    val summary = duration
    val description = stringResource(R.string.call_card_description, summary)
    Column(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(18.dp))
            .background(palette.surface)
            .animateContentSize()
            .padding(start = 14.dp, end = 14.dp, top = 12.dp, bottom = if (overflows || expanded) 2.dp else 12.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.semantics(mergeDescendants = true) { contentDescription = description }) {
            Box {
                VoiceAvatar(voice, 44.dp)
                Icon(
                    Icons.Rounded.Call,
                    contentDescription = null,
                    tint = palette.onAccent,
                    modifier = Modifier
                        .align(Alignment.BottomEnd)
                        .size(18.dp)
                        .clip(CircleShape)
                        .background(CallGreen)
                        .border(1.5.dp, palette.surface, CircleShape)
                        .padding(3.dp),
                )
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(stringResource(R.string.call_card_title), style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                Text(
                    listOfNotNull(summary, voice?.name).joinToString(" · "),
                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                    color = palette.secondary,
                )
            }
        }
        if (record.lines.isNotEmpty()) {
            Spacer(Modifier.height(10.dp))
            val transcript = buildAnnotatedString {
                record.lines.forEachIndexed { index, line ->
                    if (index > 0) append('\n')
                    withStyle(SpanStyle(color = palette.secondary, fontWeight = FontWeight.Medium)) {
                        append(speakerFormat.format(if (line.fromUser) you else botName))
                    }
                    append(line.text)
                }
            }
            Text(
                transcript,
                style = chatText(MaterialTheme.typography.bodyMedium),
                color = palette.text,
                maxLines = if (expanded) Int.MAX_VALUE else 2,
                overflow = TextOverflow.Ellipsis,
                onTextLayout = { if (!expanded) overflows = it.hasVisualOverflow },
            )
            if (overflows || expanded) {
                TextButton(onClick = { expanded = !expanded }, modifier = Modifier.padding(start = 0.dp)) {
                    Text(stringResource(if (expanded) R.string.call_card_collapse else R.string.call_card_expand), style = MaterialTheme.typography.labelLarge)
                }
            }
        }
    }
}
