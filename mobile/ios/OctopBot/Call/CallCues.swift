import AudioToolbox
import AVFoundation
import UIKit

/// The call's cue sounds and haptics (mobile/PROTOCOL.md → "Client cues").
///
/// Cues are system sounds, so the ringer switch silences them; the haptic always plays (when the app's
/// haptics are on). Dialing already sets up the call's own `playAndRecord` session and keeps it playing
/// (silence), so the app stays alive if the user leaves it before the call connects; the ring-back itself
/// is a system sound like every other cue.
final class CallCuePlayer {
    static let shared = CallCuePlayer()

    private var sounds: [CallCue: SystemSoundID] = [:]
    private var lengths: [CallCue: TimeInterval] = [:]
    /// Silence that keeps the dialing session playing (and the app running in the background).
    private var keepAlive: AVAudioPlayer?
    private var ring: SystemSoundID = 0
    private var ringTimer: Timer?
    private var dialing = false

    private init() {
        for cue in CallCue.allCases where cue != .dialing {
            guard let url = Bundle.main.url(forResource: cue.fileName, withExtension: "wav") else { continue }
            var id: SystemSoundID = 0
            if AudioServicesCreateSystemSoundID(url as CFURL, &id) == noErr { sounds[cue] = id }
            if let file = try? AVAudioFile(forReading: url) {
                lengths[cue] = Double(file.length) / file.processingFormat.sampleRate
            }
        }
    }

    /// Plays `cue` unless the Bot is speaking. Returns how long it sounds (the microphone sends silence
    /// meanwhile, so the Bot doesn't hear our own cue).
    @discardableResult
    func play(_ cue: CallCue, botSpeaking: Bool = false) -> TimeInterval {
        let decision = CuePolicy.decide(cue, botSpeaking: botSpeaking, hapticsOn: Preferences.shared.haptics)
        if let haptic = decision.haptic { Self.fire(haptic) }
        guard decision.sound, let id = sounds[cue] else { return 0 }
        AudioServicesPlaySystemSound(id)
        return lengths[cue] ?? 0
    }

    /// The ring-back loop while the call connects. Sets up the call's session afresh (`speaker`: the user's
    /// output choice), so neither the previous call's route nor another category carries over.
    func startDialing(speaker: Bool) {
        guard !dialing else { return }
        dialing = true
        if let haptic = CuePolicy.decide(.dialing, botSpeaking: false, hapticsOn: Preferences.shared.haptics).haptic { Self.fire(haptic) }
        try? CallAudio.configureSession(speaker: speaker)
        if let player = try? AVAudioPlayer(data: Self.silence) {
            player.numberOfLoops = -1
            player.play()
            keepAlive = player
        }
        guard let url = Bundle.main.url(forResource: CallCue.dialing.fileName, withExtension: "wav") else { return }
        var id: SystemSoundID = 0
        guard AudioServicesCreateSystemSoundID(url as CFURL, &id) == noErr else { return }
        ring = id
        AudioServicesPlaySystemSound(id)
        let length = (try? AVAudioFile(forReading: url)).map { Double($0.length) / $0.processingFormat.sampleRate } ?? 3
        ringTimer = Timer.scheduledTimer(withTimeInterval: max(1, length), repeats: true) { _ in AudioServicesPlaySystemSound(id) }
    }

    func stopDialing() {
        guard dialing else { return }
        dialing = false
        ringTimer?.invalidate()
        ringTimer = nil
        // Disposing of the sound also cuts a ring that is still sounding.
        if ring != 0 { AudioServicesDisposeSystemSoundID(ring) }
        ring = 0
        keepAlive?.stop()
        keepAlive = nil
    }

    var isDialing: Bool { dialing }

    /// Half a second of 8 kHz mono PCM16 silence, as a WAV file.
    private static let silence: Data = {
        let rate: UInt32 = 8_000
        let bytes: UInt32 = rate
        var data = Data()
        func text(_ value: String) { data.append(contentsOf: Array(value.utf8)) }
        func u32(_ value: UInt32) { withUnsafeBytes(of: value.littleEndian) { data.append(contentsOf: $0) } }
        func u16(_ value: UInt16) { withUnsafeBytes(of: value.littleEndian) { data.append(contentsOf: $0) } }
        text("RIFF"); u32(36 + bytes); text("WAVE")
        text("fmt "); u32(16); u16(1); u16(1); u32(rate); u32(rate * 2); u16(2); u16(16)
        text("data"); u32(bytes)
        data.append(Data(count: Int(bytes)))
        return data
    }()

    static func fire(_ haptic: CueHaptic) {
        switch haptic {
        case .light: UIImpactFeedbackGenerator(style: .light).impactOccurred()
        case .soft: UIImpactFeedbackGenerator(style: .soft).impactOccurred()
        case .rigid: UIImpactFeedbackGenerator(style: .rigid).impactOccurred()
        case .success: UINotificationFeedbackGenerator().notificationOccurred(.success)
        case .warning: UINotificationFeedbackGenerator().notificationOccurred(.warning)
        case .error: UINotificationFeedbackGenerator().notificationOccurred(.error)
        }
    }
}
