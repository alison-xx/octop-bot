package io.github.alisonxx.octopbot.call

import android.content.Context
import android.content.Intent
import android.os.SystemClock
import androidx.core.content.ContextCompat
import io.github.alisonxx.octopbot.BuildConfig
import io.github.alisonxx.octopbot.model.BotMotion
import io.github.alisonxx.octopbot.model.BotProfile
import io.github.alisonxx.octopbot.model.Look
import io.github.alisonxx.octopbot.net.Http
import io.github.alisonxx.octopbot.net.ServerBackend
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.io.File

/** A Bot on the line. */
data class CallBot(val id: String, val name: String, val look: Look)

enum class CallPhase { Connecting, Live, Reconnecting, Ending, Ended }

data class CallError(val code: String, val message: String?)

/** Everything the call screen and the notification show; one call at a time. */
data class CallUiState(
    val bot: CallBot? = null,
    val phase: CallPhase = CallPhase.Ended,
    /** [SystemClock.elapsedRealtime] at 00:00, once connected. */
    val startedAt: Long? = null,
    /** Wall-clock start, for the notification's chronometer. */
    val startedAtWall: Long? = null,
    val endedSeconds: Long? = null,
    val state: CallState = CallState.Listening,
    val muted: Boolean = false,
    val speaker: Boolean = true,
    val captions: Boolean = true,
    val lines: List<CaptionLine> = emptyList(),
    val weakNetwork: Boolean = false,
    /** The latest banner (`low_balance`, `time_limit`, `reconnecting`); null when none. */
    val notice: CallFrame.Notice? = null,
    val error: CallError? = null,
    val endReason: String? = null,
    val threadId: String? = null,
    val voice: String? = null,
    val creditsPerMinute: Double? = null,
    /** Counts the user's cut-ins, for a light tap on screen. */
    val interrupts: Int = 0,
    /** Counts warnings worth a buzz (low balance). */
    val alerts: Int = 0,
    /** A new number for every call, so screens can tell calls apart. */
    val serial: Long = 0,
) {
    val active: Boolean get() = bot != null && phase != CallPhase.Ended
    val motion: BotMotion get() = if (phase == CallPhase.Live) CallProtocol.motion(state) else BotMotion.Idle

    fun seconds(now: Long = SystemClock.elapsedRealtime()): Long =
        endedSeconds ?: startedAt?.let { (now - it) / 1000 } ?: 0
}

/**
 * The live call (mobile/PROTOCOL.md §V), kept outside any screen: [CallService] holds the process in the
 * foreground while it runs, and the call screen and notification only read [state].
 */
object CallManager {
    private val _state = MutableStateFlow(CallUiState())
    val state: StateFlow<CallUiState> = _state

    /** Set when the notification asks to show the call screen; the app clears it once shown. */
    val showRequests = MutableStateFlow(false)

    /** Loudness 0…1 for the halo: the Bot's voice while it talks, else the microphone. */
    val level: Float get() = session?.audio?.level ?: 0f

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private class Request(val server: ServerBackend, val botId: String, val threadId: String?)
    private var pending: Request? = null
    @Volatile private var session: Session? = null
    private var serial = 0L

    /**
     * Dial [bot] (the app must be in the foreground: Android only lets a visible app start the microphone).
     * [threadId] is the open conversation, where the call's transcript is saved.
     */
    fun start(context: Context, server: ServerBackend, bot: BotProfile, threadId: String?, creditsPerMinute: Double?) {
        if (_state.value.active) return
        pending = Request(server, bot.id, threadId)
        _state.value = CallUiState(
            bot = CallBot(bot.id, bot.name, bot.look),
            phase = CallPhase.Connecting,
            threadId = threadId,
            creditsPerMinute = creditsPerMinute,
            serial = ++serial,
        )
        runCatching {
            ContextCompat.startForegroundService(context, Intent(context, CallService::class.java).setAction(CallService.ACTION_START))
        }.onFailure {
            pending = null
            _state.update { state -> state.copy(phase = CallPhase.Ended, error = CallError(MIC_FAILED, null), endReason = "error") }
        }
    }

    /** From [CallService], once it is in the foreground. */
    internal fun begin(context: Context) {
        val request = pending ?: return
        pending = null
        val inject = if (BuildConfig.DEBUG) File(context.filesDir, INJECT_FILE).takeIf { it.isFile } else null
        session = Session(context.applicationContext, request, inject).also { scope.launch { it.run() } }
    }

    fun hangup() {
        session?.post(Event.Hangup) ?: run {
            // Still waiting for the service: nothing is open yet.
            pending = null
            if (_state.value.active) _state.update { it.copy(phase = CallPhase.Ended, endReason = "hangup") }
        }
    }

    fun toggleMute() {
        val muted = !_state.value.muted
        session?.audio?.muted = muted
        _state.update { it.copy(muted = muted) }
    }

    fun toggleSpeaker() {
        val on = !_state.value.speaker
        session?.audio?.setSpeaker(on)
        _state.update { it.copy(speaker = on) }
    }

    fun toggleCaptions() = _state.update { it.copy(captions = !it.captions) }

    /** Tap on the character: stop the Bot now. */
    fun interrupt() = session?.post(Event.Interrupt)

    /** Switch voices mid-call (~1 s; saved for this Bot too). */
    fun changeVoice(id: String) = session?.post(Event.Voice(id))

    /** The ended call was shown; forget it. */
    fun dismiss() {
        if (!_state.value.active) _state.value = CallUiState(serial = serial)
    }

    private sealed interface Event {
        data class Text(val socket: Int, val text: String) : Event
        data class Closed(val socket: Int, val code: Int) : Event
        data object Reconnect : Event
        data object Hangup : Event
        data object HangupTimeout : Event
        data object Interrupt : Event
        data class Voice(val id: String) : Event
        data object MicFailed : Event
        data object Tick : Event
    }

    private class Session(private val context: Context, private val request: Request, inject: File?) {
        private val events = Channel<Event>(Channel.UNLIMITED)
        val audio = CallAudio(context, inject, onFrame = ::sendAudio, onMicFailed = { post(Event.MicFailed) })
        @Volatile private var socket: WebSocket? = null
        /** Which socket is current; events from older ones are ignored. */
        @Volatile private var generation = 0
        private var closedSocket = 0
        @Volatile private var ready = false
        @Volatile private var finished = false
        private var callId: String? = null
        private var resume: String? = null
        private var voice: String? = null
        private var hangingUp = false
        private var droppedAt: Long? = null
        private var attempt = 0
        private var pingSentAt: Long? = null
        private var slowRtt = false
        private var reconnectJob: Job? = null
        private var ticker: Job? = null

        fun post(event: Event) {
            events.trySend(event)
        }

        suspend fun run() {
            audio.start()
            val speaker = !audio.headsetConnected()
            audio.setSpeaker(speaker)
            _state.update { it.copy(speaker = speaker) }
            connect()
            ticker = scope.launch {
                while (isActive) {
                    delay(CallProtocol.PING_EVERY_MS)
                    post(Event.Tick)
                }
            }
            for (event in events) {
                handle(event)
                if (finished) break
            }
        }

        private fun connect() {
            val id = ++generation
            ready = false
            val url = request.server.callSocketUrl(request.botId, request.threadId, voice, callId, resume)
            socket = Http.client.newWebSocket(
                Http.request(url).build(),
                object : WebSocketListener() {
                    override fun onMessage(webSocket: WebSocket, text: String) = post(Event.Text(id, text))

                    override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                        if (id == generation && !finished) audio.play(bytes.toByteArray())
                    }

                    override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                        webSocket.close(1000, null)
                        post(Event.Closed(id, code))
                    }

                    override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = post(Event.Closed(id, code))

                    override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) =
                        post(Event.Closed(id, if (response?.code == 401) CallProtocol.CLOSE_AUTH else 1006))
                },
            )
        }

        private fun sendAudio(frame: ByteArray) {
            if (ready && !finished) socket?.send(frame.toByteString())
        }

        private fun handle(event: Event) {
            when (event) {
                is Event.Text -> if (event.socket == generation) CallProtocol.parse(event.text)?.let(::frame)
                // onClosing and onClosed both report the same socket; act once.
                is Event.Closed -> if (event.socket == generation && event.socket != closedSocket) {
                    closedSocket = event.socket
                    closed(event.code)
                }
                Event.Reconnect -> if (!finished && !hangingUp) connect()
                Event.Hangup -> {
                    hangingUp = true
                    if (ready) {
                        _state.update { it.copy(phase = CallPhase.Ending) }
                        socket?.send(CallProtocol.hangup)
                        scope.launch {
                            delay(HANGUP_WAIT_MS)
                            post(Event.HangupTimeout)
                        }
                    } else {
                        finish("hangup", null, null)
                    }
                }
                Event.HangupTimeout -> finish("hangup", null, null)
                Event.Interrupt -> if (ready) {
                    socket?.send(CallProtocol.interrupt)
                    audio.clearPlayback()
                    _state.update { it.copy(interrupts = it.interrupts + 1) }
                }
                is Event.Voice -> {
                    voice = event.id
                    if (ready) socket?.send(CallProtocol.voice(event.id))
                    _state.update { it.copy(voice = event.id) }
                }
                Event.MicFailed -> {
                    _state.update { it.copy(error = CallError(MIC_FAILED, null)) }
                    if (ready) socket?.send(CallProtocol.hangup)
                    finish("error", null, null)
                }
                Event.Tick -> tick()
            }
        }

        private fun frame(frame: CallFrame) {
            when (frame) {
                is CallFrame.Ready -> {
                    callId = frame.callId
                    resume = frame.resume
                    if (voice == null) voice = frame.voice
                    ready = true
                    droppedAt = null
                    attempt = 0
                    reconnectJob?.cancel()
                    val now = SystemClock.elapsedRealtime()
                    val wall = System.currentTimeMillis()
                    _state.update {
                        it.copy(
                            phase = if (hangingUp) CallPhase.Ending else CallPhase.Live,
                            startedAt = it.startedAt.takeIf { frame.resumed } ?: (now - frame.elapsed * 1000),
                            startedAtWall = it.startedAtWall.takeIf { frame.resumed } ?: (wall - frame.elapsed * 1000),
                            threadId = frame.threadId ?: it.threadId,
                            voice = frame.voice ?: it.voice,
                            notice = it.notice?.takeUnless { notice -> notice.code == "reconnecting" },
                            weakNetwork = false,
                        )
                    }
                    if (hangingUp) socket?.send(CallProtocol.hangup)
                }
                is CallFrame.State -> {
                    // Belt and braces: the user started talking, so whatever the Bot still had queued is stale.
                    if (frame.state == CallState.UserSpeaking) audio.clearPlayback()
                    _state.update { it.copy(state = frame.state) }
                }
                CallFrame.Interrupted -> {
                    audio.clearPlayback()
                    _state.update { it.copy(interrupts = it.interrupts + 1) }
                }
                is CallFrame.Transcript -> _state.update { it.copy(lines = CallProtocol.caption(it.lines, frame)) }
                is CallFrame.Notice -> _state.update {
                    when (frame.code) {
                        "reconnected" -> it.copy(notice = null, voice = frame.voice ?: it.voice)
                        "low_balance" -> it.copy(notice = frame, alerts = it.alerts + 1)
                        else -> it.copy(notice = frame)
                    }
                }
                is CallFrame.Error -> _state.update { it.copy(error = CallError(frame.code, frame.message)) }
                is CallFrame.Ended -> finish(frame.reason, frame.seconds, frame.threadId)
                is CallFrame.Pong -> {
                    pingSentAt = null
                    slowRtt = SystemClock.elapsedRealtime() - frame.sentAt > CallProtocol.SLOW_RTT_MS
                    _state.update { it.copy(weakNetwork = slowRtt) }
                }
            }
        }

        private fun closed(code: Int) {
            ready = false
            socket = null
            when {
                finished -> Unit
                hangingUp -> finish("hangup", null, null)
                code == CallProtocol.CLOSE_UNKNOWN_CALL -> finish("timeout", null, null)
                code == CallProtocol.CLOSE_AUTH || code == CallProtocol.CLOSE_NOT_OWNER -> {
                    _state.update { it.copy(error = it.error ?: CallError(if (code == CallProtocol.CLOSE_AUTH) AUTH_FAILED else CallProtocol.AGENT_NOT_FOUND, null)) }
                    finish("error", null, null)
                }
                // A fatal error frame came first, or the call never connected: nothing to resume.
                _state.value.error != null || callId == null -> {
                    _state.update { it.copy(error = it.error ?: CallError(CallProtocol.NETWORK_ERROR, null)) }
                    finish("error", null, null)
                }
                else -> {
                    val now = SystemClock.elapsedRealtime()
                    val since = droppedAt ?: now.also { droppedAt = it }
                    if (now - since > CallProtocol.RESUME_WINDOW_MS) {
                        _state.update { it.copy(error = CallError(CallProtocol.NETWORK_ERROR, null)) }
                        finish("error", null, null)
                        return
                    }
                    _state.update { it.copy(phase = CallPhase.Reconnecting) }
                    audio.clearPlayback()
                    val wait = CallProtocol.RESUME_BACKOFF_MS[minOf(attempt, CallProtocol.RESUME_BACKOFF_MS.lastIndex)]
                    attempt++
                    reconnectJob = scope.launch {
                        delay(wait)
                        post(Event.Reconnect)
                    }
                }
            }
        }

        private fun tick() {
            if (!ready) return
            val now = SystemClock.elapsedRealtime()
            val waiting = pingSentAt
            val lost = waiting != null && now - waiting > CallProtocol.PONG_TIMEOUT_MS
            _state.update { it.copy(weakNetwork = slowRtt || lost) }
            // One ping at a time, so a missing pong is measured from the first one unanswered.
            if (waiting == null) pingSentAt = now
            socket?.send(CallProtocol.ping(now))
        }

        private fun finish(reason: String, seconds: Long?, threadId: String?) {
            if (finished) return
            finished = true
            ready = false
            ticker?.cancel()
            reconnectJob?.cancel()
            socket?.close(1000, null)
            socket = null
            audio.stop()
            _state.update {
                it.copy(
                    phase = CallPhase.Ended,
                    endReason = reason,
                    endedSeconds = seconds ?: it.seconds(),
                    threadId = threadId ?: it.threadId,
                    weakNetwork = false,
                    notice = null,
                )
            }
            if (session === this) session = null
        }
    }

    /** Debug builds: `filesDir/voice-inject.wav` (16 kHz mono) replaces the microphone. */
    const val INJECT_FILE = "voice-inject.wav"
    /** Local error codes (not from the server). */
    const val MIC_FAILED = "MIC_FAILED"
    const val AUTH_FAILED = "AUTH_FAILED"
    private const val HANGUP_WAIT_MS = 2_500L
}
