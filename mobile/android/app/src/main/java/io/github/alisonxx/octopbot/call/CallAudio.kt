package io.github.alisonxx.octopbot.call

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.os.Build
import android.os.SystemClock
import java.io.File
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/**
 * The phone side of a call: the microphone (16 kHz, 40 ms frames, echo cancelling where available), the Bot's
 * voice (24 kHz), the communication audio mode and the speaker/earpiece route. Audio focus is held only while
 * the Bot is speaking (transient, may duck), so a game or music keeps playing.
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
) {
    private val audio = context.getSystemService(AudioManager::class.java)
    private val previousMode = audio.mode
    @Suppress("DEPRECATION")
    private val previousSpeaker = audio.isSpeakerphoneOn
    @Volatile var muted = false
    @Volatile private var running = true
    /** Loudness 0…1 of whatever is louder right now: the Bot's voice playing, or the microphone. */
    @Volatile var level = 0f
        private set
    @Volatile private var micLevel = 0f
    private val player = Player()
    private val mic = Thread(::record, "call-mic")

    fun start() {
        audio.mode = AudioManager.MODE_IN_COMMUNICATION
        player.start()
        mic.start()
    }

    /** The Bot's next 24 kHz samples, in order. */
    fun play(pcm: ByteArray) {
        if (running) player.queue.offer(pcm)
    }

    /** Drop every queued sample now (the user cut in). */
    fun clearPlayback() = player.clear()

    /** Plugged-in or Bluetooth headset: start on that instead of the speaker. */
    fun headsetConnected(): Boolean = audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS).any {
        it.type in setOf(
            AudioDeviceInfo.TYPE_WIRED_HEADSET,
            AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
            AudioDeviceInfo.TYPE_USB_HEADSET,
            AudioDeviceInfo.TYPE_BLUETOOTH_SCO,
            AudioDeviceInfo.TYPE_BLE_HEADSET,
        )
    }

    /** Speaker on, or back to the default route (earpiece, or the headset when one is connected). */
    fun setSpeaker(on: Boolean) {
        if (Build.VERSION.SDK_INT >= 31) {
            val speaker = audio.availableCommunicationDevices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
            if (on && speaker != null) audio.setCommunicationDevice(speaker) else audio.clearCommunicationDevice()
        } else {
            @Suppress("DEPRECATION")
            audio.isSpeakerphoneOn = on
        }
    }

    /** Stop everything and give the phone its audio mode back. */
    fun stop() {
        running = false
        player.queue.clear()
        player.interrupt()
        mic.interrupt()
        runCatching { player.join(500) }
        runCatching { mic.join(500) }
        player.release()
        if (Build.VERSION.SDK_INT >= 31) {
            audio.clearCommunicationDevice()
        } else {
            @Suppress("DEPRECATION")
            audio.isSpeakerphoneOn = previousSpeaker
        }
        audio.mode = previousMode
    }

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
        if (muted) frame.fill(0)
        micLevel = Pcm.level(frame)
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
                        level = micLevel
                        releaseFocus()
                    }
                    continue
                }
                if (!speaking) {
                    speaking = true
                    requestFocus()
                }
                val mine = generation
                var offset = 0
                while (offset < chunk.size && running && mine == generation) {
                    val count = minOf(slice, chunk.size - offset)
                    level = Pcm.level(chunk.copyOfRange(offset, offset + count))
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
                    track.pause()
                    track.flush()
                    track.play()
                }
            }
        }

        fun release() {
            runCatching { track.stop() }
            track.release()
        }

        private fun requestFocus() {
            val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                .setAudioAttributes(attributes)
                .setWillPauseWhenDucked(false)
                .setOnAudioFocusChangeListener { }
                .build()
            audio.requestAudioFocus(request)
            focus = request
        }

        private fun releaseFocus() {
            focus?.let { audio.abandonAudioFocusRequest(it) }
            focus = null
        }
    }

    private companion object {
        /** Silence this long after the last Bot sample ends its turn (and its audio focus). */
        const val QUIET_MS = 600L
    }
}
