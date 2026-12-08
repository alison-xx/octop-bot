package io.github.alisonxx.octopbot.call

import io.github.alisonxx.octopbot.model.BotMotion
import io.github.alisonxx.octopbot.model.VoiceCallRecord
import io.github.alisonxx.octopbot.net.Http
import io.github.alisonxx.octopbot.net.arr
import io.github.alisonxx.octopbot.net.asObject
import io.github.alisonxx.octopbot.net.bool
import io.github.alisonxx.octopbot.net.double
import io.github.alisonxx.octopbot.net.long
import io.github.alisonxx.octopbot.net.obj
import io.github.alisonxx.octopbot.net.objects
import io.github.alisonxx.octopbot.net.str
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** What the server says the call is doing; drives the character. */
enum class CallState { Listening, UserSpeaking, Thinking, BotSpeaking }

/** One JSON frame from the call socket (mobile/PROTOCOL.md §V). */
sealed interface CallFrame {
    data class Ready(
        val callId: String,
        val resume: String,
        val voice: String?,
        val inputRate: Int,
        val outputRate: Int,
        val threadId: String?,
        val resumed: Boolean,
        /** Seconds since the call started (continue the timer from here on resume). */
        val elapsed: Long,
        val maxSeconds: Long?,
    ) : CallFrame

    data class State(val state: CallState) : CallFrame
    data object Interrupted : CallFrame
    /** The full text so far of one sentence; replaces the line with the same [id]. */
    data class Transcript(val fromUser: Boolean, val id: String, val text: String, val final: Boolean) : CallFrame
    /** `reconnected` after a voice change carries the [voice] now in use. */
    data class Notice(val code: String, val minutesLeft: Long? = null, val secondsLeft: Long? = null, val voice: String? = null) : CallFrame
    /** Fatal; [message] is already localized by the server. */
    data class Error(val code: String, val message: String?) : CallFrame
    data class Ended(val reason: String, val seconds: Long?, val threadId: String?) : CallFrame
    data class Pong(val sentAt: Long) : CallFrame
    /** The Bot task the call started; the full state each time. */
    data class Task(val task: CallTask) : CallFrame
}

enum class CallTaskStatus {
    Running, Confirm, Done, Failed, Cancelled;

    /** Done, failed or cancelled: the chip folds away shortly. */
    val finished: Boolean get() = this == Done || this == Failed || this == Cancelled
}

/** Real work the Bot does for the call, run as a chat turn (mobile/PROTOCOL.md §V **Tasks**). */
data class CallTask(val id: String, val status: CallTaskStatus, val title: String, val step: String, val summary: String)

/** A caption line on the call screen. */
data class CaptionLine(val id: String, val fromUser: Boolean, val text: String, val final: Boolean)

object CallProtocol {
    /** Phone → server audio: PCM16LE mono 16 kHz. */
    const val INPUT_RATE = 16_000
    /** Server → phone audio: PCM16LE mono 24 kHz. */
    const val OUTPUT_RATE = 24_000
    /** 40 ms frames up. */
    const val FRAME_MS = 40

    const val PING_EVERY_MS = 2_000L
    /** RTT over this, or no pong for [PONG_TIMEOUT_MS], shows "poor network". */
    const val SLOW_RTT_MS = 800L
    const val PONG_TIMEOUT_MS = 3_000L
    /** Pings in a row without a pong before the socket counts as dropped (half-open) and the call resumes. */
    const val PINGS_BEFORE_RESUME = 4
    /** The server keeps a dropped call this long. */
    const val RESUME_WINDOW_MS = 30_000L
    val RESUME_BACKOFF_MS = listOf(500L, 1_000L, 2_000L, 4_000L)

    /** Close codes. */
    const val CLOSE_AUTH = 4001
    const val CLOSE_NOT_OWNER = 4003
    const val CLOSE_UNKNOWN_CALL = 4404

    // Error and unavailable codes.
    const val LYNXCE_ACCOUNT_REQUIRED = "LYNXCE_ACCOUNT_REQUIRED"
    const val VOICE_CALL_UNAVAILABLE = "VOICE_CALL_UNAVAILABLE"
    const val AGENT_NOT_RUNNING = "AGENT_NOT_RUNNING"
    const val INSUFFICIENT_CREDITS = "INSUFFICIENT_CREDITS"
    const val VOICE_CALL_BUSY = "VOICE_CALL_BUSY"
    const val AGENT_NOT_FOUND = "AGENT_NOT_FOUND"
    const val NETWORK_ERROR = "NETWORK_ERROR"
    /** Local mode without the user's own 千问 key (call settings and call errors). */
    const val VOICE_CALL_KEY_REQUIRED = "VOICE_CALL_KEY_REQUIRED"
    /** DashScope rejected the user's key. */
    const val VOICE_CALL_KEY_INVALID = "VOICE_CALL_KEY_INVALID"
    /** The Alibaba Cloud account behind the key is in arrears. */
    const val VOICE_CALL_KEY_NO_BALANCE = "VOICE_CALL_KEY_NO_BALANCE"

    const val MODE_LYNXCE = "lynxce"
    const val MODE_OWN_KEY = "own_key"

    /** The three errors that are the user's own key's problem: offer the voice-call settings. */
    fun isKeyError(code: String?): Boolean = code == VOICE_CALL_KEY_REQUIRED || code == VOICE_CALL_KEY_INVALID || code == VOICE_CALL_KEY_NO_BALANCE

    fun parse(text: String): CallFrame? = (Http.parse(text) as? JsonObject)?.let(::frame)

    fun frame(obj: JsonObject): CallFrame? = when (obj.str("type")) {
        "ready" -> CallFrame.Ready(
            callId = obj.str("call_id") ?: return null,
            resume = obj.str("resume") ?: return null,
            voice = obj.str("voice"),
            inputRate = obj.long("input_rate")?.toInt() ?: INPUT_RATE,
            outputRate = obj.long("output_rate")?.toInt() ?: OUTPUT_RATE,
            threadId = obj.str("thread_id"),
            resumed = obj.bool("resumed") == true,
            elapsed = obj.double("elapsed")?.toLong()?.coerceAtLeast(0) ?: 0,
            maxSeconds = obj.long("max_seconds"),
        )
        "state" -> state(obj.str("state"))?.let { CallFrame.State(it) }
        "interrupted" -> CallFrame.Interrupted
        "user.transcript", "bot.transcript" -> CallFrame.Transcript(
            fromUser = obj.str("type") == "user.transcript",
            id = obj.str("id") ?: return null,
            text = obj.str("text").orEmpty(),
            final = obj.bool("final") == true,
        )
        "notice" -> obj.str("code")?.let { CallFrame.Notice(it, obj.long("minutes_left"), obj.long("seconds_left"), obj.str("voice")) }
        "error" -> CallFrame.Error(obj.str("code") ?: NETWORK_ERROR, obj.str("message")?.takeIf { it.isNotBlank() })
        "ended" -> CallFrame.Ended(obj.str("reason") ?: "hangup", obj.double("seconds")?.toLong(), obj.str("thread_id"))
        "pong" -> obj.long("t")?.let { CallFrame.Pong(it) }
        "task" -> CallFrame.Task(
            CallTask(
                id = obj.str("task_id") ?: return null,
                status = taskStatus(obj.str("status")) ?: return null,
                title = obj.str("title").orEmpty(),
                step = obj.str("step").orEmpty(),
                summary = obj.str("summary").orEmpty(),
            ),
        )
        else -> null
    }

    private fun taskStatus(value: String?): CallTaskStatus? = when (value) {
        "running" -> CallTaskStatus.Running
        "confirm" -> CallTaskStatus.Confirm
        "done" -> CallTaskStatus.Done
        "failed" -> CallTaskStatus.Failed
        "cancelled" -> CallTaskStatus.Cancelled
        else -> null
    }

    private fun state(value: String?): CallState? = when (value) {
        "listening" -> CallState.Listening
        "user_speaking" -> CallState.UserSpeaking
        "thinking" -> CallState.Thinking
        "bot_speaking" -> CallState.BotSpeaking
        else -> null
    }

    /** listening/user_speaking → searching, thinking → thinking, bot_speaking → working. */
    fun motion(state: CallState): BotMotion = when (state) {
        CallState.Listening, CallState.UserSpeaking -> BotMotion.Searching
        CallState.Thinking -> BotMotion.Thinking
        CallState.BotSpeaking -> BotMotion.Working
    }

    /** Replace the line with the same id and speaker, or add it at the end. */
    fun caption(lines: List<CaptionLine>, frame: CallFrame.Transcript, keep: Int = 40): List<CaptionLine> {
        val line = CaptionLine(frame.id, frame.fromUser, frame.text, frame.final)
        val index = lines.indexOfFirst { it.id == frame.id && it.fromUser == frame.fromUser }
        val next = if (index >= 0) lines.toMutableList().also { it[index] = line } else lines + line
        return next.takeLast(keep)
    }

    fun ping(sentAt: Long): String = buildJsonObject { put("type", "ping"); put("t", sentAt) }.toString()
    val interrupt: String = buildJsonObject { put("type", "interrupt") }.toString()
    val hangup: String = buildJsonObject { put("type", "hangup") }.toString()
    fun voice(id: String): String = buildJsonObject { put("type", "voice"); put("voice", id) }.toString()
    val taskCancel: String = buildJsonObject { put("type", "task.cancel") }.toString()
    fun taskConfirm(approve: Boolean): String = buildJsonObject { put("type", "task.confirm"); put("approve", approve) }.toString()

    /** Query for the call socket; [callId] and [resume] rejoin a dropped call. */
    fun socketQuery(token: String, threadId: String?, voice: String?, callId: String?, resume: String?): Map<String, String> = buildMap {
        put("token", token)
        threadId?.takeIf { it.isNotEmpty() }?.let { put("thread_id", it) }
        voice?.takeIf { it.isNotEmpty() }?.let { put("voice", it) }
        if (callId != null && resume != null) {
            put("call_id", callId)
            put("resume", resume)
        }
    }

    /** `GET /api/agents/{id}/voice-call`. */
    data class Settings(
        val voice: String?,
        val voiceIsDefault: Boolean,
        val available: Boolean,
        val unavailableCode: String?,
        val creditsPerMinute: Double?,
        /** `lynxce`, `own_key` or `none`; null from older servers. */
        val mode: String? = null,
        /** Spendable Lynxce credits; null when the server could not tell (dial anyway). */
        val creditsLeft: Double? = null,
        /** The Bot speaks first once the call connects. */
        val greeting: Boolean = true,
    )

    /** [avatar] is a public server path used exactly as given (`/api/voice-call/avatars/{id}.webp?v=…`); the `v` makes a replaced image a new URL, so caches key on the full URL. */
    data class Voice(
        val id: String,
        val name: String,
        val style: String?,
        val female: Boolean,
        val language: String?,
        val avatar: String? = null,
    )

    /** `GET /api/voice-call/preferences`. */
    data class Preferences(
        val voice: String?,
        val greeting: Boolean,
        /** `lynxce`, `own_key` or `none`. */
        val mode: String,
        val ownKey: OwnKey,
        val keyHelpUrl: String?,
    )

    /** The user's own 千问 key on the server; the key itself never comes back, only [keyHint]. */
    data class OwnKey(val allowed: Boolean, val configured: Boolean, val keyHint: String?)

    /** `POST /api/voice-call/own-key/test`. */
    data class KeyTest(val ok: Boolean, val code: String?, val message: String?)

    /** What tapping the call button does, from the Bot's call settings (mobile/PROTOCOL.md §V "Before dialing"). */
    sealed interface DialCheck {
        data object Dial : DialCheck
        /** Lynxce mode with less than a minute of credits: top up instead of dialing. */
        data class TopUp(val need: Double, val balance: Double) : DialCheck
        /** Local mode without the user's own 千问 key. */
        data object KeyRequired : DialCheck
        data class Unavailable(val code: String?) : DialCheck
    }

    fun dialCheck(settings: Settings): DialCheck {
        if (!settings.available) {
            return if (settings.unavailableCode == VOICE_CALL_KEY_REQUIRED) DialCheck.KeyRequired else DialCheck.Unavailable(settings.unavailableCode)
        }
        val rate = settings.creditsPerMinute
        val left = settings.creditsLeft
        if (settings.mode != MODE_OWN_KEY && rate != null && left != null && left < rate) return DialCheck.TopUp(rate, left)
        return DialCheck.Dial
    }

    /** How the line sounds, from the ping round trip (mobile/PROTOCOL.md §V `ping`). */
    enum class Network { Good, Fair, Poor }

    /** RTT under 300 ms is good, under [SLOW_RTT_MS] fair; slower, or a pong overdue, is poor. */
    fun network(rttMs: Long?, pongOverdue: Boolean): Network = when {
        pongOverdue -> Network.Poor
        rttMs == null || rttMs < 300 -> Network.Good
        rttMs <= SLOW_RTT_MS -> Network.Fair
        else -> Network.Poor
    }

    private fun rate(obj: JsonObject): Double? = obj.double("credits_per_minute")?.takeIf { it.isFinite() && it > 0 }

    /** `GET /api/voice-call/voices`. */
    data class Voices(val default: String?, val voices: List<Voice>)

    fun settings(json: JsonElement): Settings? {
        val obj = json.asObject() ?: return null
        return Settings(
            voice = obj.str("voice"),
            voiceIsDefault = obj.bool("voice_is_default") == true,
            available = obj.bool("available") == true,
            unavailableCode = obj.str("unavailable_code"),
            creditsPerMinute = rate(obj),
            mode = obj.str("mode"),
            creditsLeft = obj.double("credits_left")?.takeIf { it.isFinite() },
            greeting = obj.bool("greeting") != false,
        )
    }

    fun preferences(json: JsonElement): Preferences? {
        val obj = json.asObject() ?: return null
        val key = obj.obj("own_key")
        return Preferences(
            voice = obj.str("voice"),
            greeting = obj.bool("greeting") != false,
            mode = obj.str("mode") ?: "none",
            ownKey = OwnKey(
                allowed = key?.bool("allowed") == true,
                configured = key?.bool("configured") == true,
                keyHint = key?.str("key_hint")?.takeIf { it.isNotBlank() },
            ),
            keyHelpUrl = obj.str("key_help_url")?.takeIf { it.startsWith("https://") || it.startsWith("http://") },
        )
    }

    fun keyTest(json: JsonElement): KeyTest? {
        val obj = json.asObject() ?: return null
        return KeyTest(obj.bool("ok") == true, obj.str("code"), obj.str("message")?.takeIf { it.isNotBlank() })
    }

    fun greetingBody(greeting: Boolean): JsonObject = buildJsonObject { put("greeting", greeting) }
    fun ownKeyBody(apiKey: String): JsonObject = buildJsonObject { put("api_key", apiKey.trim()) }
    fun keyTestBody(apiKey: String?): JsonObject = buildJsonObject { apiKey?.trim()?.takeIf { it.isNotEmpty() }?.let { put("api_key", it) } }

    /**
     * The call card on a chat's "📞" history entry: top-level `octop_voice_call` (mobile/PROTOCOL.md §V); the
     * same object under `additional_kwargs` (raw LangChain messages) is read too.
     */
    fun record(row: JsonObject): VoiceCallRecord? {
        val card = row.obj(CARD_KEY) ?: row.obj("additional_kwargs")?.obj(CARD_KEY) ?: return null
        val id = card.str("call_id")?.takeIf { it.isNotBlank() } ?: return null
        val lines = card.arr("lines")?.objects().orEmpty().mapNotNull { line ->
            val text = line.str("text")?.trim()?.takeIf { it.isNotEmpty() } ?: return@mapNotNull null
            VoiceCallRecord.Line(line.str("role") == "user", text)
        }
        return VoiceCallRecord(
            callId = id,
            seconds = card.double("seconds")?.toLong()?.coerceAtLeast(0) ?: 0,
            mode = card.str("mode"),
            voice = card.str("voice"),
            lines = lines,
        )
    }

    /** The call a transcript entry belongs to (top-level `octop_voice_call_turn`). */
    fun turnOf(row: JsonObject): String? =
        (row.str(TURN_KEY) ?: row.obj("additional_kwargs")?.str(TURN_KEY))?.takeIf { it.isNotBlank() }

    private const val CARD_KEY = "octop_voice_call"
    private const val TURN_KEY = "octop_voice_call_turn"

    fun voices(json: JsonElement): Voices? {
        val obj = json.asObject() ?: return null
        val list = obj.arr("voices")?.objects().orEmpty().mapNotNull { voice ->
            val id = voice.str("id") ?: return@mapNotNull null
            Voice(
                id,
                voice.str("name") ?: id,
                voice.str("style"),
                voice.str("gender") == "female",
                voice.str("language"),
                voice.str("avatar")?.takeIf { it.startsWith("/") || it.startsWith("http") },
            )
        }
        return Voices(obj.str("default"), list)
    }

    fun voiceBody(voice: String?): JsonObject = buildJsonObject {
        if (voice == null) put("voice", kotlinx.serialization.json.JsonNull) else put("voice", voice)
    }

    /** mm:ss (or h:mm:ss past an hour). */
    fun clock(seconds: Long): String {
        val s = seconds.coerceAtLeast(0)
        return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%02d:%02d".format(s / 60, s % 60)
    }
}
