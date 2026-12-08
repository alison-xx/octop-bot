package io.github.alisonxx.octopbot.call

import kotlin.math.max

/** When the floating call window shows, where it rests, and when to explain it; no Android types, so it is unit-tested. */
object CallOverlayRules {
    /**
     * Shown only for a connected call (reconnecting is the same call) while the app is out of sight,
     * the user has it on, and the system lets the app draw over others.
     */
    fun visible(phase: CallPhase, appForeground: Boolean, enabled: Boolean, permitted: Boolean): Boolean =
        enabled && permitted && !appForeground && (phase == CallPhase.Live || phase == CallPhase.Reconnecting)

    /** Picture-in-picture only when the floating window cannot take over (turned off, or not permitted). */
    fun pictureInPicture(enabled: Boolean, permitted: Boolean): Boolean = !(enabled && permitted)

    /** Explain the window once, the first time a call connects with it on and no permission yet. */
    fun explain(enabled: Boolean, permitted: Boolean, asked: Boolean): Boolean = enabled && !permitted && !asked

    data class Spot(val x: Int, val y: Int)

    /**
     * Where a released window settles: the nearer side edge (by its centre), [margin] in from it, and
     * vertically inside the screen less the [top] and [bottom] system bars.
     */
    fun snap(x: Int, y: Int, width: Int, height: Int, screenWidth: Int, screenHeight: Int, margin: Int, top: Int, bottom: Int): Spot {
        val left = x + width / 2 < screenWidth / 2
        val sx = if (left) margin else max(margin, screenWidth - width - margin)
        val minY = top + margin
        val maxY = max(minY, screenHeight - bottom - height - margin)
        return Spot(sx, y.coerceIn(minY, maxY))
    }
}
