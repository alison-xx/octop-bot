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
    /** Outputs to choose from, and the one in use. */
    val routes: List<AudioRoute> = emptyList(),
    val route: AudioRoute? = null,
    /** Captions expanded to the whole conversation (else the latest line). */
    val captions: Boolean = false,
    val lines: List<CaptionLine> = emptyList(),
    val weakNetwork: Boolean = false,
    /** The last ping round trip. */
    val rttMs: Long? = null,
    val network: CallProtocol.Network = CallProtocol.Network.Good,
    /** A phone call, alarm or another recorder has the audio: the microphone is silent until it ends. */
    val paused: Boolean = false,
    /** The latest banner (`low_balance`, `time_limit`, `reconnecting`); null when none. */
    val notice: CallFrame.Notice? = null,
    val error: CallError? = null,
    val endReason: String? = null,
    val threadId: String? = null,
    val voice: String? = null,
    /** Counts the user's cut-ins, for a light tap on screen. */
    val interrupts: Int = 0,
    /** Counts warnings worth a buzz (low balance). */
    val alerts: Int = 0,
    /** The Bot task this call started (the chip above the controls); finished ones fold away after [CallManager.TASK_FOLD_MS]. */
    val task: CallTask? = null,
    /** Stop / approve / refuse was sent; the chip's buttons wait for the next task frame. */
    val taskPending: Boolean = false,
    /** A new number for every call, so screens can tell calls apart. */
    val serial: Long = 0,
) {
    val active: Boolean get() = bot != null && phase != CallPhase.Ended
    val speaker: Boolean get() = route?.kind == RouteKind.Speaker

    /** The Bot is carrying out a task for this call ("执行中" on the floating window). */
    val working: Boolean get() = task?.status == CallTaskStatus.Running || task?.status == CallTaskStatus.Confirm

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

    /** Set to open Settings → Voice calls (own key missing or rejected); the app clears it once shown. */
    val settingsRequests = MutableStateFlow(false)

    /** The call screen is on screen (the activity may go picture-in-picture on Home). */
    val screenVisible = MutableStateFlow(false)

    /** The activity is in picture-in-picture: the call screen draws its compact form. */
    val pictureInPicture = MutableStateFlow(false)

    /** Loudness 0…1 for the halo: the Bot's voice while it talks, else the microphone. */
    val level: Float get() = session?.audio?.level ?: 0f

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private class Request(val server: ServerBackend, val botId: String, val threadId: String?, val haptics: Boolean)
    private var pending: Request? = null
    @Volatile private var session: Session? = null
    @Volatile private var onScreen = true

    /** Whether the call screen is what the user sees (drives the earpiece proximity sensor). */
    internal fun setOnScreen(visible: Boolean) {
        onScreen = visible
        session?.audio?.onScreen = visible
    }
    private var serial = 0L

    /**
     * Dial [bot] (the app must be in the foreground: Android only lets a visible app start the microphone).
     * [threadId] is the open conversation, where the call's transcript is saved.
     */
    fun start(
        context: Context,
        server: ServerBackend,
        bot: BotProfile,
        threadId: String?,
        settings: CallProtocol.Settings,
        haptics: Boolean,
    ) {
        if (_state.value.active) return
        pending = Request(server, bot.id, threadId, haptics)
        _state.value = CallUiState(
            bot = CallBot(bot.id, bot.name, bot.look),
            phase = CallPhase.Connecting,
            threadId = threadId,
            voice = settings.voice,
            serial = ++serial,
        )
        // The voice's portrait for the call screen.
        scope.launch { CallVoiceCatalog.load(server, refresh = true) }
        runCatching {
            ContextCompat.startForegroundService(context, Intent(context, CallService::class.java).setAction(CallService.ACTION_START))
        }.onFailure { startFailed() }
    }

    /** The microphone service could not start (or enter the foreground): the call ends before it began. */
    internal fun startFailed() {
        pending = null
        if (!_state.value.active || session != null) return
        _state.update { state -> state.copy(phase = CallPhase.Ended, error = CallError(MIC_FAILED, null), endReason = "error") }
    }

    /** From [CallService], once it is in the foreground. */
    internal fun begin(context: Context) {
        val request = pending ?: return
        pending = null
        val inject = if (BuildConfig.DEBUG) File(context.filesDir, INJECT_FILE).takeIf { it.isFile } else null
        session = Session(context.applicationContext, request, inject).also {
            it.audio.onScreen = onScreen
            scope.launch { it.run() }
        }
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
        session?.let {
            it.audio.muted = muted
            it.cue(if (muted) Cue.MuteOn else Cue.MuteOff)
        }
        _state.update { it.copy(muted = muted) }
    }

    /** Speaker on/off; with a headset, off means the headset. */
    fun toggleSpeaker(context: Context) {
        val session = session ?: return
        val on = !_state.value.speaker
        // Nothing to flip to (a phone or emulator without an earpiece): keep the route and the default.
        if (_state.value.routes.none { it.kind == (if (on) RouteKind.Speaker else RouteKind.Earpiece) }) return
        CallPrefs.setSpeakerByDefault(context, on)
        scope.launch { session.audio.setSpeaker(on) }
    }

    /** From the output chooser; speaker/earpiece also becomes the default for the next call. */
    fun setRoute(context: Context, route: AudioRoute) {
        val session = session ?: return
        if (route.kind == RouteKind.Speaker || route.kind == RouteKind.Earpiece) CallPrefs.setSpeakerByDefault(context, route.kind == RouteKind.Speaker)
        scope.launch { session.audio.setRoute(route) }
    }

    fun toggleCaptions() = _state.update { it.copy(captions = !it.captions) }

    /** Tap on the character: stop the Bot now. */
    fun interrupt() = session?.post(Event.Interrupt)

    /** Switch voices mid-call (~1 s; saved for this Bot too). */
    fun changeVoice(id: String) = session?.post(Event.Voice(id))

    /** Stop the running task (the chip's stop button). */
    fun cancelTask() = session?.post(Event.TaskCancel)

    /** Approve or refuse a task waiting for the user. */
    fun confirmTask(approve: Boolean) = session?.post(Event.TaskConfirm(approve))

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
        data class Paused(val paused: Boolean) : Event
        data object TaskCancel : Event
        data class TaskConfirm(val approve: Boolean) : Event
        data class TaskFold(val task: CallTask) : Event
    }

    private class Session(private val context: Context, private val request: Request, inject: File?) {
        private val events = Channel<Event>(Channel.UNLIMITED)
        val audio: CallAudio = CallAudio(
            context,
            inject,
            onFrame = ::sendAudio,
            onMicFailed = { post(Event.MicFailed) },
            onRoutes = { routes, route -> _state.update { it.copy(routes = routes, route = route) } },
            onSpeaking = { speaking -> if (!speaking) cues.botQuiet() },
            onPaused = { post(Event.Paused(it)) },
        )
        private val cues: CallCues = CallCues(context, request.haptics, onSound = { millis -> audio.quietFor(millis) })
        private var voiceChangedAt = 0L
        private var wasLive = false

        /** A cue now (never over the Bot's voice). */
        fun cue(cue: Cue) = cues.play(cue, botSpeaking = audio.speaking || _state.value.state == CallState.BotSpeaking)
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
        /** Ticks (one ping each) since [pingSentAt] went unanswered. */
        private var missedTicks = 0
        private var slowRtt = false
        private var reconnectJob: Job? = null
        private var ticker: Job? = null
        private var taskFold: Job? = null

        fun post(event: Event) {
            events.trySend(event)
        }

        suspend fun run() {
            cues.startDialing()
            audio.start(CallPrefs.speakerByDefault(context))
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

        /** Best effort, a few seconds at most: resume the dropped call only to hang it up. */
        private fun sendHangupOnResume() {
            val call = callId ?: return
            val token = resume ?: return
            val url = request.server.callSocketUrl(request.botId, request.threadId, null, call, token)
            val hangup = Http.client.newWebSocket(Http.request(url).build(), object : WebSocketListener() {})
            // Queued until the socket opens; the server answers `ended` and closes.
            hangup.send(CallProtocol.hangup)
            scope.launch {
                delay(DROPPED_HANGUP_WAIT_MS)
                hangup.close(1000, null)
            }
        }

        /** A half-open connection: drop it without a close frame (the server keeps the call) and resume. */
        private fun dropSilentSocket() {
            val dead = socket
            closedSocket = generation
            dead?.cancel()
            closed(1006)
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
                        // Reconnecting: the old socket is gone, so tell the server on a short resumed one, or it
                        // keeps the call (and bills) through its 30 s resume window.
                        if (droppedAt != null) sendHangupOnResume()
                        finish("hangup", null, null)
                    }
                }
                Event.HangupTimeout -> finish("hangup", null, null)
                Event.Interrupt -> if (ready) {
                    socket?.send(CallProtocol.interrupt)
                    audio.clearPlayback()
                    cue(Cue.Interrupt)
                    _state.update { it.copy(interrupts = it.interrupts + 1, state = CallState.Listening) }
                }
                is Event.Paused -> {
                    // The Bot shouldn't talk on into a phone call.
                    if (event.paused && ready && _state.value.state == CallState.BotSpeaking) socket?.send(CallProtocol.interrupt)
                    _state.update { it.copy(paused = event.paused) }
                }
                is Event.Voice -> {
                    voiceChangedAt = SystemClock.elapsedRealtime()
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
                Event.TaskCancel -> if (ready && socket?.send(CallProtocol.taskCancel) == true) _state.update { it.copy(taskPending = true) }
                is Event.TaskConfirm -> if (ready && socket?.send(CallProtocol.taskConfirm(event.approve)) == true) _state.update { it.copy(taskPending = true) }
                // Only if no newer frame replaced it meanwhile.
                is Event.TaskFold -> if (_state.value.task == event.task) _state.update { it.copy(task = null) }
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
                    // Pings on the old socket will never be answered.
                    pingSentAt = null
                    missedTicks = 0
                    reconnectJob?.cancel()
                    val now = SystemClock.elapsedRealtime()
                    val wall = System.currentTimeMillis()
                    cues.stopDialing()
                    if (!wasLive) cue(Cue.Connected) else if (_state.value.phase == CallPhase.Reconnecting) cue(Cue.Reconnected)
                    wasLive = true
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
                    cue(Cue.Interrupt)
                    _state.update { it.copy(interrupts = it.interrupts + 1) }
                }
                is CallFrame.Transcript -> _state.update { it.copy(lines = CallProtocol.caption(it.lines, frame)) }
                is CallFrame.Notice -> {
                    // A voice change reconnects upstream too; that one is the user's own doing, so no cue.
                    val ownVoiceChange = SystemClock.elapsedRealtime() - voiceChangedAt < VOICE_CHANGE_QUIET_MS
                    when (frame.code) {
                        "reconnecting" -> if (!ownVoiceChange) cue(Cue.Reconnecting)
                        "reconnected" -> if (!ownVoiceChange) cue(Cue.Reconnected)
                        "low_balance", "time_limit" -> cue(Cue.Warning)
                    }
                    _state.update {
                        when (frame.code) {
                            "reconnected" -> it.copy(notice = null, voice = frame.voice ?: it.voice)
                            "low_balance", "time_limit" -> it.copy(notice = frame, alerts = it.alerts + 1)
                            else -> it.copy(notice = frame)
                        }
                    }
                }
                is CallFrame.Error -> _state.update { it.copy(error = CallError(frame.code, frame.message)) }
                is CallFrame.Ended -> finish(frame.reason, frame.seconds, frame.threadId)
                is CallFrame.Task -> {
                    taskFold?.cancel()
                    if (frame.task.status.finished) {
                        taskFold = scope.launch {
                            delay(TASK_FOLD_MS)
                            post(Event.TaskFold(frame.task))
                        }
                    }
                    _state.update { it.copy(task = frame.task, taskPending = false) }
                }
                is CallFrame.Pong -> {
                    pingSentAt = null
                    missedTicks = 0
                    val rtt = (SystemClock.elapsedRealtime() - frame.sentAt).coerceAtLeast(0)
                    slowRtt = rtt > CallProtocol.SLOW_RTT_MS
                    _state.update { it.copy(weakNetwork = slowRtt, rttMs = rtt, network = CallProtocol.network(rtt, pongOverdue = false)) }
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
                    if (_state.value.phase != CallPhase.Reconnecting) cue(Cue.Reconnecting)
                    _state.update { it.copy(phase = CallPhase.Reconnecting, network = CallProtocol.Network.Poor) }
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
            if (waiting != null && ++missedTicks >= CallProtocol.PINGS_BEFORE_RESUME) {
                dropSilentSocket()
                return
            }
            _state.update { it.copy(weakNetwork = slowRtt || lost, network = CallProtocol.network(it.rttMs, lost)) }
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
            taskFold?.cancel()
            socket?.close(1000, null)
            socket = null
            cues.stopDialing()
            val failed = _state.value.error != null || (reason == "error" && !hangingUp)
            val last = if (failed) Cue.Failed else Cue.Ended
            cues.play(last, botSpeaking = false)
            // The tone plays on the call's route; the phone gets its audio mode back once it has sounded.
            audio.stop(restoreAfterMs = last.millis + 150)
            cues.release(afterMs = 1_000)
            _state.update {
                it.copy(
                    phase = CallPhase.Ended,
                    endReason = reason,
                    endedSeconds = seconds ?: it.seconds(),
                    threadId = threadId ?: it.threadId,
                    weakNetwork = false,
                    notice = null,
                    paused = false,
                    task = null,
                    taskPending = false,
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
    /** How long the hang-up sent on a resumed socket (while reconnecting) may take. */
    private const val DROPPED_HANGUP_WAIT_MS = 3_000L
    private const val VOICE_CHANGE_QUIET_MS = 5_000L
    /** A finished task stays on screen this long. */
    const val TASK_FOLD_MS = 6_000L
}
