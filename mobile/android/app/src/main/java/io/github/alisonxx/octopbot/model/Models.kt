package io.github.alisonxx.octopbot.model

import kotlinx.serialization.Serializable
import java.util.UUID

/** The character a Bot wears: a DS Bot shape and an ink, or the Chief octopus. */
@Serializable
data class Look(val shape: String, val color: String) {
    val isOctopus: Boolean get() = shape == OCTOPUS

    companion object {
        const val OCTOPUS = "octop"
        val chief = Look(OCTOPUS, "rose")
        val fallback = Look("gumdrop", "blue")
    }
}

@Serializable
data class BotProfile(
    val id: String,
    val name: String,
    val subtitle: String? = null,
    val look: Look,
    val isChief: Boolean = false,
    /** Persona for Lynxce-account Bots; server Bots keep their prompt on the server. */
    val systemPrompt: String? = null,
    /** True for Bots defined on this phone (Lynxce mode); they can be edited and deleted. */
    val isLocal: Boolean = false,
    val state: String? = null,
    val preparing: Boolean = false,
    val lastError: String? = null,
) {
    val canSend: Boolean get() = isLocal || (!preparing && state != "failed")
}

fun shouldPollBots(bots: List<BotProfile>): Boolean = bots.any { !it.isLocal && it.preparing }

data class ConversationSummary(
    val id: String,
    val title: String,
    /** Epoch milliseconds. */
    val updatedAt: Long?,
    val botId: String?,
    val owned: Boolean? = null,
    val active: Boolean = false,
) {
    companion object {
        fun personalDefault(rows: List<ConversationSummary>) =
            rows.firstOrNull { it.owned == true && it.active } ?: rows.firstOrNull { it.owned == true }
    }
}

/** [Note] is a centered caption in the timeline (e.g. "Approved: …"); it is never sent to a model. */
enum class MessageRole { User, Assistant, Note }

sealed interface MessageStatus {
    data object Done : MessageStatus
    data object Streaming : MessageStatus
    /**
     * [message] is null when the UI should show its generic failure text. [credits]: the Lynxce wallet ran out,
     * so the reply shows the recharge card instead of an error. [dailyLimit]: Lynxce's daily cap for Octop Bot is
     * used up (credits remain); the card says when it resets.
     */
    data class Failed(val message: String?, val credits: Boolean = false, val dailyLimit: Boolean = false, val creditScenario: io.github.alisonxx.octopbot.net.CreditScenario? = null) : MessageStatus
}

data class ToolStep(val id: String, val name: String, val done: Boolean)

data class ChatMessage(
    val id: String = UUID.randomUUID().toString(),
    val role: MessageRole,
    val text: String,
    val thinking: String = "",
    /** Content URIs or remote URLs, shown as thumbnails. */
    val images: List<String> = emptyList(),
    val tools: List<ToolStep> = emptyList(),
    /** Files the Bot sent (server mode); links to files in [text] become cards too. */
    val attachments: List<FileAttachment> = emptyList(),
    val status: MessageStatus = MessageStatus.Done,
    val createdAt: Long = System.currentTimeMillis(),
    /** Server mode: this is a voice call's "📞" line; draw it as one call card. */
    val call: VoiceCallRecord? = null,
)

/** A finished voice call in a chat (history entry `octop_voice_call`, mobile/PROTOCOL.md §V). */
data class VoiceCallRecord(
    val callId: String,
    val seconds: Long,
    val mode: String?,
    val voice: String?,
    val lines: List<Line>,
) {
    data class Line(val fromUser: Boolean, val text: String)
}

/** A photo ready to send: JPEG bytes plus the URI it was picked from (for display). */
class ImageAttachment(val uri: String, val jpeg: ByteArray)

/** Incremental output of one reply. */
sealed interface StreamEvent {
    data class Conversation(val id: String) : StreamEvent
    data class TurnStarted(val id: String) : StreamEvent
    data class Text(val delta: String) : StreamEvent
    data class Thinking(val delta: String) : StreamEvent
    data class Tool(val id: String, val name: String, val done: Boolean) : StreamEvent
    /** Server mode: a file the Bot sent (`attachment` frame). */
    data class Attachment(val file: FileAttachment) : StreamEvent
    /** Server mode: the turn paused for a question or an approval. */
    data class Hitl(val request: HitlRequest) : StreamEvent
}

data class ModelOption(val id: String, val name: String, val supportsImage: Boolean)

@Serializable
data class GroupSummary(
    val id: String,
    val name: String,
    /** Null when the group has no admin (a group with people may answer only when @-mentioned). */
    val adminId: String?,
    val memberIds: List<String>,
    /** `admin_first`, `all_members` or `mention_only`. */
    val replyMode: String = "admin_first",
    /** I own it; older servers only list my own groups. */
    val isOwner: Boolean = true,
    /** People besides the owner are in or invited (a 协作群). */
    val collaborative: Boolean = false,
    val allowMemberInvite: Boolean = false,
)

data class GroupMessage(
    val id: String,
    /** user, assistant, error or event. */
    val role: String,
    val agentId: String?,
    val text: String,
    val createdAt: Long,
    /** The `request_id` of the post that produced this row, when the server reports it. */
    val requestId: String? = null,
    /** role=user: the writer's Lynxce id, when the server knows it. */
    val senderId: String? = null,
    /** role=user: I wrote it (older servers: every user row is mine). */
    val fromMe: Boolean = true,
    /** role=event: people, bots, limit, no_progress, stopped or continued. */
    val event: String? = null,
)

/** Someone in a group with people, keyed by Lynxce id. */
data class GroupPerson(
    val lynxceId: String,
    val displayName: String,
    val avatarUrl: String = "",
    /** owner or member. */
    val role: String = "member",
    /** active, or pending until a friend opens Octop Bot. */
    val state: String = "active",
    val isMe: Boolean = false,
) {
    val isOwner: Boolean get() = role == "owner"
    val pending: Boolean get() = state == "pending"
}

/** A Bot in a group, as every member sees it (other people's Bots never show a photo). */
data class GroupBot(
    val agentId: String,
    val name: String,
    val look: Look,
    /** The Lynxce id of whoever brought it; null for a Bot of a group without people. */
    val ownerId: String? = null,
    /** I brought it: calling it is a full, owner turn. */
    val mine: Boolean = true,
    /** People other than its owner may @ it. */
    val acceptsGuests: Boolean = true,
)

data class GroupMembers(
    val people: List<GroupPerson>,
    val bots: List<GroupBot>,
    val allowMemberInvite: Boolean = false,
    /** I may add my friends now. */
    val canInvite: Boolean = false,
)

/** A group's line in `/api/octop-bot/activity`. */
data class GroupActivity(
    val groupId: String,
    val unread: Int,
    /** Unread messages that @ me. */
    val mentionCount: Int,
    /** The latest visible message, for the directory preview. */
    val lastText: String? = null,
)

data class GroupDraft(val agentId: String, val text: String)

data class GroupGoal(val title: String, val status: String)

/** Which speech services a backend offers; when false the phone uses on-device recognition/synthesis. */
data class VoiceSupport(val stt: Boolean, val tts: Boolean)

enum class BotMotion { Idle, Working, Thinking, Searching, Waiting }
