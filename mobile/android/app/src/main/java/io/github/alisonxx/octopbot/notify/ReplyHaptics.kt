package io.github.alisonxx.octopbot.notify

import android.content.Context
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager

/** Short vibrations for a Bot's reply, felt even when no view has focus (Settings → Haptics decides). */
class ReplyHaptics(context: Context) {
    private val vibrator: Vibrator? = if (Build.VERSION.SDK_INT >= 31) {
        context.getSystemService(VibratorManager::class.java)?.defaultVibrator
    } else {
        @Suppress("DEPRECATION")
        context.getSystemService(Vibrator::class.java)
    }

    /** The Bot's first words arrived on the open chat. */
    fun started() = play(predefined(VibrationEffect.EFFECT_TICK) ?: VibrationEffect.createOneShot(12, 90))

    /** The reply landed; a double click when the Bot now waits for an answer. */
    fun arrived(needsAnswer: Boolean = false) = play(
        predefined(if (needsAnswer) VibrationEffect.EFFECT_DOUBLE_CLICK else VibrationEffect.EFFECT_CLICK)
            ?: VibrationEffect.createOneShot(if (needsAnswer) 60 else 30, VibrationEffect.DEFAULT_AMPLITUDE),
    )

    private fun predefined(effect: Int): VibrationEffect? =
        if (Build.VERSION.SDK_INT >= 29) VibrationEffect.createPredefined(effect) else null

    private fun play(effect: VibrationEffect) {
        val vibrator = vibrator?.takeIf { it.hasVibrator() } ?: return
        vibrator.vibrate(effect)
    }
}
