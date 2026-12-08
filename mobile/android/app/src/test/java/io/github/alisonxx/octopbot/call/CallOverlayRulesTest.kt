package io.github.alisonxx.octopbot.call

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CallOverlayRulesTest {
    private fun spot(x: Int, y: Int, width: Int = 200, height: Int = 260) =
        CallOverlayRules.snap(x, y, width, height, screenWidth = 1080, screenHeight = 2400, margin = 20, top = 100, bottom = 60)

    @Test
    fun snapsToTheNearerSideEdge() {
        assertEquals(20, spot(x = 100, y = 800).x)
        assertEquals(1080 - 200 - 20, spot(x = 700, y = 800).x)
        // The centre decides: x 439 + 100 = 539 < 540 stays left, 441 goes right.
        assertEquals(20, spot(x = 439, y = 800).x)
        assertEquals(860, spot(x = 441, y = 800).x)
        // Dragged past the edge: back inside.
        assertEquals(20, spot(x = -150, y = 800).x)
        assertEquals(860, spot(x = 1000, y = 800).x)
    }

    @Test
    fun keepsTheWindowBetweenTheSystemBars() {
        assertEquals(800, spot(x = 0, y = 800).y)
        assertEquals(120, spot(x = 0, y = -40).y)
        assertEquals(2400 - 60 - 260 - 20, spot(x = 0, y = 2390).y)
        // Taller than the room left (expanded in landscape): pinned under the top bar, never above it.
        val tall = CallOverlayRules.snap(0, 500, 200, 3000, 1080, 2400, 20, 100, 60)
        assertEquals(120, tall.y)
    }

    @Test
    fun showsOnlyForAConnectedCallOutsideTheApp() {
        assertTrue(CallOverlayRules.visible(CallPhase.Live, appForeground = false, enabled = true, permitted = true))
        assertTrue(CallOverlayRules.visible(CallPhase.Reconnecting, appForeground = false, enabled = true, permitted = true))
        // Back in the app (call screen or chat): hidden.
        assertFalse(CallOverlayRules.visible(CallPhase.Live, appForeground = true, enabled = true, permitted = true))
        // Not connected yet, or over.
        assertFalse(CallOverlayRules.visible(CallPhase.Connecting, appForeground = false, enabled = true, permitted = true))
        assertFalse(CallOverlayRules.visible(CallPhase.Ending, appForeground = false, enabled = true, permitted = true))
        assertFalse(CallOverlayRules.visible(CallPhase.Ended, appForeground = false, enabled = true, permitted = true))
        // Turned off, or no "Display over other apps": the notification carries the call.
        assertFalse(CallOverlayRules.visible(CallPhase.Live, appForeground = false, enabled = false, permitted = true))
        assertFalse(CallOverlayRules.visible(CallPhase.Live, appForeground = false, enabled = true, permitted = false))
    }

    @Test
    fun pictureInPictureOnlyWhenTheWindowCannotShow() {
        assertFalse(CallOverlayRules.pictureInPicture(enabled = true, permitted = true))
        assertTrue(CallOverlayRules.pictureInPicture(enabled = true, permitted = false))
        assertTrue(CallOverlayRules.pictureInPicture(enabled = false, permitted = true))
    }

    @Test
    fun explainsOnceWhenOnWithoutPermission() {
        assertTrue(CallOverlayRules.explain(enabled = true, permitted = false, asked = false))
        assertFalse(CallOverlayRules.explain(enabled = true, permitted = false, asked = true))
        assertFalse(CallOverlayRules.explain(enabled = true, permitted = true, asked = false))
        assertFalse(CallOverlayRules.explain(enabled = false, permitted = false, asked = false))
    }
}
