import AVFoundation
import XCTest
@testable import OctopBot

/// Voice calls: PCM framing and resampling, and the §V wire frames.
final class CallPCMTests: XCTestCase {
    func testFramerEmitsWhole40msFramesAndKeepsTheRest() {
        var framer = PCMFramer()
        XCTAssertEqual(framer.frameSamples, 640)
        let first = framer.push((0..<1000).map { Int16($0) })
        XCTAssertEqual(first.count, 1)
        XCTAssertEqual(first[0].count, 640)
        XCTAssertEqual(first[0].first, 0)
        XCTAssertEqual(first[0].last, 639)
        let second = framer.push((1000..<1300).map { Int16($0) })
        XCTAssertEqual(second.count, 1)
        // The 360 samples left over come first, in order.
        XCTAssertEqual(second[0].first, 640)
        XCTAssertEqual(second[0][359], 999)
        XCTAssertEqual(second[0][360], 1000)
        XCTAssertTrue(framer.push([1, 2, 3]).isEmpty)
        framer.reset()
        XCTAssertTrue(framer.push(Array(repeating: 0, count: 639)).isEmpty)
        XCTAssertEqual(framer.push([0]).count, 1)
    }

    func testSamplesAreLittleEndian() {
        let data = CallPCM.data([1, -2, 0x1234, .min][...])
        XCTAssertEqual([UInt8](data), [0x01, 0x00, 0xFE, 0xFF, 0x34, 0x12, 0x00, 0x80])
        XCTAssertEqual(CallPCM.samples(data), [1, -2, 0x1234, .min])
        // A stray odd byte is ignored.
        XCTAssertEqual(CallPCM.samples(data + Data([7])), [1, -2, 0x1234, .min])
    }

    func testResamples48kFloatTo16kPCM16() throws {
        let format = try XCTUnwrap(AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 1))
        let frames = 24_000
        let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames)))
        buffer.frameLength = AVAudioFrameCount(frames)
        let channel = try XCTUnwrap(buffer.floatChannelData?[0])
        for index in 0..<frames { channel[index] = 0.5 * sin(2 * .pi * 440 * Float(index) / 48_000) }
        let resampler = try XCTUnwrap(PCMResampler(from: format))
        var out = resampler.convert(buffer)
        // Streaming: a second chunk continues the first.
        out += resampler.convert(buffer)
        XCTAssertEqual(Double(out.count), 16_000, accuracy: 200)
        let steady = out[1_000..<15_000]
        let peak = steady.map { abs(Int($0)) }.max() ?? 0
        XCTAssertEqual(Double(peak), 0.5 * 32_767, accuracy: 1_200)
        // 440 Hz survives: about 880 zero crossings a second.
        let crossings = zip(steady.dropFirst(), steady).filter { ($0 >= 0) != ($1 >= 0) }.count
        let seconds = Double(steady.count) / 16_000
        XCTAssertEqual(Double(crossings) / seconds, 880, accuracy: 30)
    }

    func testResamplesStereo44kToMono() throws {
        let format = try XCTUnwrap(AVAudioFormat(standardFormatWithSampleRate: 44_100, channels: 2))
        let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 4_410))
        buffer.frameLength = 4_410
        for channel in 0..<2 {
            let data = try XCTUnwrap(buffer.floatChannelData?[channel])
            for index in 0..<4_410 { data[index] = 0.25 }
        }
        let resampler = try XCTUnwrap(PCMResampler(from: format))
        // The converter's filter holds back a few milliseconds until the next chunk arrives.
        let first = resampler.convert(buffer)
        XCTAssertEqual(Double(first.count), 1_600, accuracy: 160)
        let out = first + resampler.convert(buffer)
        XCTAssertEqual(Double(out.count), 3_200, accuracy: 160)
        XCTAssertEqual(Double(out[800]), 0.25 * 32_767, accuracy: 400)
    }

    func testPlaybackBufferIs24kFloat() throws {
        let data = CallPCM.data(Array(repeating: Int16(16_384), count: 960)[...])
        let buffer = try XCTUnwrap(CallPCM.playbackBuffer(data))
        XCTAssertEqual(buffer.format.sampleRate, 24_000)
        XCTAssertEqual(buffer.format.channelCount, 1)
        XCTAssertEqual(buffer.frameLength, 960)
        XCTAssertEqual(try XCTUnwrap(buffer.floatChannelData?[0])[10], 0.5, accuracy: 0.0001)
        XCTAssertNil(CallPCM.playbackBuffer(Data()))
    }

    func testLevel() {
        XCTAssertEqual(CallPCM.level([Int16](repeating: 0, count: 640)), 0)
        XCTAssertEqual(CallPCM.level([Int16](repeating: .max, count: 640)), 1, accuracy: 0.01)
        let quiet = CallPCM.level([Int16](repeating: 300, count: 640))
        let loud = CallPCM.level([Int16](repeating: 8_000, count: 640))
        XCTAssertGreaterThan(loud, quiet)
        XCTAssertGreaterThan(quiet, 0)
    }
}

final class CallProtocolTests: XCTestCase {
    func testReady() {
        let frame = CallFrame.parse(#"{"type":"ready","call_id":"c1","resume":"r1","voice":"longanqian_v3.1","input_rate":16000,"output_rate":24000,"thread_id":"t1","resumed":true,"elapsed":12,"max_seconds":3600}"#)
        XCTAssertEqual(frame, .ready(.init(
            callId: "c1", resume: "r1", voice: "longanqian_v3.1", inputRate: 16_000, outputRate: 24_000,
            threadId: "t1", resumed: true, elapsed: 12, maxSeconds: 3_600
        )))
        // A ready without a call id is not usable.
        XCTAssertEqual(CallFrame.parse(#"{"type":"ready"}"#), .unknown)
    }

    func testStateAndInterrupt() {
        XCTAssertEqual(CallFrame.parse(#"{"type":"state","state":"listening"}"#), .state(.listening))
        XCTAssertEqual(CallFrame.parse(#"{"type":"state","state":"user_speaking"}"#), .state(.userSpeaking))
        XCTAssertEqual(CallFrame.parse(#"{"type":"state","state":"thinking"}"#), .state(.thinking))
        XCTAssertEqual(CallFrame.parse(#"{"type":"state","state":"bot_speaking"}"#), .state(.botSpeaking))
        XCTAssertEqual(CallFrame.parse(#"{"type":"state","state":"dancing"}"#), .unknown)
        XCTAssertEqual(CallFrame.parse(#"{"type":"interrupted"}"#), .interrupted)
    }

    func testTranscripts() {
        XCTAssertEqual(CallFrame.parse(#"{"type":"user.transcript","id":"u1","text":"李白出什么装","final":false}"#),
                       .transcript(.user, id: "u1", text: "李白出什么装", final: false))
        XCTAssertEqual(CallFrame.parse(#"{"type":"bot.transcript","id":"b1","text":"先出暗影战斧","final":true}"#),
                       .transcript(.bot, id: "b1", text: "先出暗影战斧", final: true))
        XCTAssertEqual(CallFrame.parse(#"{"type":"bot.transcript","text":"x"}"#), .unknown)
    }

    func testNoticeErrorEndedPong() {
        XCTAssertEqual(CallFrame.parse(#"{"type":"notice","code":"low_balance","minutes_left":2}"#), .notice(code: "low_balance", value: 2))
        XCTAssertEqual(CallFrame.parse(#"{"type":"notice","code":"time_limit","seconds_left":300}"#), .notice(code: "time_limit", value: 300))
        XCTAssertEqual(CallFrame.parse(#"{"type":"notice","code":"reconnecting"}"#), .notice(code: "reconnecting", value: nil))
        XCTAssertEqual(CallFrame.parse(#"{"type":"error","code":"INSUFFICIENT_CREDITS","message":"积分不足"}"#),
                       .error(code: "INSUFFICIENT_CREDITS", message: "积分不足"))
        XCTAssertEqual(CallFrame.parse(#"{"type":"ended","reason":"hangup","seconds":75,"thread_id":"t9"}"#),
                       .ended(reason: "hangup", seconds: 75, threadId: "t9"))
        XCTAssertEqual(CallFrame.parse(#"{"type":"pong","t":1234.5}"#), .pong(sent: 1_234.5))
        XCTAssertEqual(CallFrame.parse(#"{"type":"something_new"}"#), .unknown)
        XCTAssertNil(CallFrame.parse("not json"))
    }

    func testSettingsAndVoices() {
        let settings = CallSettings(["voice": "Emily_v3.1", "voice_is_default": false, "available": false,
                                     "unavailable_code": "AGENT_NOT_RUNNING", "credits_per_minute": 10])
        XCTAssertEqual(settings.voice, "Emily_v3.1")
        XCTAssertFalse(settings.voiceIsDefault)
        XCTAssertFalse(settings.available)
        XCTAssertEqual(settings.unavailableCode, "AGENT_NOT_RUNNING")
        XCTAssertEqual(settings.creditsPerMinute, 10)
        let list = CallVoiceList(["default": "longanqian_v3.1", "voices": [
            ["id": "longanqian_v3.1", "name": "安倩", "style": "亲切自然", "gender": "female", "language": "zh"],
            ["name": "no id"],
        ]])
        XCTAssertEqual(list.defaultVoice, "longanqian_v3.1")
        XCTAssertEqual(list.voices.map(\.id), ["longanqian_v3.1"])
        XCTAssertEqual(list.voices.first?.name, "安倩")
    }

    func testSocketURL() throws {
        let url = CallURL.socket(base: URL(string: "https://bot.lynxce.cn")!, agent: "a1", token: "jwt", thread: "t1", voice: "v1", resume: nil)
        let components = try XCTUnwrap(URLComponents(url: url, resolvingAgainstBaseURL: false))
        XCTAssertEqual(components.scheme, "wss")
        XCTAssertEqual(components.path, "/api/agents/a1/voice-call/ws")
        XCTAssertEqual(Dictionary(uniqueKeysWithValues: components.queryItems!.map { ($0.name, $0.value) }),
                       ["token": "jwt", "thread_id": "t1", "voice": "v1"])
        let resumed = CallURL.socket(base: URL(string: "http://127.0.0.1:18795")!, agent: "a1", token: "jwt", thread: nil, voice: nil,
                                     resume: (call: "c1", token: "r1"))
        XCTAssertEqual(resumed.absoluteString, "ws://127.0.0.1:18795/api/agents/a1/voice-call/ws?token=jwt&call_id=c1&resume=r1")
        XCTAssertEqual((0..<6).map(CallURL.backoff), [0.5, 1, 2, 4, 4, 4])
    }

    @MainActor
    func testCaptionsReplaceById() {
        let server = ServerBackend(session: .init(baseURL: URL(string: "https://example.invalid")!, token: "t", displayName: "A"))
        let bot = BotProfile(id: "b", name: "B", look: Look(shape: "gumdrop", color: "blue"), isChief: false)
        let call = CallSession(bot: bot, server: server, thread: nil, settings: nil)
        call.upsertCaption(.init(id: "u1", speaker: .user, text: "你好", final: false))
        call.upsertCaption(.init(id: "u1", speaker: .user, text: "你好呀", final: true))
        call.upsertCaption(.init(id: "b1", speaker: .bot, text: "嗨", final: false))
        call.upsertCaption(.init(id: "b2", speaker: .bot, text: "", final: false))
        XCTAssertEqual(call.captions.map(\.text), ["你好呀", "嗨"])
        for index in 0..<(CallSession.captionLimit + 4) { call.upsertCaption(.init(id: "x\(index)", speaker: .bot, text: "\(index)", final: true)) }
        XCTAssertEqual(call.captions.count, CallSession.captionLimit)
        XCTAssertEqual(call.captions.last?.text, "\(CallSession.captionLimit + 3)")
        XCTAssertEqual(CallView.clock(75), "01:15")
        XCTAssertEqual(call.motion, .waiting)
    }
    func testTaskFrames() {
        XCTAssertEqual(
            CallFrame.parse(#"{"type":"task","task_id":"t1","status":"running","title":"查天气","step":"网页搜索","summary":""}"#),
            .task(CallTask(id: "t1", status: .running, title: "查天气", step: "网页搜索", summary: ""))
        )
        XCTAssertEqual(
            CallFrame.parse(#"{"type":"task","task_id":"t1","status":"confirm","title":"发邮件","summary":"给张三发邮件"}"#),
            .task(CallTask(id: "t1", status: .confirm, title: "发邮件", step: "", summary: "给张三发邮件"))
        )
        XCTAssertEqual(CallFrame.parse(#"{"type":"task","task_id":"t1","status":"paused"}"#), .unknown)
        XCTAssertEqual(CallFrame.parse(#"{"type":"task","status":"done"}"#), .unknown)
    }

    @MainActor
    func testTaskChipFollowsTheTask() {
        let server = ServerBackend(session: .init(baseURL: URL(string: "https://example.invalid")!, token: "t", displayName: "A"))
        let bot = BotProfile(id: "b", name: "B", look: Look(shape: "gumdrop", color: "blue"), isChief: false)
        let call = CallSession(bot: bot, server: server, thread: nil, settings: nil)
        XCTAssertFalse(call.working)
        call.apply(.task(CallTask(id: "t1", status: .running, title: "查天气", step: "", summary: "")))
        XCTAssertTrue(call.working)
        call.apply(.task(CallTask(id: "t1", status: .confirm, title: "查天气", step: "", summary: "发邮件")))
        XCTAssertTrue(call.working)
        call.apply(.task(CallTask(id: "t1", status: .done, title: "查天气", step: "", summary: "多云")))
        XCTAssertFalse(call.working)
        XCTAssertEqual(call.task?.summary, "多云")
    }
}
