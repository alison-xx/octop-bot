import AVFoundation
import XCTest
import UIKit
@testable import OctopBot

/// Voice calls, polish round: call cards, cost, routes, cues, preferences and the pre-dial checks.
final class CallPolishTests: XCTestCase {
    // MARK: Call card

    private func historyRows() -> [[String: Any]] {
        [
            ["id": "m1", "role": "assistant", "content": [["type": "text", "text": "早上好"]]],
            ["id": "call:c1:0", "role": "assistant", "content": [["type": "text", "text": "📞 语音通话 · 1:05"]],
             "octop_voice_call": ["call_id": "c1", "seconds": 65, "credits": 10.8, "mode": "lynxce", "voice": "longanqian_v3.1",
                                  "lines": [["role": "bot", "text": "你好呀"], ["role": "user", "text": "李白出什么装"], ["role": "bot", "text": ""]]]],
            ["id": "call:c1:1", "role": "assistant", "content": [["type": "text", "text": "你好呀"]], "octop_voice_call_turn": "c1"],
            ["id": "call:c1:2", "role": "user", "content": "李白出什么装", "octop_voice_call_turn": "c1"],
            ["id": "call:c1:3", "role": "assistant", "content": [["type": "text", "text": "先出暗影战斧"]], "octop_voice_call_turn": "c1"],
            ["id": "m2", "role": "assistant", "content": [["type": "text", "text": "还有别的吗"]]],
        ]
    }

    func testCallRecordParsesTheMarker() throws {
        let record = try XCTUnwrap(VoiceCallRecord(historyRows()[1]["octop_voice_call"]))
        XCTAssertEqual(record.callId, "c1")
        XCTAssertEqual(record.seconds, 65)
        XCTAssertEqual(record.voice, "longanqian_v3.1")
        // Empty lines are dropped.
        XCTAssertEqual(record.lines, [.init(fromUser: false, text: "你好呀"), .init(fromUser: true, text: "李白出什么装")])
        XCTAssertEqual(record.mode, "lynxce")
        XCTAssertNil(VoiceCallRecord(["seconds": 5]))
        XCTAssertNil(VoiceCallRecord("nope"))
    }

    func testCallMetadataTopLevelOrAdditionalKwargs() {
        let top = VoiceCallRecord.metadata(["octop_voice_call_turn": "c9"])
        XCTAssertNil(top.card)
        XCTAssertEqual(top.turn, "c9")
        let stored = VoiceCallRecord.metadata(["additional_kwargs": ["octop_voice_call": ["call_id": "c3", "seconds": 1]]])
        XCTAssertEqual(stored.card?.callId, "c3")
        XCTAssertNil(VoiceCallRecord.metadata(["octop_voice_call_turn": ""]).turn)
    }

    @MainActor
    func testHistoryKeepsCallRowsApartAndHidesTurnsUnderTheCard() {
        let messages = ServerBackend.history(historyRows())
        // The marker and its lines are not merged into the assistant messages around them.
        XCTAssertEqual(messages.map(\.id), ["m1", "call:c1:0", "call:c1:1", "call:c1:2", "call:c1:3", "m2"])
        XCTAssertEqual(messages[1].voiceCall?.callId, "c1")
        XCTAssertEqual(messages[3].voiceCallTurn, "c1")
        XCTAssertEqual(messages[5].text, "还有别的吗")
        let shown = ConversationView.shown(messages)
        XCTAssertEqual(shown.map(\.id), ["m1", "call:c1:0", "m2"])
        // A page without the card (it is in an older page) keeps the plain lines.
        let later = ConversationView.shown(Array(messages[2...]))
        XCTAssertEqual(later.map(\.id), ["call:c1:1", "call:c1:2", "call:c1:3", "m2"])
    }

    // MARK: Credits

    /// What a call costs is under 用量 now: no credit strings anywhere in the call.
    func testCallShowsNoCredits() {
        for key in ["call.cost %@", "call.rate %@"] {
            XCTAssertEqual(L(key), key, "\(key) should be gone from the catalog")
        }
    }

    // MARK: Network

    func testNetworkQuality() {
        XCTAssertEqual(CallNetwork.quality(rtt: nil, sincePong: 0.5), .good)
        XCTAssertEqual(CallNetwork.quality(rtt: 0.12, sincePong: 1), .good)
        XCTAssertEqual(CallNetwork.quality(rtt: 0.45, sincePong: 1), .fair)
        XCTAssertEqual(CallNetwork.quality(rtt: 0.9, sincePong: 1), .poor)
        XCTAssertEqual(CallNetwork.quality(rtt: 0.05, sincePong: 3.5), .poor)
        XCTAssertEqual(CallNetwork.poor.bars, 1)
    }

    // MARK: Routes

    func testRouteNames() {
        let speaker = CallRoute.describe(portType: .builtInSpeaker, portName: "Speaker")
        XCTAssertEqual(speaker.kind, .speaker)
        XCTAssertEqual(speaker.title, L("call.speaker"))
        XCTAssertFalse(speaker.isExternal)
        let receiver = CallRoute.describe(portType: .builtInReceiver, portName: "Receiver")
        XCTAssertEqual(receiver.kind, .receiver)
        XCTAssertEqual(receiver.title, L("call.earpiece"))
        XCTAssertEqual(receiver.symbol, "iphone")
        // Bluetooth shows the device's own name.
        let pods = CallRoute.describe(portType: .bluetoothHFP, portName: "Alex 的 AirPods Pro")
        XCTAssertEqual(pods.kind, .bluetooth)
        XCTAssertEqual(pods.title, "Alex 的 AirPods Pro")
        XCTAssertEqual(pods.symbol, "airpods")
        XCTAssertTrue(pods.isExternal)
        XCTAssertEqual(CallRoute.describe(portType: .bluetoothA2DP, portName: " ").title, L("call.route.bluetooth"))
        XCTAssertEqual(CallRoute.describe(portType: .headphones, portName: "Headphones").kind, .headphones)
        XCTAssertEqual(CallRoute.describe(portType: .carAudio, portName: "CarPlay").title, "CarPlay")
    }

    func testOutputDefaultIsRemembered() {
        let saved = UserDefaults.standard.object(forKey: CallOutputDefault.key)
        defer { UserDefaults.standard.set(saved, forKey: CallOutputDefault.key) }
        UserDefaults.standard.removeObject(forKey: CallOutputDefault.key)
        XCTAssertTrue(CallOutputDefault.speaker)
        CallOutputDefault.speaker = false
        XCTAssertFalse(CallOutputDefault.speaker)
    }

    // MARK: Cues

    func testCuePolicy() {
        XCTAssertEqual(CuePolicy.decide(.connected, botSpeaking: false, hapticsOn: true), .init(sound: true, haptic: .success))
        // Never over the Bot's voice: haptic only.
        XCTAssertEqual(CuePolicy.decide(.muteOn, botSpeaking: true, hapticsOn: true), .init(sound: false, haptic: .light))
        XCTAssertEqual(CuePolicy.decide(.warning, botSpeaking: false, hapticsOn: false), .init(sound: true, haptic: nil))
        XCTAssertEqual(CuePolicy.haptic(.failed), .error)
        XCTAssertEqual(CuePolicy.haptic(.warning), .warning)
    }

    func testEveryCueIsBundled() {
        for cue in CallCue.allCases {
            XCTAssertNotNil(Bundle.main.url(forResource: cue.fileName, withExtension: "wav"), cue.rawValue)
        }
        XCTAssertEqual(CallCue.muteOn.fileName, "call-tone-mute_on")
    }

    // MARK: Settings and preferences

    func testSettingsModeCreditsGreeting() {
        let settings = CallSettings(["voice": "v", "available": true, "credits_per_minute": 10, "mode": "lynxce",
                                     "credits_left": 8.5, "greeting": false])
        XCTAssertEqual(settings.mode, "lynxce")
        XCTAssertEqual(settings.creditsLeft, 8.5)
        XCTAssertFalse(settings.greeting)
        XCTAssertTrue(CallSettings([:]).greeting)
        let ready = CallFrame.parse(#"{"type":"ready","call_id":"c1","credits_per_minute":10,"mode":"lynxce"}"#)
        guard case .ready(let frame)? = ready else { return XCTFail("ready") }
        XCTAssertEqual(frame.creditsPerMinute, 10)
        XCTAssertEqual(frame.mode, "lynxce")
    }

    func testPreferencesDecoding() {
        let prefs = CallPreferences(["voice": "Emily_v3.1", "greeting": true, "mode": "own_key",
                                     "own_key": ["allowed": true, "configured": true, "key_hint": "sk-…a1b2"],
                                     "key_help_url": "https://bailian.console.aliyun.com/?apiKey=1"])
        XCTAssertEqual(prefs.voice, "Emily_v3.1")
        XCTAssertTrue(prefs.greeting)
        XCTAssertEqual(prefs.mode, "own_key")
        XCTAssertEqual(prefs.ownKey, .init(allowed: true, configured: true, keyHint: "sk-…a1b2"))
        XCTAssertEqual(prefs.keyHelpURL?.host(), "bailian.console.aliyun.com")
        let cloud = CallPreferences(["mode": "lynxce", "own_key": ["allowed": false, "configured": false], "key_help_url": "javascript:alert(1)"])
        XCTAssertFalse(cloud.ownKey.allowed)
        XCTAssertNil(cloud.ownKey.keyHint)
        // Only https links open.
        XCTAssertNil(cloud.keyHelpURL)
        XCTAssertEqual(CallPreferences([:]).mode, "none")
        let test = CallKeyTest(["ok": false, "code": "VOICE_CALL_KEY_INVALID", "message": "Key 无效"])
        XCTAssertFalse(test.ok)
        XCTAssertEqual(test.code, CallKeyCode.invalid)
        XCTAssertEqual(test.message, "Key 无效")
        XCTAssertTrue(CallKeyTest(["ok": true]).ok)
        XCTAssertTrue(CallKeyCode.isKeyProblem("VOICE_CALL_KEY_NO_BALANCE"))
        XCTAssertFalse(CallKeyCode.isKeyProblem("NETWORK_ERROR"))
    }

    func testVoiceAvatarURLUsesTheField() throws {
        let voice = try XCTUnwrap(CallVoice(["id": "longanqian_v3.1", "name": "安倩", "avatar": "/api/voice-call/avatars/longanqian_v3.1.webp"]))
        XCTAssertEqual(voice.avatarURL(base: URL(string: "http://127.0.0.1:18802")!)?.absoluteString,
                       "http://127.0.0.1:18802/api/voice-call/avatars/longanqian_v3.1.webp")
        XCTAssertEqual(voice.avatarURL(base: URL(string: "https://nas.example/octop/")!)?.absoluteString,
                       "https://nas.example/octop/api/voice-call/avatars/longanqian_v3.1.webp")
        let absolute = try XCTUnwrap(CallVoice(["id": "x", "avatar": "https://cdn.example/x.webp"]))
        XCTAssertEqual(absolute.avatarURL(base: URL(string: "http://127.0.0.1:1")!)?.absoluteString, "https://cdn.example/x.webp")
        XCTAssertNil(try XCTUnwrap(CallVoice(["id": "old"])).avatarURL(base: URL(string: "http://h")!))
    }

    // MARK: Before dialing

    func testPreflight() {
        let ready = CallSettings(["available": true, "mode": "lynxce", "credits_per_minute": 10, "credits_left": 500])
        XCTAssertEqual(CallPreflight.decide(settings: ready, microphone: .granted, injectedMicrophone: false), .dial)
        XCTAssertEqual(CallPreflight.decide(settings: ready, microphone: .undetermined, injectedMicrophone: false), .explainMicrophone)
        XCTAssertEqual(CallPreflight.decide(settings: ready, microphone: .denied, injectedMicrophone: false), .microphoneDenied)
        // The DEBUG injected microphone needs no permission.
        XCTAssertEqual(CallPreflight.decide(settings: ready, microphone: .denied, injectedMicrophone: true), .dial)

        let poor = CallSettings(["available": true, "mode": "lynxce", "credits_per_minute": 10, "credits_left": 9])
        XCTAssertEqual(CallPreflight.decide(settings: poor, microphone: .granted, injectedMicrophone: false), .topUp(needed: 10))
        // Unknown balance: dial anyway.
        let unknown = CallSettings(["available": true, "mode": "lynxce", "credits_per_minute": 10])
        XCTAssertEqual(CallPreflight.decide(settings: unknown, microphone: .granted, injectedMicrophone: false), .dial)
        // Own key: credits don't matter.
        let own = CallSettings(["available": true, "mode": "own_key", "credits_left": 0])
        XCTAssertEqual(CallPreflight.decide(settings: own, microphone: .granted, injectedMicrophone: false), .dial)

        let keyless = CallSettings(["available": false, "unavailable_code": "VOICE_CALL_KEY_REQUIRED", "mode": "none"])
        XCTAssertTrue(keyless.needsOwnKey)
        XCTAssertEqual(CallPreflight.decide(settings: keyless, microphone: .undetermined, injectedMicrophone: false), .keyRequired)
        let stopped = CallSettings(["available": false, "unavailable_code": "AGENT_NOT_RUNNING"])
        XCTAssertEqual(CallPreflight.decide(settings: stopped, microphone: .granted, injectedMicrophone: false), .unavailable(code: "AGENT_NOT_RUNNING"))
        XCTAssertEqual(CallPreflight.decide(settings: nil, microphone: .granted, injectedMicrophone: false), .unavailable(code: "VOICE_CALL_UNAVAILABLE"))
    }

    @MainActor
    func testSessionMode() {
        let server = ServerBackend(session: .init(baseURL: URL(string: "https://example.invalid")!, token: "t", displayName: "A"))
        let bot = BotProfile(id: "b", name: "B", look: Look(shape: "gumdrop", color: "blue"), isChief: false)
        let call = CallSession(bot: bot, server: server, thread: nil,
                               settings: CallSettings(["available": true, "credits_per_minute": 10, "mode": "lynxce"]))
        XCTAssertEqual(call.mode, "lynxce")
        let own = CallSession(bot: bot, server: server, thread: nil,
                              settings: CallSettings(["available": true, "mode": "own_key"]))
        XCTAssertEqual(own.mode, "own_key")
    }

    func testServerEndReasonsExplainThemselves() {
        XCTAssertNil(CallSession.endCode("hangup"))
        XCTAssertNil(CallSession.endCode("timeout"))
        XCTAssertEqual(CallSession.endCode("balance"), "INSUFFICIENT_CREDITS")
        XCTAssertEqual(CallSession.endCode("time_limit"), "VOICE_CALL_TIME_LIMIT")
        XCTAssertEqual(CallSession.endCode("error"), "VOICE_CALL_REPLACED")
        for code in ["VOICE_CALL_TIME_LIMIT", "VOICE_CALL_REPLACED"] {
            XCTAssertNotEqual(L("call.code.\(code)"), "call.code.\(code)")
        }
    }

    // MARK: Floating window

    func testFloatingWindowFollowsTheCall() {
        func mode(_ phase: CallSession.Phase, _ state: CallState = .listening, muted: Bool = false,
                  upstream: Bool = false, interrupted: Bool = false) -> CallTile.Mode {
            CallTile.mode(phase: phase, state: state, muted: muted, upstreamReconnecting: upstream, audioInterrupted: interrupted)
        }
        XCTAssertEqual(mode(.connecting), .connecting)
        XCTAssertEqual(mode(.reconnecting, .botSpeaking), .reconnecting)
        XCTAssertEqual(mode(.ended, .botSpeaking), .ended)
        XCTAssertEqual(mode(.live), .listening)
        XCTAssertEqual(mode(.live, .userSpeaking), .hearing)
        XCTAssertEqual(mode(.live, .thinking), .thinking)
        XCTAssertEqual(mode(.live, .botSpeaking), .speaking)
        // A voice change re-opens the model connection.
        XCTAssertEqual(mode(.live, .botSpeaking, upstream: true), .reconnecting)
        // A phone call or Siri took the audio.
        XCTAssertEqual(mode(.live, .botSpeaking, interrupted: true), .paused)
        // Muted shows while the user would talk, not over the Bot's answer.
        XCTAssertEqual(mode(.live, .listening, muted: true), .muted)
        XCTAssertEqual(mode(.live, .userSpeaking, muted: true), .muted)
        XCTAssertEqual(mode(.live, .botSpeaking, muted: true), .speaking)
        XCTAssertEqual(mode(.live, .thinking, muted: true), .thinking)

        XCTAssertEqual(CallTile.frameRate(floating: true, mode: .speaking), 15)
        XCTAssertEqual(CallTile.frameRate(floating: true, mode: .ended), 2)
        XCTAssertEqual(CallTile.frameRate(floating: false, mode: .speaking), 4)
        for key in ["call.pip.setting", "call.pip.setting.detail", "call.pip.working"] {
            XCTAssertNotEqual(L(key), key)
        }
    }

    func testFloatingWindowIsOnUnlessTurnedOff() {
        let defaults = UserDefaults.standard
        let saved = defaults.object(forKey: CallTile.settingKey)
        defer { defaults.set(saved, forKey: CallTile.settingKey) }
        defaults.removeObject(forKey: CallTile.settingKey)
        XCTAssertTrue(CallTile.enabled)
        defaults.set(false, forKey: CallTile.settingKey)
        XCTAssertFalse(CallTile.enabled)
    }

    /// Draws the tile the floating window shows, once per state, and keeps the pictures with the
    /// test results. The simulator has no Picture in Picture, so this is where the drawing is seen.
    /// `TEST_RUNNER_PIP_AVATAR=<image path>` puts a voice portrait in the frames.
    @MainActor
    func testFloatingWindowTileDraws() throws {
        let avatar = ProcessInfo.processInfo.environment["PIP_AVATAR"].flatMap(UIImage.init(contentsOfFile:))
        let cases: [(String, CallTile.Mode, String, String, Bool)] = [
            ("speaking", .speaking, "03:27", "正在说", false),
            ("listening", .listening, "03:31", "在听", true),
            ("thinking", .thinking, "03:35", "思考中", false),
            ("muted", .muted, "03:40", "已静音", false),
            ("ended", .ended, "03:42", "通话已结束", false),
        ]
        let format = UIGraphicsImageRendererFormat()
        format.scale = 2
        for (name, mode, clock, status, working) in cases {
            let tile = CallTileDrawing(mode: mode, level: 0.6, accent: .systemTeal, avatar: avatar, badge: nil,
                                       clock: clock, status: status, working: working ? L("call.pip.working") : nil, time: 0.4)
            let image = UIGraphicsImageRenderer(size: CallTileDrawing.size, format: format).image { tile.draw(in: $0.cgContext) }
            XCTAssertEqual(image.size, CallTileDrawing.size)
            let attachment = XCTAttachment(image: image)
            attachment.name = "pip-tile-\(name)"
            attachment.lifetime = .keepAlways
            add(attachment)
        }
    }

    func testAvatarCacheKeysOnTheVersion() throws {
        let v1 = try XCTUnwrap(URL(string: "http://127.0.0.1:18802/api/voice-call/avatars/longanqian_v3.1.webp?v=4cd9d901af"))
        let v2 = try XCTUnwrap(URL(string: "http://127.0.0.1:18802/api/voice-call/avatars/longanqian_v3.1.webp?v=0000000000"))
        let bare = try XCTUnwrap(URL(string: "https://cdn.example.com/a/b/longanqian_v3.1.webp"))
        XCTAssertEqual(VoiceAvatarCache.key(v1), "longanqian_v3.1-4cd9d901af.webp")
        XCTAssertNotEqual(VoiceAvatarCache.key(v1), VoiceAvatarCache.key(v2))
        XCTAssertEqual(VoiceAvatarCache.key(bare), "longanqian_v3.1.webp")
    }
}
