package io.github.alisonxx.octopbot.call

import android.app.NotificationManager
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.SoundPool
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import io.github.alisonxx.octopbot.R

/** The shared call cues (mobile/shared/voice-call-tones, mobile/PROTOCOL.md §V "Client cues"). */
enum class Cue(val sound: Boolean = true, val millis: Long = 0) {
    Dialing(millis = 3_000),
    Connected(millis = 500),
    Ended(millis = 550),
    MuteOn(millis = 140),
    MuteOff(millis = 140),
    Reconnecting(millis = 500),
    Reconnected(millis = 350),
    /** Low balance, or the call is about to reach its time limit. */
    Warning(millis = 700),
    Failed(millis = 600),
    /** The user cut the Bot off: a tick, no sound. */
    Interrupt(sound = false),
}

/** What one cue does right now. */
data class CueOutput(val sound: Boolean, val vibrate: Boolean)

/**
 * When a cue may sound or buzz: the ringer switch and Do Not Disturb win (vibrate only, or nothing in silent
 * mode), and nothing sounds over the Bot's voice.
 */
object CuePolicy {
    fun decide(cue: Cue, ringerMode: Int, interruptionFilter: Int, botSpeaking: Boolean, haptics: Boolean): CueOutput {
        if (ringerMode == AudioManager.RINGER_MODE_SILENT) return CueOutput(sound = false, vibrate = false)
        val soundAllowed = ringerMode == AudioManager.RINGER_MODE_NORMAL &&
            (interruptionFilter == NotificationManager.INTERRUPTION_FILTER_ALL || interruptionFilter == NotificationManager.INTERRUPTION_FILTER_UNKNOWN)
        return CueOutput(sound = cue.sound && soundAllowed && !botSpeaking, vibrate = haptics)
    }

    /** Cues worth hearing late: held while the Bot speaks, played when it stops. */
    fun waitsForSilence(cue: Cue): Boolean = cue == Cue.Warning || cue == Cue.Reconnected
}

/**
 * Plays the cues quietly on the call's own (communication) stream through a [SoundPool], so echo cancellation
 * hears them and they follow the speaker/earpiece route, and buzzes the matching haptic.
 * [onSound] reports how long a cue will sound, so the microphone can ignore it.
 */
internal class CallCues(context: Context, private val haptics: Boolean, private val onSound: (Long) -> Unit = {}) {
    private val audio = context.getSystemService(AudioManager::class.java)
    private val notifications = context.getSystemService(NotificationManager::class.java)
    private val vibrator: Vibrator? = if (Build.VERSION.SDK_INT >= 31) {
        context.getSystemService(VibratorManager::class.java)?.defaultVibrator
    } else {
        @Suppress("DEPRECATION")
        context.getSystemService(Vibrator::class.java)
    }
    private val pool = SoundPool.Builder()
        .setMaxStreams(2)
        .setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build(),
        )
        .build()
    private val sounds = HashMap<Cue, Int>()
    private val loaded = HashSet<Int>()
    private val main = Handler(Looper.getMainLooper())
    @Volatile private var dialing = false
    private var dialingStream = 0
    private val dialLock = Any()
    private var pending: Cue? = null
    @Volatile private var released = false

    init {
        pool.setOnLoadCompleteListener { _, id, status ->
            if (status != 0) return@setOnLoadCompleteListener
            synchronized(loaded) { loaded += id }
            // Dialing was asked for before its sound was ready.
            if (id == sounds[Cue.Dialing] && dialing) main.post { synchronized(dialLock) { if (dialing) loopDialing() } }
        }
        for (cue in Cue.entries) {
            val res = raw(cue) ?: continue
            sounds[cue] = pool.load(context, res, 1)
        }
    }

    /** One cue; [botSpeaking] holds back sound (and keeps [CuePolicy.waitsForSilence] cues for later). */
    fun play(cue: Cue, botSpeaking: Boolean) {
        if (released) return
        val output = decide(cue, botSpeaking)
        if (output.vibrate) vibrate(cue)
        if (output.sound) {
            sound(cue)
        } else if (botSpeaking && cue.sound && CuePolicy.waitsForSilence(cue) && decide(cue, false).sound) {
            pending = cue
        }
    }

    /** The Bot stopped talking: a held cue sounds now (no second buzz). */
    fun botQuiet() {
        val cue = pending ?: return
        pending = null
        if (decide(cue, false).sound) sound(cue)
    }

    /** The ringback loop while connecting (sound only). */
    fun startDialing() {
        synchronized(dialLock) {
            if (released || dialing) return
            dialing = true
            loopDialing()
        }
    }

    // Start and stop come from different threads (sound loading on main, call events elsewhere).
    fun stopDialing() {
        synchronized(dialLock) {
            dialing = false
            if (dialingStream != 0) pool.stop(dialingStream)
            dialingStream = 0
        }
    }

    /** Lets the last cue ring out, then frees the pool. */
    fun release(afterMs: Long = 0) {
        stopDialing()
        pending = null
        released = true
        main.postDelayed({ pool.release() }, afterMs)
    }

    private fun loopDialing() {
        if (!decide(Cue.Dialing, false).sound) return
        val id = sounds[Cue.Dialing]?.takeIf { synchronized(loaded) { it in loaded } } ?: return
        if (dialingStream != 0) return
        dialingStream = pool.play(id, VOLUME, VOLUME, 1, -1, 1f)
    }

    private fun sound(cue: Cue) {
        val id = sounds[cue]?.takeIf { synchronized(loaded) { it in loaded } } ?: return
        if (pool.play(id, VOLUME, VOLUME, 2, 0, 1f) != 0) onSound(cue.millis)
    }

    private fun decide(cue: Cue, botSpeaking: Boolean): CueOutput =
        CuePolicy.decide(cue, audio.ringerMode, notifications.currentInterruptionFilter, botSpeaking, haptics)

    private fun vibrate(cue: Cue) {
        val vibrator = vibrator?.takeIf { it.hasVibrator() } ?: return
        val effect = effect(vibrator, cue) ?: return
        runCatching { vibrator.vibrate(effect) }
    }

    private fun effect(vibrator: Vibrator, cue: Cue): VibrationEffect? {
        if (Build.VERSION.SDK_INT >= 30) composition(vibrator, cue)?.let { return it }
        if (Build.VERSION.SDK_INT >= 29) {
            val predefined = when (cue) {
                Cue.Connected -> VibrationEffect.EFFECT_DOUBLE_CLICK
                Cue.Ended, Cue.Failed -> VibrationEffect.EFFECT_HEAVY_CLICK
                Cue.MuteOn, Cue.Reconnected -> VibrationEffect.EFFECT_CLICK
                Cue.MuteOff, Cue.Interrupt, Cue.Reconnecting -> VibrationEffect.EFFECT_TICK
                Cue.Warning -> null
                Cue.Dialing -> return null
            }
            if (predefined != null) return VibrationEffect.createPredefined(predefined)
        }
        return when (cue) {
            Cue.Dialing -> null
            Cue.Connected -> VibrationEffect.createWaveform(longArrayOf(0, 30, 70, 30), -1)
            Cue.Warning -> VibrationEffect.createWaveform(longArrayOf(0, 60, 90, 60, 90, 60), -1)
            Cue.Failed -> VibrationEffect.createWaveform(longArrayOf(0, 180, 90, 180), -1)
            Cue.Ended -> VibrationEffect.createOneShot(60, VibrationEffect.DEFAULT_AMPLITUDE)
            Cue.MuteOn, Cue.MuteOff, Cue.Interrupt, Cue.Reconnecting, Cue.Reconnected ->
                VibrationEffect.createOneShot(20, VibrationEffect.DEFAULT_AMPLITUDE)
        }
    }

    private fun composition(vibrator: Vibrator, cue: Cue): VibrationEffect? {
        if (Build.VERSION.SDK_INT < 30) return null
        val parts: List<Pair<Int, Int>> = when (cue) {
            // (primitive, delay before it in ms)
            Cue.Connected -> listOf(VibrationEffect.Composition.PRIMITIVE_CLICK to 0, VibrationEffect.Composition.PRIMITIVE_CLICK to 90)
            Cue.Warning -> listOf(
                VibrationEffect.Composition.PRIMITIVE_QUICK_RISE to 0,
                VibrationEffect.Composition.PRIMITIVE_CLICK to 120,
                VibrationEffect.Composition.PRIMITIVE_CLICK to 120,
            )
            Cue.Failed -> listOf(VibrationEffect.Composition.PRIMITIVE_THUD to 0, VibrationEffect.Composition.PRIMITIVE_THUD to 140)
            Cue.Ended -> listOf(VibrationEffect.Composition.PRIMITIVE_QUICK_FALL to 0)
            Cue.Reconnecting -> listOf(VibrationEffect.Composition.PRIMITIVE_SLOW_RISE to 0)
            Cue.Reconnected -> listOf(VibrationEffect.Composition.PRIMITIVE_CLICK to 0)
            Cue.MuteOn -> listOf(VibrationEffect.Composition.PRIMITIVE_CLICK to 0)
            Cue.MuteOff, Cue.Interrupt -> listOf(VibrationEffect.Composition.PRIMITIVE_TICK to 0)
            Cue.Dialing -> return null
        }
        val primitives = parts.map { it.first }.distinct().toIntArray()
        if (!vibrator.areAllPrimitivesSupported(*primitives)) return null
        return VibrationEffect.startComposition().apply { parts.forEach { (primitive, delay) -> addPrimitive(primitive, 1f, delay) } }.compose()
    }

    private fun raw(cue: Cue): Int? = when (cue) {
        Cue.Dialing -> R.raw.call_tone_dialing
        Cue.Connected -> R.raw.call_tone_connected
        Cue.Ended -> R.raw.call_tone_ended
        Cue.MuteOn -> R.raw.call_tone_mute_on
        Cue.MuteOff -> R.raw.call_tone_mute_off
        Cue.Reconnecting -> R.raw.call_tone_reconnecting
        Cue.Reconnected -> R.raw.call_tone_reconnected
        Cue.Warning -> R.raw.call_tone_warning
        Cue.Failed -> R.raw.call_tone_failed
        Cue.Interrupt -> null
    }

    private companion object {
        /** Quiet: a cue is a hint, not a ring. */
        const val VOLUME = 0.35f
    }
}
