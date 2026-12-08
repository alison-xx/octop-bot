package io.github.alisonxx.octopbot.call

import android.app.NotificationManager
import android.media.AudioDeviceInfo
import android.media.AudioManager
import io.github.alisonxx.octopbot.model.MessageRole
import io.github.alisonxx.octopbot.model.VoiceCallRecord
import io.github.alisonxx.octopbot.net.Http
import io.github.alisonxx.octopbot.net.ServerProtocol
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CallPolishTest {
    // Protocol fields

    @Test
    fun settingsCarryModeCreditsAndGreeting() {
        val settings = CallProtocol.settings(
            Http.parse("""{"voice":"a","voice_is_default":false,"available":true,"credits_per_minute":10,"mode":"lynxce","credits_left":4.5,"greeting":false}"""),
        )!!
        assertEquals(CallProtocol.MODE_LYNXCE, settings.mode)
        assertEquals(4.5, settings.creditsLeft!!, 0.0)
        assertFalse(settings.greeting)
        // Older servers: greeting on, credits unknown.
        val old = CallProtocol.settings(Http.parse("""{"voice":"a","available":true}"""))!!
        assertTrue(old.greeting)
        assertNull(old.creditsLeft)
        assertNull(old.mode)
    }

    @Test
    fun voicesKeepTheirAvatarPath() {
        val voices = CallProtocol.voices(
            Http.parse("""{"default":"a","voices":[{"id":"a","name":"安倩","gender":"female","avatar":"/api/voice-call/avatars/a.webp?v=3f9a1c02de"},{"id":"b","name":"B","avatar":"javascript:x"}]}"""),
        )!!
        // Taken exactly as given: the ?v= content version is the cache key for a replaced image.
        assertEquals("/api/voice-call/avatars/a.webp?v=3f9a1c02de", voices.voices[0].avatar)
        assertNull(voices.voices[1].avatar)
    }

    @Test
    fun preferencesAndOwnKey() {
        val prefs = CallProtocol.preferences(
            Http.parse(
                """{"voice":"a","greeting":true,"mode":"own_key","own_key":{"allowed":true,"configured":true,"key_hint":"sk-…a1b2"},
                   "key_help_url":"https://bailian.console.aliyun.com/"}""",
            ),
        )!!
        assertEquals(CallProtocol.OwnKey(allowed = true, configured = true, keyHint = "sk-…a1b2"), prefs.ownKey)
        assertEquals("own_key", prefs.mode)
        assertEquals("https://bailian.console.aliyun.com/", prefs.keyHelpUrl)
        // Cloud: no own key; a non-web help link is dropped.
        val cloud = CallProtocol.preferences(Http.parse("""{"greeting":false,"mode":"lynxce","own_key":{"allowed":false,"configured":false},"key_help_url":"file:///x"}"""))!!
        assertFalse(cloud.ownKey.allowed)
        assertFalse(cloud.greeting)
        assertNull(cloud.keyHelpUrl)
    }

    @Test
    fun keyBodiesAndTests() {
        assertEquals("""{"api_key":"sk-good"}""", CallProtocol.ownKeyBody("  sk-good \n").toString())
        assertEquals("""{}""", CallProtocol.keyTestBody(null).toString())
        assertEquals("""{"api_key":"sk-x"}""", CallProtocol.keyTestBody("sk-x").toString())
        assertEquals("""{"greeting":false}""", CallProtocol.greetingBody(false).toString())
        assertEquals(
            CallProtocol.KeyTest(false, "VOICE_CALL_KEY_NO_BALANCE", "欠费"),
            CallProtocol.keyTest(Http.parse("""{"ok":false,"code":"VOICE_CALL_KEY_NO_BALANCE","message":"欠费"}""")),
        )
        assertTrue(CallProtocol.isKeyError("VOICE_CALL_KEY_INVALID"))
        assertFalse(CallProtocol.isKeyError("INSUFFICIENT_CREDITS"))
    }

    // Before dialing

    private fun settings(available: Boolean = true, code: String? = null, rate: Double? = 10.0, left: Double? = 100.0, mode: String? = "lynxce") =
        CallProtocol.Settings("a", true, available, code, rate, mode, left)

    @Test
    fun dialCheckTopsUpBelowOneMinute() {
        assertEquals(CallProtocol.DialCheck.Dial, CallProtocol.dialCheck(settings()))
        assertEquals(CallProtocol.DialCheck.TopUp(10.0, 9.5), CallProtocol.dialCheck(settings(left = 9.5)))
        // Unknown balance: dial anyway.
        assertEquals(CallProtocol.DialCheck.Dial, CallProtocol.dialCheck(settings(left = null)))
        // Own key: Lynxce credits don't matter.
        assertEquals(CallProtocol.DialCheck.Dial, CallProtocol.dialCheck(settings(left = 0.0, mode = "own_key")))
    }

    @Test
    fun dialCheckKeyRequiredAndUnavailable() {
        assertEquals(CallProtocol.DialCheck.KeyRequired, CallProtocol.dialCheck(settings(available = false, code = "VOICE_CALL_KEY_REQUIRED", mode = "none")))
        assertEquals(CallProtocol.DialCheck.Unavailable("AGENT_NOT_RUNNING"), CallProtocol.dialCheck(settings(available = false, code = "AGENT_NOT_RUNNING")))
    }

    // Network

    @Test
    fun networkQualityFromRtt() {
        assertEquals(CallProtocol.Network.Good, CallProtocol.network(null, false))
        assertEquals(CallProtocol.Network.Good, CallProtocol.network(120, false))
        assertEquals(CallProtocol.Network.Fair, CallProtocol.network(500, false))
        assertEquals(CallProtocol.Network.Poor, CallProtocol.network(900, false))
        assertEquals(CallProtocol.Network.Poor, CallProtocol.network(80, pongOverdue = true))
    }

    // Call card in chat

    private val history = """[
        {"id":"m1","role":"assistant","content":[{"type":"text","text":"之前的回复"}]},
        {"id":"call:c1:0","role":"assistant","content":[{"type":"text","text":"📞 语音通话 · 3:12"}],
         "octop_voice_call":{"call_id":"c1","seconds":192,"credits":32,"mode":"lynxce","voice":"a",
           "lines":[{"role":"bot","text":"你好呀"},{"role":"user","text":"李白出什么装？"},{"role":"bot","text":""}]}},
        {"id":"call:c1:1","role":"assistant","content":[{"type":"text","text":"你好呀"}],"octop_voice_call_turn":"c1"},
        {"id":"call:c1:2","role":"user","content":[{"type":"text","text":"李白出什么装？"}],"octop_voice_call_turn":"c1"},
        {"id":"call:c1:3","role":"assistant","content":[{"type":"text","text":"先出暗影战斧"}]},
        {"id":"m2","role":"user","content":[{"type":"text","text":"谢谢"}]}
    ]"""

    @Test
    fun historyDrawsOneCardAndHidesItsTurns() {
        val messages = ServerProtocol.history(Http.parse(history) as JsonArray)
        assertEquals(listOf("m1", "call:c1:0", "m2"), messages.map { it.id })
        val card = messages[1]
        assertEquals(MessageRole.Assistant, card.role)
        assertEquals(
            VoiceCallRecord("c1", 192, "lynxce", "a", listOf(VoiceCallRecord.Line(false, "你好呀"), VoiceCallRecord.Line(true, "李白出什么装？"))),
            card.call,
        )
        // The reply before the call is not merged into the card.
        assertEquals("之前的回复", messages[0].text)
    }

    @Test
    fun cardReadsDurationAndIgnoresCredits() {
        val record = CallProtocol.record(
            Http.parse("""{"octop_voice_call":{"call_id":"c2","seconds":65.4,"credits":null,"mode":"own_key","voice":"b","lines":[]}}""") as JsonObject,
        )!!
        // Credits are never on the card (they are in 用量 under source voice_call).
        assertEquals(VoiceCallRecord("c2", 65, "own_key", "b", emptyList()), record)
        // The same object under additional_kwargs is read too.
        val raw = CallProtocol.record(Http.parse("""{"additional_kwargs":{"octop_voice_call":{"call_id":"c3","seconds":5}}}""") as JsonObject)!!
        assertEquals("c3", raw.callId)
        assertNull(CallProtocol.record(Http.parse("""{"octop_voice_call":{"seconds":5}}""") as JsonObject))
    }

    @Test
    fun turnsOfUndrawnCallsStay() {
        val rows = Http.parse("""[{"id":"call:zz:1","role":"assistant","content":"hi","octop_voice_call_turn":"zz"}]""") as JsonArray
        assertEquals(listOf("hi"), ServerProtocol.history(rows).map { it.text })
    }

    // Cues

    @Test
    fun cuesObeyRingerDndAndTheBot() {
        val normal = AudioManager.RINGER_MODE_NORMAL
        val all = NotificationManager.INTERRUPTION_FILTER_ALL
        assertEquals(CueOutput(sound = true, vibrate = true), CuePolicy.decide(Cue.Connected, normal, all, botSpeaking = false, haptics = true))
        // Silent: nothing at all.
        assertEquals(CueOutput(false, false), CuePolicy.decide(Cue.Warning, AudioManager.RINGER_MODE_SILENT, all, false, true))
        // Vibrate mode or Do Not Disturb: haptic only.
        assertEquals(CueOutput(false, true), CuePolicy.decide(Cue.MuteOn, AudioManager.RINGER_MODE_VIBRATE, all, false, true))
        assertEquals(CueOutput(false, true), CuePolicy.decide(Cue.MuteOn, normal, NotificationManager.INTERRUPTION_FILTER_PRIORITY, false, true))
        assertEquals(CueOutput(false, true), CuePolicy.decide(Cue.MuteOn, normal, NotificationManager.INTERRUPTION_FILTER_NONE, false, true))
        // Never over the Bot's voice.
        assertEquals(CueOutput(false, true), CuePolicy.decide(Cue.Warning, normal, all, botSpeaking = true, haptics = true))
        // Haptics off in Settings; the interrupt tick never sounds.
        assertEquals(CueOutput(true, false), CuePolicy.decide(Cue.Ended, normal, all, false, haptics = false))
        assertEquals(CueOutput(false, true), CuePolicy.decide(Cue.Interrupt, normal, all, false, true))
        assertTrue(CuePolicy.waitsForSilence(Cue.Warning))
        assertFalse(CuePolicy.waitsForSilence(Cue.MuteOn))
    }

    // Audio routes

    @Test
    fun routeKindsAndNames() {
        assertEquals(RouteKind.Bluetooth, CallRoutes.kindOf(AudioDeviceInfo.TYPE_BLE_HEADSET))
        assertEquals(RouteKind.Wired, CallRoutes.kindOf(AudioDeviceInfo.TYPE_WIRED_HEADPHONES))
        assertEquals(RouteKind.Earpiece, CallRoutes.kindOf(AudioDeviceInfo.TYPE_BUILTIN_EARPIECE))
        assertNull(CallRoutes.kindOf(AudioDeviceInfo.TYPE_TELEPHONY))
        // Built-ins and wired by kind; Bluetooth by its own name, unless that is just the phone's model.
        assertNull(CallRoutes.productLabel(AudioRoute(1, RouteKind.Speaker, "Pixel 8"), "Pixel 8"))
        assertNull(CallRoutes.productLabel(AudioRoute(2, RouteKind.Wired, "Pixel 8"), "Pixel 8"))
        assertEquals("AirPods Pro", CallRoutes.productLabel(AudioRoute(3, RouteKind.Bluetooth, " AirPods Pro "), "Pixel 8"))
        assertNull(CallRoutes.productLabel(AudioRoute(4, RouteKind.Usb, "pixel 8"), "Pixel 8"))
        assertNull(CallRoutes.productLabel(AudioRoute(5, RouteKind.Bluetooth, ""), "Pixel 8"))
    }

    private val earpiece = AudioRoute(1, RouteKind.Earpiece)
    private val speaker = AudioRoute(2, RouteKind.Speaker)
    private val wired = AudioRoute(3, RouteKind.Wired, "Headset")
    private val buds = AudioRoute(4, RouteKind.Bluetooth, "Buds")

    @Test
    fun headsetsWinThenTheRememberedDefault() {
        assertEquals(speaker, CallRoutes.preferred(listOf(earpiece, speaker), speakerByDefault = true))
        assertEquals(earpiece, CallRoutes.preferred(listOf(earpiece, speaker), speakerByDefault = false))
        assertEquals(buds, CallRoutes.preferred(listOf(earpiece, speaker, wired, buds), speakerByDefault = true))
        assertEquals(wired, CallRoutes.preferred(listOf(earpiece, speaker, wired), speakerByDefault = false))
        // A tablet without an earpiece.
        assertEquals(speaker, CallRoutes.preferred(listOf(speaker), speakerByDefault = false))
        assertNull(CallRoutes.preferred(emptyList(), true))
    }

    @Test
    fun newHeadsetAndDuplicates() {
        assertEquals(buds, CallRoutes.newHeadset(listOf(earpiece, speaker), listOf(earpiece, speaker, buds)))
        assertNull(CallRoutes.newHeadset(listOf(earpiece, speaker, buds), listOf(earpiece, speaker, buds)))
        assertNull(CallRoutes.newHeadset(listOf(earpiece, speaker, buds), listOf(earpiece, speaker)))
        val twice = listOf(buds, speaker, AudioRoute(9, RouteKind.Bluetooth, "Buds"), earpiece)
        assertEquals(listOf(earpiece, speaker, buds), CallRoutes.distinct(twice))
    }

    // Microphone permission

    @Test
    fun micPermissionSteps() {
        assertEquals(MicStep.Explain, MicPermission.step(refusals = 0, rationale = false))
        // One refusal (or a tap outside the dialog): the system can still ask.
        assertEquals(MicStep.Explain, MicPermission.step(refusals = 1, rationale = false))
        assertEquals(MicStep.Explain, MicPermission.step(refusals = 3, rationale = true))
        assertEquals(MicStep.OpenSettings, MicPermission.step(refusals = 2, rationale = false))
    }

    // Audio helpers

    @Test
    fun rampFadesInPlace() {
        val samples = shortArrayOf(1000, 1000, 1000, 1000, 1000)
        val bytes = Pcm.toBytes(samples)
        Pcm.ramp(bytes, 0, bytes.size, 0f, 1f)
        assertArrayEquals(shortArrayOf(0, 250, 500, 750, 1000), Pcm.toShorts(bytes))
        val loud = Pcm.toBytes(shortArrayOf(Short.MAX_VALUE, Short.MIN_VALUE))
        Pcm.ramp(loud, 0, loud.size, 2f, 2f)
        assertArrayEquals(shortArrayOf(Short.MAX_VALUE, Short.MIN_VALUE), Pcm.toShorts(loud))
    }

    @Test
    fun echoGuardOnlyOnTheSpeakerWhileTheBotTalks() {
        val guard = EchoGuard()
        assertFalse(guard.block(0.01f, 0.8f, speakerRoute = false, botSpeaking = true))
        assertFalse(guard.block(0.01f, 0.8f, speakerRoute = true, botSpeaking = false))
        // Quiet frames while the Bot talks out loud: its own echo.
        assertTrue(guard.block(0.05f, 0.8f, speakerRoute = true, botSpeaking = true))
        // The user speaking up passes, and keeps passing a moment after.
        assertFalse(guard.block(0.5f, 0.8f, speakerRoute = true, botSpeaking = true))
        repeat(EchoGuard.HOLD_FRAMES) { assertFalse(guard.block(0.01f, 0.8f, speakerRoute = true, botSpeaking = true)) }
        assertTrue(guard.block(0.01f, 0.8f, speakerRoute = true, botSpeaking = true))
    }
}
