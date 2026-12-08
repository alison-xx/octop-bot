package io.github.alisonxx.octopbot.call

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioRecordingConfiguration
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import java.io.File
import java.util.concurrent.Executor
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/**
 * The phone side of a call: the microphone (16 kHz, 40 ms frames, echo cancelling where available), the Bot's
 * voice (24 kHz), the communication audio mode and the output route (speaker, earpiece, headsets). Audio focus
 * is held only while the Bot is speaking (transient, may duck), so a game or music keeps playing.
 *
 * A phone call, an alarm or another app taking the microphone pauses the call ([onPaused]): the microphone sends
 * silence and the Bot's voice is dropped until it ends.
 *
 * [inject] (debug builds) replaces the microphone with a 16-bit WAV played at real-time pace, then silence.
 */
internal class CallAudio(
    context: Context,
    private val inject: File?,
    /** One 40 ms PCM16LE frame, from the mic thread. Zeros while muted. */
    private val onFrame: (ByteArray) -> Unit,
    /** The microphone could not be opened. */
    private val onMicFailed: () -> Unit,
    /** The outputs or the current one changed (any thread). */
    private val onRoutes: (routes: List<AudioRoute>, current: AudioRoute?) -> Unit = { _, _ -> },
    /** The Bot's voice started (true) or ran out (false) on the player thread. */
    private val onSpeaking: (Boolean) -> Unit = {},
    /** A phone call / alarm / another recorder paused the call, or let it go on. */
    private val onPaused: (Boolean) -> Unit = {},
) {
    private val audio = context.getSystemService(AudioManager::class.java)
    private val power = context.getSystemService(PowerManager::class.java)
    private val main = Handler(Looper.getMainLooper())
    private val mainExecutor = Executor { main.post(it) }
    private val previousMode = audio.mode
    @Suppress("DEPRECATION")
    private val previousSpeaker = audio.isSpeakerphoneOn
    @Volatile var muted = false
    @Volatile private var running = true
    private val switcher = java.util.concurrent.Executors.newSingleThreadExecutor()
    /** Loudness 0…1 of whatever is louder right now: the Bot's voice playing, or the microphone. */
    @Volatile var level = 0f
        private set
    @Volatile private var micLevel = 0f
    @Volatile private var botLevel = 0f
    /** Cues are sounding until then: the microphone sends silence so they never reach the model. */
    @Volatile private var quietUntil = 0L
    private val echoGuard = EchoGuard()
    private val player = Player()
    private val mic = Thread(::record, "call-mic")
    @Volatile private var recordSession = 0

    // Routes
    @Volatile var routes: List<AudioRoute> = emptyList()
        private set
    @Volatile var route: AudioRoute? = null
        private set
    /** The legacy (pre-Android 12) route chosen through the speakerphone switch / SCO. */
    private var legacyRoute = CallRoutes.LEGACY_SPEAKER
    private var speakerByDefault = true
    private val proximity: PowerManager.WakeLock? =
        if (power.isWakeLockLevelSupported(PowerManager.PROXIMITY_SCREEN_OFF_WAKE_LOCK)) {
            power.newWakeLock(PowerManager.PROXIMITY_SCREEN_OFF_WAKE_LOCK, "octopbot:call-proximity").apply { setReferenceCounted(false) }
        } else {
            null
        }

    // Pausing
    private val pauses = HashSet<String>()
    val paused: Boolean get() = synchronized(pauses) { pauses.isNotEmpty() }

    private val devices = object : AudioDeviceCallback() {
        override fun onAudioDevicesAdded(addedDevices: Array<out AudioDeviceInfo>) = devicesChanged()
        override fun onAudioDevicesRemoved(removedDevices: Array<out AudioDeviceInfo>) = devicesChanged()
    }
    private var communicationListener: Any? = null
    private var modeListener: Any? = null
    private var recordingCallback: AudioManager.AudioRecordingCallback? = null

    /** [speakerDefault]: start on the speaker (else the earpiece) when no headset is connected. */
    fun start(speakerDefault: Boolean) {
        latest = this
        speakerByDefault = speakerDefault
        audio.mode = AudioManager.MODE_IN_COMMUNICATION
        routes = listRoutes()
        CallRoutes.preferred(routes, speakerDefault)?.let { apply(it) }
        audio.registerAudioDeviceCallback(devices, main)
        listen()
        report()
        player.start()
        mic.start()
    }

    /** The Bot's next 24 kHz samples, in order. */
    fun play(pcm: ByteArray) {
        if (running && !paused) player.queue.offer(pcm)
    }

    /** Drop every queued sample now (the user cut in). */
    fun clearPlayback() = player.clear()

    /** The Bot's voice is coming out right now. */
    val speaking: Boolean get() = player.speaking

    /** A cue sounds for [millis]: keep it out of the microphone. */
    fun quietFor(millis: Long) {
        quietUntil = maxOf(quietUntil, SystemClock.elapsedRealtime() + millis + 80)
    }

    /** The call screen is in front of the user (not the floating window, not another app). */
    @Volatile var onScreen = true
        set(value) {
            field = value
            proximity()
        }

    /** Move the call to [target], fading the Bot's voice out and back in so the switch doesn't pop. */
    fun setRoute(target: AudioRoute) {
        // After stop() a late switch would leave the phone's audio routed to the speaker or earpiece.
        if (!running || target == route) return
        player.fade(to = 0f, millis = 60)
        apply(target)
        report()
        player.fade(to = 1f, millis = 120, delay = 80)
    }

    /** Speaker on, or back to the earpiece (or the headset when one is connected). */
    fun setSpeaker(on: Boolean) {
        val target = if (on) routes.firstOrNull { it.kind == RouteKind.Speaker } else {
            routes.firstOrNull { CallRoutes.isHeadset(it.kind) } ?: routes.firstOrNull { it.kind == RouteKind.Earpiece }
        }
        target?.let(::setRoute)
    }

    /**
     * Stop everything and give the phone its audio mode back, [restoreAfterMs] later (the last cue still sounds on
     * the call's route meanwhile).
     */
    fun stop(restoreAfterMs: Long = 0) {
        running = false
        switcher.shutdown()
        player.queue.clear()
        player.interrupt()
        mic.interrupt()
        runCatching { player.join(500) }
        runCatching { mic.join(500) }
        player.release()
        runCatching { audio.unregisterAudioDeviceCallback(devices) }
        unlisten()
        proximity?.takeIf { it.isHeld }?.release()
        if (restoreAfterMs > 0) main.postDelayed(::restoreMode, restoreAfterMs) else restoreMode()
    }

    private fun restoreMode() {
        // A newer call has the audio by now: leave its mode and route alone.
        if (latest !== this) return
        latest = null
        if (Build.VERSION.SDK_INT >= 31) {
            audio.clearCommunicationDevice()
        } else {
            @Suppress("DEPRECATION")
            if (legacyRoute == CallRoutes.LEGACY_BLUETOOTH) {
                audio.isBluetoothScoOn = false
                audio.stopBluetoothSco()
            }
            @Suppress("DEPRECATION")
            audio.isSpeakerphoneOn = previousSpeaker
        }
        audio.mode = previousMode
    }

    // Routes

    private fun listRoutes(): List<AudioRoute> {
        if (Build.VERSION.SDK_INT >= 31) {
            return CallRoutes.distinct(
                audio.availableCommunicationDevices.mapNotNull { device ->
                    CallRoutes.kindOf(device.type)?.let { AudioRoute(device.id, it, device.productName?.toString()) }
                },
            )
        }
        val outputs = audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS)
        fun has(vararg types: Int) = outputs.firstOrNull { it.type in types }
        return buildList {
            val wired = has(AudioDeviceInfo.TYPE_WIRED_HEADSET, AudioDeviceInfo.TYPE_WIRED_HEADPHONES, AudioDeviceInfo.TYPE_USB_HEADSET)
            // With a wired headset plugged in, "earpiece" means the headset on old Android.
            if (wired != null) {
                add(AudioRoute(CallRoutes.LEGACY_WIRED, CallRoutes.kindOf(wired.type) ?: RouteKind.Wired, wired.productName?.toString()))
            } else if (has(AudioDeviceInfo.TYPE_BUILTIN_EARPIECE) != null) {
                add(AudioRoute(CallRoutes.LEGACY_EARPIECE, RouteKind.Earpiece))
            }
            add(AudioRoute(CallRoutes.LEGACY_SPEAKER, RouteKind.Speaker))
            has(AudioDeviceInfo.TYPE_BLUETOOTH_SCO)?.let { add(AudioRoute(CallRoutes.LEGACY_BLUETOOTH, RouteKind.Bluetooth, it.productName?.toString())) }
        }
    }

    private fun apply(target: AudioRoute) {
        if (Build.VERSION.SDK_INT >= 31) {
            val device = audio.availableCommunicationDevices.firstOrNull { it.id == target.id }
            if (device == null || !audio.setCommunicationDevice(device)) return
        } else {
            @Suppress("DEPRECATION")
            when (target.id) {
                CallRoutes.LEGACY_BLUETOOTH -> {
                    audio.isSpeakerphoneOn = false
                    audio.startBluetoothSco()
                    audio.isBluetoothScoOn = true
                }
                else -> {
                    if (legacyRoute == CallRoutes.LEGACY_BLUETOOTH) {
                        audio.isBluetoothScoOn = false
                        audio.stopBluetoothSco()
                    }
                    audio.isSpeakerphoneOn = target.id == CallRoutes.LEGACY_SPEAKER
                }
            }
            legacyRoute = target.id
        }
        route = target
        proximity()
    }

    /** The screen goes dark against the ear only when the earpiece is in use and the call screen is showing. */
    @Synchronized
    private fun proximity() {
        val lock = proximity ?: return
        val earpiece = running && onScreen && route?.kind == RouteKind.Earpiece
        if (earpiece && !lock.isHeld) {
            lock.acquire(4 * 60 * 60 * 1000L)
        } else if (!earpiece && lock.isHeld) {
            lock.release(PowerManager.RELEASE_FLAG_WAIT_FOR_NO_PROXIMITY)
        }
    }

    private fun devicesChanged() {
        if (!running) return
        val before = routes
        val after = listRoutes()
        routes = after
        val current = route
        when {
            // A headset was just connected: the call moves to it, as on a phone call.
            CallRoutes.newHeadset(before, after) != null -> switchLater(CallRoutes.newHeadset(before, after)!!)
            // The output went away (unplugged, Bluetooth off): back to the remembered default.
            current == null || after.none { it.kind == current.kind && it.productName == current.productName } ->
                CallRoutes.preferred(after, speakerByDefault)?.let(::switchLater)
            else -> after.firstOrNull { it.kind == current.kind && it.productName == current.productName }?.let { route = it }
        }
        report()
    }

    /** Device callbacks arrive on the main thread; the fade sleeps, so switch on a worker. */
    private fun switchLater(target: AudioRoute) {
        runCatching { switcher.execute { setRoute(target) } }
    }

    private fun report() = onRoutes(routes, route)

    // Phone calls, alarms and other recorders

    private fun listen() {
        if (Build.VERSION.SDK_INT >= 31) {
            val listener = AudioManager.OnCommunicationDeviceChangedListener { device ->
                if (!running) return@OnCommunicationDeviceChangedListener
                val now = device?.let { d -> CallRoutes.kindOf(d.type)?.let { AudioRoute(d.id, it, d.productName?.toString()) } }
                if (now != null && now.id != route?.id) {
                    route = routes.firstOrNull { it.kind == now.kind && it.productName == now.productName } ?: now
                    proximity()
                    report()
                }
            }
            audio.addOnCommunicationDeviceChangedListener(mainExecutor, listener)
            communicationListener = listener
            val modes = AudioManager.OnModeChangedListener { mode ->
                if (!running) return@OnModeChangedListener
                when (mode) {
                    AudioManager.MODE_RINGTONE, AudioManager.MODE_IN_CALL, AudioManager.MODE_CALL_SCREENING, AudioManager.MODE_CALL_REDIRECT ->
                        pause(PAUSE_PHONE, true)
                    else -> if (isPaused(PAUSE_PHONE)) {
                        // The phone call ended: take the audio mode and route back.
                        if (audio.mode != AudioManager.MODE_IN_COMMUNICATION) audio.mode = AudioManager.MODE_IN_COMMUNICATION
                        route?.let(::apply)
                        pause(PAUSE_PHONE, false)
                    }
                }
            }
            audio.addOnModeChangedListener(mainExecutor, modes)
            modeListener = modes
        }
        if (Build.VERSION.SDK_INT >= 29) {
            val callback = object : AudioManager.AudioRecordingCallback() {
                override fun onRecordingConfigChanged(configs: MutableList<AudioRecordingConfiguration>) {
                    val mine = configs.firstOrNull { it.clientAudioSessionId == recordSession } ?: return
                    pause(PAUSE_SILENCED, mine.isClientSilenced)
                }
            }
            audio.registerAudioRecordingCallback(callback, main)
            recordingCallback = callback
        }
    }

    private fun unlisten() {
        if (Build.VERSION.SDK_INT >= 31) {
            (communicationListener as? AudioManager.OnCommunicationDeviceChangedListener)?.let { runCatching { audio.removeOnCommunicationDeviceChangedListener(it) } }
            (modeListener as? AudioManager.OnModeChangedListener)?.let { runCatching { audio.removeOnModeChangedListener(it) } }
        }
        recordingCallback?.let { runCatching { audio.unregisterAudioRecordingCallback(it) } }
    }

    private fun isPaused(reason: String) = synchronized(pauses) { reason in pauses }

    private fun pause(reason: String, on: Boolean) {
        val (before, after) = synchronized(pauses) {
            val before = pauses.isNotEmpty()
            if (on) pauses += reason else pauses -= reason
            before to pauses.isNotEmpty()
        }
        if (after) player.clear()
        if (before != after) onPaused(after)
    }

    // Microphone

    @SuppressLint("MissingPermission") // The caller starts a call only with RECORD_AUDIO granted.
    private fun record() {
        val frameBytes = Pcm.frameBytes(CallProtocol.INPUT_RATE, CallProtocol.FRAME_MS)
        val injected = inject?.let { file -> runCatching { Wav.parse(file.readBytes()) }.getOrNull() }
        if (injected != null) return replay(Pcm.resample(injected.samples, injected.rate, CallProtocol.INPUT_RATE), frameBytes)
        val minimum = AudioRecord.getMinBufferSize(CallProtocol.INPUT_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val record = runCatching {
            AudioRecord(
                MediaRecorder.AudioSource.VOICE_COMMUNICATION,
                CallProtocol.INPUT_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                maxOf(minimum, frameBytes * 4),
            )
        }.getOrNull()
        if (record == null || record.state != AudioRecord.STATE_INITIALIZED) {
            record?.release()
            if (running) onMicFailed()
            return
        }
        recordSession = record.audioSessionId
        val echo = if (AcousticEchoCanceler.isAvailable()) runCatching { AcousticEchoCanceler.create(record.audioSessionId)?.apply { enabled = true } }.getOrNull() else null
        val noise = if (NoiseSuppressor.isAvailable()) runCatching { NoiseSuppressor.create(record.audioSessionId)?.apply { enabled = true } }.getOrNull() else null
        try {
            record.startRecording()
            val buffer = ByteArray(frameBytes)
            val framer = PcmFramer(frameBytes)
            while (running) {
                val read = record.read(buffer, 0, buffer.size)
                if (read < 0) {
                    if (running) onMicFailed()
                    return
                }
                for (frame in framer.push(buffer, read)) if (running) send(frame)
            }
        } finally {
            runCatching { record.stop() }
            record.release()
            echo?.release()
            noise?.release()
        }
    }

    /** Debug: the WAV at real-time pace, then silence, as if spoken into the microphone. */
    private fun replay(samples: ShortArray, frameBytes: Int) {
        val frameSamples = frameBytes / 2
        val started = SystemClock.elapsedRealtime()
        var index = 0L
        while (running) {
            val due = started + index * CallProtocol.FRAME_MS
            val wait = due - SystemClock.elapsedRealtime()
            if (wait > 0) try { Thread.sleep(wait) } catch (_: InterruptedException) { return }
            val from = (index * frameSamples).toInt()
            val frame = if (from < samples.size) {
                Pcm.toBytes(samples.copyOfRange(from, minOf(samples.size, from + frameSamples)).copyOf(frameSamples))
            } else {
                ByteArray(frameBytes)
            }
            send(frame)
            index++
        }
    }

    private fun send(frame: ByteArray) {
        val heard = Pcm.level(frame)
        val blocked = echoGuard.block(heard, botLevel, route?.kind == RouteKind.Speaker, player.speaking)
        if (muted || paused || blocked || SystemClock.elapsedRealtime() < quietUntil) frame.fill(0)
        micLevel = if (muted || paused) 0f else heard
        if (!player.speaking) level = micLevel
        onFrame(frame)
    }

    /** Writes the Bot's voice in 20 ms slices so a cut-in takes effect at once. */
    private inner class Player : Thread("call-player") {
        val queue = LinkedBlockingQueue<ByteArray>()
        private val lock = Any()
        @Volatile private var generation = 0
        @Volatile var speaking = false
            private set
        /** Samples still to fade in after a cut-in or a pause (so the next reply doesn't click). */
        @Volatile private var fadeIn = 0
        private var focus: AudioFocusRequest? = null
        private val attributes = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
            .build()
        private val track: AudioTrack = AudioTrack.Builder()
            .setAudioAttributes(attributes)
            .setAudioFormat(
                AudioFormat.Builder()
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(CallProtocol.OUTPUT_RATE)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build(),
            )
            .setTransferMode(AudioTrack.MODE_STREAM)
            .setBufferSizeInBytes(
                maxOf(
                    AudioTrack.getMinBufferSize(CallProtocol.OUTPUT_RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT) * 2,
                    Pcm.frameBytes(CallProtocol.OUTPUT_RATE, 100),
                ),
            )
            .build()
        @Volatile private var volume = 1f

        override fun run() {
            val slice = Pcm.frameBytes(CallProtocol.OUTPUT_RATE, 20)
            track.play()
            while (running) {
                val chunk = try {
                    queue.poll(QUIET_MS, TimeUnit.MILLISECONDS)
                } catch (_: InterruptedException) {
                    break
                }
                if (chunk == null) {
                    // Nothing for a moment: the Bot finished (what is still in the track plays out meanwhile).
                    if (speaking) {
                        speaking = false
                        botLevel = 0f
                        level = micLevel
                        releaseFocus()
                        onSpeaking(false)
                    }
                    continue
                }
                if (!speaking) {
                    speaking = true
                    requestFocus()
                    onSpeaking(true)
                }
                val mine = generation
                var offset = 0
                while (offset < chunk.size && running && mine == generation) {
                    val count = minOf(slice, chunk.size - offset)
                    val pending = fadeIn
                    if (pending > 0) {
                        val samples = minOf(count / 2, pending)
                        val done = FADE_SAMPLES - pending
                        Pcm.ramp(chunk, offset, samples * 2, done.toFloat() / FADE_SAMPLES, (done + samples).toFloat() / FADE_SAMPLES)
                        fadeIn = pending - samples
                    }
                    botLevel = Pcm.level(chunk.copyOfRange(offset, offset + count))
                    level = botLevel
                    synchronized(lock) {
                        if (mine == generation) track.write(chunk, offset, count)
                    }
                    offset += count
                }
            }
            releaseFocus()
        }

        fun clear() {
            queue.clear()
            synchronized(lock) {
                generation++
                runCatching {
                    // Silence first, then drop what is buffered: no click from cutting a waveform mid-way.
                    track.setVolume(0f)
                    track.pause()
                    track.flush()
                    track.play()
                    track.setVolume(volume)
                }
                fadeIn = FADE_SAMPLES
            }
        }

        /** Steps the track volume to [to] over [millis] (route switches). */
        fun fade(to: Float, millis: Long, delay: Long = 0) {
            if (delay > 0) SystemClock.sleep(delay)
            val from = volume
            val steps = 6
            for (step in 1..steps) {
                volume = from + (to - from) * step / steps
                runCatching { track.setVolume(volume) }
                SystemClock.sleep(millis / steps)
            }
        }

        fun release() {
            runCatching { track.stop() }
            track.release()
        }

        private fun requestFocus() {
            if (focus != null) return
            val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                .setAudioAttributes(attributes)
                .setWillPauseWhenDucked(false)
                .setOnAudioFocusChangeListener({ change ->
                    when (change) {
                        // An alarm or another app's call: pause until we get focus back.
                        AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> pause(PAUSE_FOCUS, true)
                        // Another app took the audio for good (music, video): the system never gives it
                        // back, so don't wait for it. Drop our request and ask again on the Bot's next turn.
                        AudioManager.AUDIOFOCUS_LOSS -> {
                            pause(PAUSE_FOCUS, false)
                            focus?.let { audio.abandonAudioFocusRequest(it) }
                            focus = null
                        }
                        AudioManager.AUDIOFOCUS_GAIN -> {
                            pause(PAUSE_FOCUS, false)
                            if (!speaking) releaseFocus()
                        }
                    }
                }, main)
                .build()
            audio.requestAudioFocus(request)
            focus = request
        }

        private fun releaseFocus() {
            // Paused by focus loss: keep the request so the system tells us when the interruption is over.
            if (isPaused(PAUSE_FOCUS) && running) return
            focus?.let { audio.abandonAudioFocusRequest(it) }
            focus = null
        }
    }

    private companion object {
        /** Silence this long after the last Bot sample ends its turn (and its audio focus). */
        const val QUIET_MS = 600L
        /** 15 ms at 24 kHz. */
        const val FADE_SAMPLES = 360
        const val PAUSE_FOCUS = "focus"
        const val PAUSE_PHONE = "phone"
        const val PAUSE_SILENCED = "silenced"

        /** The call audio started last; only it may restore the phone's audio mode. */
        @Volatile var latest: CallAudio? = null
    }
}
