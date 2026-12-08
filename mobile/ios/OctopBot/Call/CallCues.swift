import AudioToolbox
import AVFoundation
import UIKit

/// The call's cue sounds and haptics (mobile/PROTOCOL.md → "Client cues").
///
/// Short cues are system sounds, so the ringer switch silences them; the haptic always plays (when the
/// app's haptics are on). The dialing loop plays before the call's audio starts, in the `ambient` category,
/// which the ringer switch silences too and which stops at once when the call connects.
final class CallCuePlayer {
    static let shared = CallCuePlayer()

    private var sounds: [CallCue: SystemSoundID] = [:]
    private var lengths: [CallCue: TimeInterval] = [:]
    private var dialer: AVAudioPlayer?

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

    /// The ring-back loop while the call connects.
    func startDialing() {
        guard dialer == nil, let url = Bundle.main.url(forResource: CallCue.dialing.fileName, withExtension: "wav") else { return }
        if let haptic = CuePolicy.decide(.dialing, botSpeaking: false, hapticsOn: Preferences.shared.haptics).haptic { Self.fire(haptic) }
        let session = AVAudioSession.sharedInstance()
        // Before the call's own session: `ambient` follows the ringer switch and leaves other audio playing.
        if session.category != .playAndRecord {
            try? session.setCategory(.ambient, options: [.mixWithOthers])
            try? session.setActive(true)
        }
        guard let player = try? AVAudioPlayer(contentsOf: url) else { return }
        player.numberOfLoops = -1
        player.volume = 0.8
        player.play()
        dialer = player
    }

    func stopDialing() {
        guard let dialer else { return }
        self.dialer = nil
        dialer.setVolume(0, fadeDuration: 0.08)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { dialer.stop() }
    }

    var isDialing: Bool { dialer != nil }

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
