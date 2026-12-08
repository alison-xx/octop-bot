import ActivityKit
import AppIntents
import Foundation

/// The call on the lock screen and in the Dynamic Island. Shared by the app and the CallActivity extension.
nonisolated struct CallActivityAttributes: ActivityAttributes {
    nonisolated struct ContentState: Codable, Hashable, Sendable {
        /// The call's start, so `Text(timerInterval:)` counts without updates.
        var startedAt: Date
        /// Already localized by the app ("Listening", "Reconnecting…").
        var status: String
        var muted: Bool
    }

    var botName: String
    /// The Bot's ink as `#RRGGBB`.
    var accentHex: String
    /// The button's label in the app's language (the extension has no strings of its own).
    var hangUpLabel: String
}

/// "Hang up" on the Live Activity. It runs in the app's process, which owns the call.
nonisolated struct HangUpCallIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "call.hangUp"
    static let isDiscoverable = false

    init() {}

    func perform() async throws -> some IntentResult {
        #if !CALL_ACTIVITY_EXTENSION
        await MainActor.run { CallSession.current?.hangUp() }
        #endif
        return .result()
    }
}
