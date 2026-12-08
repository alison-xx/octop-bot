package io.github.alisonxx.octopbot.call

import io.github.alisonxx.octopbot.model.BotMotion
import io.github.alisonxx.octopbot.net.Http
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CallProtocolTest {
    @Test
    fun readyFrameKeepsResumeAndTimer() {
        val frame = CallProtocol.parse(
            """{"type":"ready","call_id":"c1","resume":"r1","voice":"longanqian_v3.1","input_rate":16000,"output_rate":24000,
               "thread_id":"t1","resumed":true,"elapsed":72,"max_seconds":3600}""",
        )
        assertEquals(CallFrame.Ready("c1", "r1", "longanqian_v3.1", 16000, 24000, "t1", resumed = true, elapsed = 72, maxSeconds = 3600), frame)
    }

    @Test
    fun readyWithoutResumeTokenIsIgnored() {
        assertNull(CallProtocol.parse("""{"type":"ready","call_id":"c1"}"""))
    }

    @Test
    fun stateFramesDriveTheCharacter() {
        val states = listOf("listening", "user_speaking", "thinking", "bot_speaking").map {
            (CallProtocol.parse("""{"type":"state","state":"$it"}""") as CallFrame.State).state
        }
        assertEquals(listOf(CallState.Listening, CallState.UserSpeaking, CallState.Thinking, CallState.BotSpeaking), states)
        assertEquals(
            listOf(BotMotion.Searching, BotMotion.Searching, BotMotion.Thinking, BotMotion.Working),
            states.map(CallProtocol::motion),
        )
        assertNull(CallProtocol.parse("""{"type":"state","state":"dancing"}"""))
    }

    @Test
    fun transcriptsReplaceTheirLine() {
        val user = CallProtocol.parse("""{"type":"user.transcript","id":"u1","text":"这把李白","final":false}""") as CallFrame.Transcript
        assertTrue(user.fromUser)
        var lines = CallProtocol.caption(emptyList(), user)
        lines = CallProtocol.caption(lines, CallProtocol.parse("""{"type":"bot.transcript","id":"u1","text":"先出","final":false}""") as CallFrame.Transcript)
        lines = CallProtocol.caption(lines, CallProtocol.parse("""{"type":"user.transcript","id":"u1","text":"这把李白出什么装？","final":true}""") as CallFrame.Transcript)
        // Same id from the Bot is a different line; the user's line was replaced in place.
        assertEquals(
            listOf(CaptionLine("u1", true, "这把李白出什么装？", true), CaptionLine("u1", false, "先出", false)),
            lines,
        )
    }

    @Test
    fun captionsKeepTheNewest() {
        var lines = emptyList<CaptionLine>()
        repeat(5) { lines = CallProtocol.caption(lines, CallFrame.Transcript(false, "b$it", "$it", true), keep = 3) }
        assertEquals(listOf("b2", "b3", "b4"), lines.map { it.id })
    }

    @Test
    fun noticesErrorsAndEnd() {
        assertEquals(CallFrame.Notice("low_balance", minutesLeft = 2), CallProtocol.parse("""{"type":"notice","code":"low_balance","minutes_left":2}"""))
        assertEquals(CallFrame.Notice("time_limit", secondsLeft = 300), CallProtocol.parse("""{"type":"notice","code":"time_limit","seconds_left":300}"""))
        assertEquals(
            CallFrame.Error("INSUFFICIENT_CREDITS", "积分不足"),
            CallProtocol.parse("""{"type":"error","code":"INSUFFICIENT_CREDITS","message":"积分不足"}"""),
        )
        assertEquals(CallFrame.Error("VOICE_CALL_BUSY", null), CallProtocol.parse("""{"type":"error","code":"VOICE_CALL_BUSY","message":""}"""))
        assertEquals(
            CallFrame.Ended("balance", 192, "t9"),
            CallProtocol.parse("""{"type":"ended","reason":"balance","seconds":192.4,"thread_id":"t9"}"""),
        )
        assertEquals(CallFrame.Interrupted, CallProtocol.parse("""{"type":"interrupted"}"""))
        assertEquals(CallFrame.Pong(1234), CallProtocol.parse("""{"type":"pong","t":1234}"""))
        assertNull(CallProtocol.parse("""{"type":"something_new"}"""))
        assertNull(CallProtocol.parse("not json"))
    }

    @Test
    fun taskFramesCarryTheWholeState() {
        assertEquals(
            CallFrame.Task(CallTask("k1", CallTaskStatus.Running, "订明早的会议室", "日历", "")),
            CallProtocol.parse("""{"type":"task","task_id":"k1","status":"running","title":"订明早的会议室","step":"日历","summary":""}"""),
        )
        val statuses = listOf("running", "confirm", "done", "failed", "cancelled").map {
            (CallProtocol.parse("""{"type":"task","task_id":"k1","status":"$it"}""") as CallFrame.Task).task.status
        }
        assertEquals(CallTaskStatus.entries.toList(), statuses)
        assertEquals(listOf(false, false, true, true, true), statuses.map { it.finished })
        // Missing fields read as empty; an unknown status or no id drops the frame.
        assertEquals(CallTask("k2", CallTaskStatus.Confirm, "", "", "发送邮件"), (CallProtocol.parse("""{"type":"task","task_id":"k2","status":"confirm","step":null,"summary":"发送邮件"}""") as CallFrame.Task).task)
        assertNull(CallProtocol.parse("""{"type":"task","task_id":"k1","status":"paused"}"""))
        assertNull(CallProtocol.parse("""{"type":"task","status":"running"}"""))
    }

    @Test
    fun outgoingFrames() {
        assertEquals("""{"type":"ping","t":42}""", CallProtocol.ping(42))
        assertEquals("""{"type":"interrupt"}""", CallProtocol.interrupt)
        assertEquals("""{"type":"hangup"}""", CallProtocol.hangup)
        assertEquals("""{"type":"voice","voice":"Emily_v3.1"}""", CallProtocol.voice("Emily_v3.1"))
        assertEquals("""{"type":"task.cancel"}""", CallProtocol.taskCancel)
        assertEquals("""{"type":"task.confirm","approve":true}""", CallProtocol.taskConfirm(true))
        assertEquals("""{"type":"task.confirm","approve":false}""", CallProtocol.taskConfirm(false))
        assertEquals("""{"voice":null}""", CallProtocol.voiceBody(null).toString())
    }

    @Test
    fun socketQueryResumesOnlyWithBothIds() {
        assertEquals(mapOf("token" to "j", "thread_id" to "t"), CallProtocol.socketQuery("j", "t", null, null, null))
        assertEquals(
            mapOf("token" to "j", "voice" to "v", "call_id" to "c", "resume" to "r"),
            CallProtocol.socketQuery("j", "", "v", "c", "r"),
        )
        assertEquals(mapOf("token" to "j"), CallProtocol.socketQuery("j", null, null, "c", null))
    }

    @Test
    fun settingsAndVoices() {
        val settings = CallProtocol.settings(Http.parse("""{"voice":"a","voice_is_default":true,"available":false,"unavailable_code":"AGENT_NOT_RUNNING","credits_per_minute":10}"""))!!
        assertEquals(CallProtocol.Settings("a", true, false, "AGENT_NOT_RUNNING", 10.0), settings)
        assertNull(CallProtocol.settings(Http.parse("""{"voice":"a","available":true}"""))!!.creditsPerMinute)
        val voices = CallProtocol.voices(
            Http.parse("""{"default":"a","voices":[{"id":"a","name":"安倩","style":"亲切自然","gender":"female","language":"zh"},{"id":"b","name":"南川","gender":"male"},{"name":"no id"}]}"""),
        )!!
        assertEquals("a", voices.default)
        assertEquals(listOf("a", "b"), voices.voices.map { it.id })
        assertTrue(voices.voices[0].female)
        assertFalse(voices.voices[1].female)
    }

    @Test
    fun clock() {
        assertEquals("00:00", CallProtocol.clock(0))
        assertEquals("03:12", CallProtocol.clock(192))
        assertEquals("1:00:05", CallProtocol.clock(3605))
    }
}
