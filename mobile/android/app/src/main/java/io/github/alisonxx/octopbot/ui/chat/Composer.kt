package io.github.alisonxx.octopbot.ui.chat

import androidx.compose.ui.graphics.Color
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.EmojiEmotions
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Keyboard
import androidx.compose.material.icons.rounded.ArrowUpward
import androidx.compose.material.icons.rounded.Call
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.PhotoCamera
import androidx.compose.material.icons.rounded.PhotoLibrary
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import io.github.alisonxx.octopbot.R
import io.github.alisonxx.octopbot.model.ImageAttachment
import io.github.alisonxx.octopbot.ui.common.chatText
import io.github.alisonxx.octopbot.ui.common.rememberHaptics
import io.github.alisonxx.octopbot.ui.theme.LocalPalette

/** The floating pill: `+` · multiline field · mic / send / stop, with picked photos above the field. */
@Composable
fun Composer(
    text: String,
    onTextChange: (String) -> Unit,
    images: List<ImageAttachment>,
    onRemoveImage: (ImageAttachment) -> Unit,
    streaming: Boolean,
    dictating: Boolean,
    placeholder: String,
    onPickPhotos: () -> Unit,
    onTakePhoto: () -> Unit,
    onSend: () -> Unit,
    onStop: () -> Unit,
    onDictate: () -> Unit,
    /** Voice mode, offered beside dictation while nothing is typed (like the web composer). */
    onVoiceMode: (() -> Unit)? = null,
    /** Bots that take calls: a phone button in voice mode's place. */
    call: CallEntry? = null,
    modifier: Modifier = Modifier,
    allowPhotos: Boolean = true,
    enabled: Boolean = true,
    /** Friend chats: an emoji panel that takes the keyboard's place; the button swaps between them. */
    emojiOpen: Boolean = false,
    onEmojiOpenChange: ((Boolean) -> Unit)? = null,
) {
    val palette = LocalPalette.current
    val focus = remember { FocusRequester() }
    val keyboard = LocalSoftwareKeyboardController.current
    val focusManager = LocalFocusManager.current
    var attachMenu by remember { mutableStateOf(false) }
    // Text set from outside (a suggestion, a dictation, an @mention) puts the caret at the end.
    var field by remember { mutableStateOf(TextFieldValue(text, TextRange(text.length))) }
    if (field.text != text) field = TextFieldValue(text, TextRange(text.length))
    Column(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(28.dp))
            .background(palette.raised)
            .border(1.dp, palette.hairline, RoundedCornerShape(28.dp))
            .padding(6.dp),
    ) {
        if (images.isNotEmpty()) {
            LazyRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.padding(start = 8.dp, top = 6.dp, bottom = 4.dp),
            ) {
                items(images, key = { it.uri }) { image ->
                    Box {
                        AsyncImage(
                            model = image.uri,
                            contentDescription = null,
                            contentScale = ContentScale.Crop,
                            modifier = Modifier.size(64.dp).clip(RoundedCornerShape(14.dp)),
                        )
                        Box(
                            Modifier
                                .align(Alignment.TopEnd)
                                .padding(3.dp)
                                .size(22.dp)
                                .clip(CircleShape)
                                .background(palette.background.copy(alpha = 0.7f)),
                            contentAlignment = Alignment.Center,
                        ) {
                            IconButton(onClick = { onRemoveImage(image) }, modifier = Modifier.size(22.dp)) {
                                Icon(
                                    Icons.Rounded.Close,
                                    contentDescription = stringResource(R.string.chat_remove_photo),
                                    tint = palette.text,
                                    modifier = Modifier.size(14.dp),
                                )
                            }
                        }
                    }
                }
            }
        }
        Row(verticalAlignment = Alignment.Bottom) {
            if (allowPhotos) {
                Box {
                    IconButton(onClick = { attachMenu = true }, enabled = enabled) {
                        Icon(Icons.Rounded.Add, contentDescription = stringResource(R.string.chat_attach))
                    }
                    DropdownMenu(expanded = attachMenu, onDismissRequest = { attachMenu = false }) {
                        DropdownMenuItem(
                            text = { Text(stringResource(R.string.chat_photo_library)) },
                            leadingIcon = { Icon(Icons.Rounded.PhotoLibrary, null) },
                            onClick = { attachMenu = false; onPickPhotos() },
                        )
                        DropdownMenuItem(
                            text = { Text(stringResource(R.string.chat_take_photo)) },
                            leadingIcon = { Icon(Icons.Rounded.PhotoCamera, null) },
                            onClick = { attachMenu = false; onTakePhoto() },
                        )
                    }
                }
            }
            Box(
                Modifier
                    .weight(1f)
                    .heightIn(min = 48.dp)
                    .padding(start = if (allowPhotos) 0.dp else 14.dp, end = 4.dp),
                contentAlignment = Alignment.CenterStart,
            ) {
                if (text.isEmpty()) {
                    Text(
                        if (dictating) stringResource(R.string.chat_listening) else placeholder,
                        style = chatText(MaterialTheme.typography.bodyLarge),
                        color = palette.secondary,
                    )
                }
                BasicTextField(
                    value = field,
                    enabled = enabled,
                    onValueChange = {
                        field = it
                        if (it.text != text) onTextChange(it.text)
                    },
                    textStyle = chatText(MaterialTheme.typography.bodyLarge).copy(color = palette.text),
                    cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
                    maxLines = 6,
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 12.dp)
                        .focusRequester(focus)
                        // Typing again closes the emoji panel.
                        .onFocusChanged { if (it.isFocused) onEmojiOpenChange?.invoke(false) },
                )
            }
            if (onEmojiOpenChange != null) {
                IconButton(
                    enabled = enabled,
                    onClick = {
                        if (emojiOpen) {
                            onEmojiOpenChange(false)
                            focus.requestFocus()
                            keyboard?.show()
                        } else {
                            focusManager.clearFocus()
                            keyboard?.hide()
                            onEmojiOpenChange(true)
                        }
                    },
                ) {
                    Icon(
                        if (emojiOpen) Icons.Rounded.Keyboard else Icons.Outlined.EmojiEmotions,
                        contentDescription = stringResource(if (emojiOpen) R.string.friends_keyboard else R.string.friends_emoji),
                        tint = if (emojiOpen) palette.accent else palette.text,
                    )
                }
            }
            val haptics = rememberHaptics()
            val hasContent = text.isNotBlank() || images.isNotEmpty()
            if (enabled && streaming && hasContent && !dictating) {
                RoundAction(Icons.Rounded.Stop, stringResource(R.string.chat_stop), filled = false) {
                    haptics.tap()
                    onStop()
                }
            }
            when {
                !enabled -> RoundAction(Icons.Rounded.Mic, stringResource(R.string.chat_dictate), filled = false, enabled = false, onClick = {})
                hasContent && !dictating ->
                    RoundAction(Icons.Rounded.ArrowUpward, stringResource(R.string.chat_send), filled = true, accent = true, onClick = onSend)
                streaming -> RoundAction(Icons.Rounded.Stop, stringResource(R.string.chat_stop), filled = true) {
                    haptics.tap()
                    onStop()
                }
                else -> {
                    RoundAction(Icons.Rounded.Mic, stringResource(R.string.chat_dictate), filled = dictating, quiet = !dictating) {
                        haptics.tap()
                        onDictate()
                    }
                    if (call != null && !dictating) {
                        // Green during a call; dimmed (tap says why) when calls aren't available.
                        RoundAction(
                            Icons.Rounded.Call,
                            stringResource(if (call.active) R.string.call_in_progress else R.string.call_start),
                            filled = true,
                            background = CallGreen.takeIf { call.active },
                            dimmed = !call.active && !call.available,
                        ) {
                            haptics.tap()
                            call.onClick()
                        }
                    } else if (onVoiceMode != null && !dictating) {
                        RoundAction(Icons.Rounded.GraphicEq, stringResource(R.string.voice_title), filled = true) {
                            haptics.tap()
                            onVoiceMode()
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun RoundAction(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    label: String,
    filled: Boolean,
    enabled: Boolean = true,
    /** Send takes the Bot's colour, like the iOS composer. */
    accent: Boolean = false,
    /** A plain icon without its round background (dictation beside voice mode). */
    quiet: Boolean = false,
    /** Overrides the filled background (the call button during a call). */
    background: Color? = null,
    dimmed: Boolean = false,
    onClick: () -> Unit,
) {
    val palette = LocalPalette.current
    val bg by animateColorAsState(
        when {
            background != null -> background
            filled && accent -> palette.accent
            filled -> palette.text
            quiet -> Color.Transparent
            else -> palette.raised
        },
        label = "composer-action-bg",
    )
    val tint by animateColorAsState(
        when {
            background != null -> Color.White
            filled && accent -> palette.onAccent
            filled -> palette.background
            quiet -> palette.secondary
            else -> palette.text
        },
        label = "composer-action-tint",
    )
    IconButton(
        onClick = onClick,
        enabled = enabled,
        modifier = Modifier
            .padding(2.dp)
            .size(44.dp)
            .alpha(if (dimmed) 0.35f else 1f)
            .clip(CircleShape)
            .background(bg),
    ) {
        Icon(icon, contentDescription = label, tint = tint)
    }
}
