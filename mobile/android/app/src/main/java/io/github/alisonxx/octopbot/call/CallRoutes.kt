package io.github.alisonxx.octopbot.call

import android.media.AudioDeviceInfo

/** Where the Bot's voice comes out. */
enum class RouteKind { Earpiece, Speaker, Wired, Bluetooth, Usb, HearingAid, Other }

/** One output the user can pick; [id] is the [AudioDeviceInfo] id (negative for the pre-Android 12 fallbacks). */
data class AudioRoute(val id: Int, val kind: RouteKind, val productName: String? = null)

object CallRoutes {
    /** Fallback ids before Android 12, where outputs are chosen with the speakerphone switch and Bluetooth SCO. */
    const val LEGACY_EARPIECE = -1
    const val LEGACY_SPEAKER = -2
    const val LEGACY_WIRED = -3
    const val LEGACY_BLUETOOTH = -4

    fun kindOf(type: Int): RouteKind? = when (type) {
        AudioDeviceInfo.TYPE_BUILTIN_EARPIECE -> RouteKind.Earpiece
        AudioDeviceInfo.TYPE_BUILTIN_SPEAKER, AudioDeviceInfo.TYPE_BUILTIN_SPEAKER_SAFE -> RouteKind.Speaker
        AudioDeviceInfo.TYPE_WIRED_HEADSET, AudioDeviceInfo.TYPE_WIRED_HEADPHONES, AudioDeviceInfo.TYPE_LINE_ANALOG -> RouteKind.Wired
        AudioDeviceInfo.TYPE_BLUETOOTH_SCO, AudioDeviceInfo.TYPE_BLUETOOTH_A2DP, AudioDeviceInfo.TYPE_BLE_HEADSET,
        AudioDeviceInfo.TYPE_BLE_SPEAKER, AudioDeviceInfo.TYPE_BLE_BROADCAST -> RouteKind.Bluetooth
        AudioDeviceInfo.TYPE_USB_HEADSET, AudioDeviceInfo.TYPE_USB_DEVICE, AudioDeviceInfo.TYPE_USB_ACCESSORY -> RouteKind.Usb
        AudioDeviceInfo.TYPE_HEARING_AID -> RouteKind.HearingAid
        // Telephony, bus, HDMI…: not for a call on the phone.
        else -> null
    }

    /** A headset of any kind: the call moves to it when it connects. */
    fun isHeadset(kind: RouteKind): Boolean = kind == RouteKind.Wired || kind == RouteKind.Bluetooth || kind == RouteKind.Usb || kind == RouteKind.HearingAid

    /**
     * The name to show: built-in outputs and wired headsets by kind ("扬声器", "听筒", "有线耳机"); Bluetooth and
     * USB headsets by their product name, unless that is only the phone's own model name.
     */
    fun productLabel(route: AudioRoute, phoneModel: String?): String? {
        if (route.kind == RouteKind.Earpiece || route.kind == RouteKind.Speaker || route.kind == RouteKind.Wired) return null
        val name = route.productName?.trim()?.takeIf { it.isNotEmpty() } ?: return null
        if (phoneModel != null && name.equals(phoneModel.trim(), ignoreCase = true)) return null
        return name
    }

    /**
     * Where a call starts, or falls back to when the current output goes away: a headset first (Bluetooth, then
     * wired, then USB), else the remembered default (speaker or earpiece).
     */
    fun preferred(routes: List<AudioRoute>, speakerByDefault: Boolean): AudioRoute? {
        val order = listOf(RouteKind.Bluetooth, RouteKind.HearingAid, RouteKind.Wired, RouteKind.Usb)
        for (kind in order) routes.firstOrNull { it.kind == kind }?.let { return it }
        val builtin = if (speakerByDefault) RouteKind.Speaker else RouteKind.Earpiece
        return routes.firstOrNull { it.kind == builtin } ?: routes.firstOrNull { it.kind == RouteKind.Speaker } ?: routes.firstOrNull()
    }

    /** One row per kind and name (Android lists a Bluetooth headset once for SCO and once for BLE, say). */
    fun distinct(routes: List<AudioRoute>): List<AudioRoute> = routes
        .distinctBy { it.kind to (if (it.kind == RouteKind.Earpiece || it.kind == RouteKind.Speaker) "" else it.productName.orEmpty()) }
        .sortedBy { it.kind.ordinal }

    /** A headset that just appeared and was not there before: switch to it. */
    fun newHeadset(before: List<AudioRoute>, after: List<AudioRoute>): AudioRoute? {
        val known = before.map { it.kind to it.productName }.toSet()
        return after.firstOrNull { isHeadset(it.kind) && (it.kind to it.productName) !in known }
    }
}
