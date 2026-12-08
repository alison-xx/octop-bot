package io.github.alisonxx.octopbot.call

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** Phone-side call choices (the server keeps voice and greeting). */
object CallPrefs {
    private fun prefs(context: Context): SharedPreferences = context.getSharedPreferences("octop_ui", Context.MODE_PRIVATE)

    /** Start calls on the speaker (true, the default) or the earpiece; headsets always win. */
    fun speakerByDefault(context: Context): Boolean = prefs(context).getBoolean(SPEAKER, true)

    fun setSpeakerByDefault(context: Context, speaker: Boolean) = prefs(context).edit().putBoolean(SPEAKER, speaker).apply()

    /** The microphone explainer was shown and the system dialog asked at least once. */
    /** How often the system microphone dialog was refused (a tap outside it counts, so one isn't final). */
    fun micRefusals(context: Context): Int = prefs(context).getInt(MIC_REFUSALS, 0)

    fun addMicRefusal(context: Context) = prefs(context).edit().putInt(MIC_REFUSALS, micRefusals(context) + 1).apply()

    private val floating = MutableStateFlow<Boolean?>(null)

    /** The floating call window while the app is in the background (on by default); the service follows changes. */
    fun floatingWindow(context: Context): StateFlow<Boolean?> {
        if (floating.value == null) floating.value = prefs(context).getBoolean(FLOATING, true)
        return floating
    }

    fun setFloatingWindow(context: Context, on: Boolean) {
        prefs(context).edit().putBoolean(FLOATING, on).apply()
        floating.value = on
    }

    /** The floating-window explainer was shown once (agreed or not). */
    fun overlayAsked(context: Context): Boolean = prefs(context).getBoolean(OVERLAY_ASKED, false)

    fun setOverlayAsked(context: Context) = prefs(context).edit().putBoolean(OVERLAY_ASKED, true).apply()

    private const val SPEAKER = "call.default_speaker"
    private const val MIC_REFUSALS = "call.mic_refusals"
    private const val FLOATING = "call.floating_window"
    private const val OVERLAY_ASKED = "call.overlay_asked"
}

/** What to show when the call button is tapped without microphone access. */
enum class MicStep { Explain, OpenSettings }

object MicPermission {
    /**
     * Explain first, then the system dialog. Only after two refusals with the system no longer offering
     * to ask ([rationale] false, "don't ask again") do we send the user to the app settings: a dialog closed
     * by tapping outside also reads as rationale false, and must not lock the user out of the system prompt.
     */
    fun step(refusals: Int, rationale: Boolean): MicStep =
        if (refusals >= 2 && !rationale) MicStep.OpenSettings else MicStep.Explain
}
