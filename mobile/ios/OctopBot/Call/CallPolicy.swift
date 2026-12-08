import AVFoundation
import Foundation

/// Small decisions of a voice call, kept apart from the UI and the audio so they can be tested.

/// The bars in the call's header, from the ping/pong round trip.
nonisolated enum CallNetwork: Equatable, Sendable {
    case good, fair, poor

    /// RTT > 800 ms or no pong for 3 s is poor (mobile/PROTOCOL.md); over 300 ms is fair.
    static func quality(rtt: TimeInterval?, sincePong: TimeInterval) -> CallNetwork {
        if sincePong > 3 { return .poor }
        guard let rtt else { return .good }
        if rtt > 0.8 { return .poor }
        if rtt > 0.3 { return .fair }
        return .good
    }

    var bars: Int {
        switch self {
        case .good: 3
        case .fair: 2
        case .poor: 1
        }
    }
}

/// Where the Bot's voice comes out.
nonisolated struct CallRoute: Equatable, Sendable {
    enum Kind: Equatable, Sendable { case speaker, receiver, headphones, bluetooth, car, airplay, other }

    var kind: Kind
    /// What the user reads: "扬声器", "听筒", or the device's own name ("AirPods Pro").
    var title: String

    var symbol: String {
        switch kind {
        case .speaker: "speaker.wave.2.fill"
        case .receiver: "iphone"
        case .headphones: "headphones"
        case .bluetooth: title.localizedCaseInsensitiveContains("airpods") ? "airpods" : "headphones"
        case .car: "car.fill"
        case .airplay: "airplayaudio"
        case .other: "speaker.fill"
        }
    }

    /// A headset or another device took over; the speaker toggle no longer applies.
    var isExternal: Bool { kind != .speaker && kind != .receiver }

    static func describe(portType: AVAudioSession.Port, portName: String) -> CallRoute {
        let name = portName.trimmingCharacters(in: .whitespacesAndNewlines)
        func named(_ kind: Kind, _ fallback: String) -> CallRoute { CallRoute(kind: kind, title: name.isEmpty ? L(fallback) : name) }
        switch portType {
        case .builtInSpeaker: return CallRoute(kind: .speaker, title: L("call.speaker"))
        case .builtInReceiver: return CallRoute(kind: .receiver, title: L("call.earpiece"))
        case .headphones, .headsetMic: return CallRoute(kind: .headphones, title: L("call.route.headphones"))
        case .bluetoothHFP, .bluetoothA2DP, .bluetoothLE: return named(.bluetooth, "call.route.bluetooth")
        case .carAudio: return named(.car, "call.route.car")
        case .airPlay: return named(.airplay, "call.route.airplay")
        case .usbAudio, .HDMI, .lineOut: return named(.other, "call.route.external")
        default: return named(.other, "call.route.external")
        }
    }

    static func current(_ session: AVAudioSession = .sharedInstance()) -> CallRoute? {
        guard let output = session.currentRoute.outputs.first else { return nil }
        return describe(portType: output.portType, portName: output.portName)
    }

    /// Whether a headset or car is connected (the route picker then lists more than the phone).
    static func hasExternalOutput(_ session: AVAudioSession = .sharedInstance()) -> Bool {
        let external: Set<AVAudioSession.Port> = [.headphones, .headsetMic, .bluetoothHFP, .bluetoothA2DP, .bluetoothLE, .carAudio, .usbAudio]
        return session.currentRoute.outputs.contains { external.contains($0.portType) }
            || (session.availableInputs ?? []).contains { external.contains($0.portType) }
    }
}

/// The user's default output for a call (Settings → 语音通话): speaker unless they chose the earpiece.
nonisolated enum CallOutputDefault {
    static let key = "call.speakerDefault"

    static var speaker: Bool {
        get { UserDefaults.standard.object(forKey: key) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: key) }
    }
}

/// The floating window (Picture in Picture) that keeps the call in view while the app is in the background.
nonisolated enum CallTile {
    enum Mode: Equatable, Sendable { case connecting, reconnecting, paused, muted, listening, hearing, thinking, speaking, ended }

    /// Settings → 语音通话 → "通话小窗"; on unless the user turned it off.
    static let settingKey = "call.pip"

    static var enabled: Bool { UserDefaults.standard.object(forKey: settingKey) as? Bool ?? true }

    /// Same order as the call screen's status line.
    static func mode(phase: CallSession.Phase, state: CallState, muted: Bool, upstreamReconnecting: Bool, audioInterrupted: Bool) -> Mode {
        switch phase {
        case .connecting: return .connecting
        case .ended: return .ended
        case .reconnecting: return .reconnecting
        case .live: break
        }
        if upstreamReconnecting { return .reconnecting }
        if audioInterrupted { return .paused }
        if muted && state != .botSpeaking && state != .thinking { return .muted }
        switch state {
        case .listening: return .listening
        case .userSpeaking: return .hearing
        case .thinking: return .thinking
        case .botSpeaking: return .speaking
        }
    }

    /// Frames a second: smooth while the window is up, a trickle for the hidden inline layer.
    static func frameRate(floating: Bool, mode: Mode) -> Int {
        guard floating else { return 4 }
        return mode == .ended ? 2 : 15
    }
}

/// The shared cue sounds (mobile/shared/voice-call-tones).
nonisolated enum CallCue: String, CaseIterable, Sendable {
    case dialing, connected, ended, muteOn = "mute_on", muteOff = "mute_off", reconnecting, reconnected, warning, failed

    var fileName: String { "call-tone-\(rawValue)" }
}

nonisolated enum CueHaptic: Equatable, Sendable { case light, soft, rigid, success, warning, error }

/// Whether a cue makes a sound and which haptic goes with it.
nonisolated enum CuePolicy {
    struct Decision: Equatable, Sendable {
        var sound: Bool
        var haptic: CueHaptic?
    }

    /// Never over the Bot's voice (haptic only); the haptic follows the app's haptics switch. The ringer
    /// switch is honoured by playing the cue as a system sound.
    static func decide(_ cue: CallCue, botSpeaking: Bool, hapticsOn: Bool) -> Decision {
        Decision(sound: !botSpeaking, haptic: hapticsOn ? haptic(cue) : nil)
    }

    static func haptic(_ cue: CallCue) -> CueHaptic {
        switch cue {
        case .dialing: .soft
        case .connected: .success
        case .ended: .rigid
        case .muteOn, .muteOff: .light
        case .reconnecting: .rigid
        case .reconnected: .soft
        case .warning: .warning
        case .failed: .error
        }
    }
}

/// What tapping the call button does, before any socket opens.
nonisolated enum CallPreflight: Equatable, Sendable {
    case dial
    /// First call: explain why the microphone is needed, then ask.
    case explainMicrophone
    /// The user said no before: only Settings can change it.
    case microphoneDenied
    /// Not enough credits for one minute (`lynxce`).
    case topUp(needed: Double)
    /// A local server with no 千问 key.
    case keyRequired
    case unavailable(code: String)

    static func decide(settings: CallSettings?, microphone: AVAudioApplication.recordPermission, injectedMicrophone: Bool) -> CallPreflight {
        guard let settings else { return .unavailable(code: "VOICE_CALL_UNAVAILABLE") }
        if settings.needsOwnKey { return .keyRequired }
        guard settings.available else { return .unavailable(code: settings.unavailableCode ?? "VOICE_CALL_UNAVAILABLE") }
        if settings.mode != "own_key", let rate = settings.creditsPerMinute, let left = settings.creditsLeft, left < rate {
            return .topUp(needed: rate)
        }
        if !injectedMicrophone {
            switch microphone {
            case .undetermined: return .explainMicrophone
            case .denied: return .microphoneDenied
            default: break
            }
        }
        return .dial
    }
}

/// The "📞" line's `additional_kwargs.octop_voice_call`: one call, drawn as a card in the chat.
nonisolated struct VoiceCallRecord: Hashable, Sendable {
    struct Line: Hashable, Sendable {
        var fromUser: Bool
        var text: String
    }

    var callId: String
    var seconds: TimeInterval
    var mode: String?
    var voice: String?
    var lines: [Line]

    init?(_ object: Any?) {
        guard let object = object as? [String: Any], let callId = object["call_id"] as? String, !callId.isEmpty else { return nil }
        self.callId = callId
        seconds = (object["seconds"] as? NSNumber)?.doubleValue ?? 0
        mode = object["mode"] as? String
        voice = object["voice"] as? String
        lines = (object["lines"] as? [[String: Any]] ?? []).compactMap { line in
            guard let text = line["text"] as? String, !text.isEmpty else { return nil }
            return Line(fromUser: line["role"] as? String == "user", text: text)
        }
    }

    /// The metadata of one history entry (top-level fields; `additional_kwargs` as stored, just in case):
    /// the card itself, or the call a transcript line belongs to.
    static func metadata(_ row: [String: Any]) -> (card: VoiceCallRecord?, turn: String?) {
        let extra = row["additional_kwargs"] as? [String: Any] ?? [:]
        let card = VoiceCallRecord(row["octop_voice_call"] ?? extra["octop_voice_call"])
        let turn = (row["octop_voice_call_turn"] ?? extra["octop_voice_call_turn"]) as? String
        return (card, turn.flatMap { $0.isEmpty ? nil : $0 })
    }
}
