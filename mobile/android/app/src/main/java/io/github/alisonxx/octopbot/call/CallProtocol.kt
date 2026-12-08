package io.github.alisonxx.octopbot.call

import io.github.alisonxx.octopbot.model.BotMotion
import io.github.alisonxx.octopbot.net.Http
import io.github.alisonxx.octopbot.net.arr
import io.github.alisonxx.octopbot.net.asObject
import io.github.alisonxx.octopbot.net.bool
import io.github.alisonxx.octopbot.net.double
import io.github.alisonxx.octopbot.net.long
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
}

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
    )

    data class Voice(val id: String, val name: String, val style: String?, val female: Boolean, val language: String?)

    /** `GET /api/voice-call/voices`. */
    data class Voices(val default: String?, val voices: List<Voice>)

    fun settings(json: JsonElement): Settings? {
        val obj = json.asObject() ?: return null
        return Settings(
            voice = obj.str("voice"),
            voiceIsDefault = obj.bool("voice_is_default") == true,
            available = obj.bool("available") == true,
            unavailableCode = obj.str("unavailable_code"),
            creditsPerMinute = obj.double("credits_per_minute")?.takeIf { it.isFinite() && it > 0 },
        )
    }

    fun voices(json: JsonElement): Voices? {
        val obj = json.asObject() ?: return null
        val list = obj.arr("voices")?.objects().orEmpty().mapNotNull { voice ->
            val id = voice.str("id") ?: return@mapNotNull null
            Voice(id, voice.str("name") ?: id, voice.str("style"), voice.str("gender") == "female", voice.str("language"))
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
