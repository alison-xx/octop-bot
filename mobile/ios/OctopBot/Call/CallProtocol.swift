import Foundation

/// Wire types of a voice call (mobile/PROTOCOL.md → "V. Voice calls").
nonisolated struct CallVoice: Identifiable, Hashable, Sendable {
    var id: String
    var name: String
    var style: String
    var gender: String
    var language: String
    /// The portrait's server path (`/api/voice-call/avatars/{id}.webp`) or full URL; nil from older servers.
    var avatar: String?

    init?(_ row: [String: Any]) {
        guard let id = row["id"] as? String, !id.isEmpty else { return nil }
        self.id = id
        name = row["name"] as? String ?? id
        style = row["style"] as? String ?? ""
        gender = row["gender"] as? String ?? ""
        language = row["language"] as? String ?? ""
        avatar = (row["avatar"] as? String).flatMap { $0.isEmpty ? nil : $0 }
    }

    /// The portrait on `base` (the server the voices came from). Full URLs are used as they are.
    func avatarURL(base: URL) -> URL? {
        guard let avatar else { return nil }
        if let absolute = URL(string: avatar), absolute.scheme != nil { return absolute }
        var root = base.absoluteString
        while root.hasSuffix("/") { root.removeLast() }
        return URL(string: root + (avatar.hasPrefix("/") ? avatar : "/" + avatar))
    }
}

nonisolated struct CallVoiceList: Equatable, Sendable {
    /// The account's default voice.
    var defaultVoice: String?
    var voices: [CallVoice]

    init(_ body: Any) {
        let object = body as? [String: Any] ?? [:]
        defaultVoice = object["default"] as? String
        voices = (object["voices"] as? [[String: Any]] ?? []).compactMap(CallVoice.init)
    }
}

/// `GET /api/agents/{id}/voice-call`.
nonisolated struct CallSettings: Equatable, Sendable {
    var voice: String?
    var voiceIsDefault: Bool
    var available: Bool
    var unavailableCode: String?
    var creditsPerMinute: Double?
    /// `lynxce` (credits), `own_key` (the user's 千问 key) or `none`; nil from older servers.
    var mode: String?
    /// The account's spendable credits (`lynxce`); nil when the server could not read them.
    var creditsLeft: Double?
    var greeting: Bool

    init(_ body: Any) {
        let object = body as? [String: Any] ?? [:]
        voice = object["voice"] as? String
        voiceIsDefault = object["voice_is_default"] as? Bool ?? true
        available = object["available"] as? Bool ?? false
        unavailableCode = object["unavailable_code"] as? String
        creditsPerMinute = (object["credits_per_minute"] as? NSNumber)?.doubleValue
        mode = object["mode"] as? String
        creditsLeft = (object["credits_left"] as? NSNumber)?.doubleValue
        greeting = object["greeting"] as? Bool ?? true
    }

    /// A local server without a 千问 key: the button stays, tapping explains how to add one.
    var needsOwnKey: Bool { !available && unavailableCode == CallKeyCode.required }
}

/// Error codes of the user's own 千问 key (`own_key` mode).
nonisolated enum CallKeyCode {
    static let required = "VOICE_CALL_KEY_REQUIRED"
    static let invalid = "VOICE_CALL_KEY_INVALID"
    static let noBalance = "VOICE_CALL_KEY_NO_BALANCE"

    /// Errors the user fixes in the voice-call settings, not by calling again.
    static func isKeyProblem(_ code: String?) -> Bool {
        code == required || code == invalid || code == noBalance
    }
}

/// `GET /api/voice-call/preferences`.
nonisolated struct CallPreferences: Equatable, Sendable {
    struct OwnKey: Equatable, Sendable {
        /// Only local/self-hosted servers accept a key.
        var allowed: Bool
        var configured: Bool
        /// The saved key, masked (`sk-…a1b2`).
        var keyHint: String?
    }

    var voice: String?
    var greeting: Bool
    var mode: String
    var ownKey: OwnKey
    var keyHelpURL: URL?

    init(_ body: Any) {
        let object = body as? [String: Any] ?? [:]
        voice = object["voice"] as? String
        greeting = object["greeting"] as? Bool ?? true
        mode = object["mode"] as? String ?? "none"
        let key = object["own_key"] as? [String: Any] ?? [:]
        ownKey = OwnKey(
            allowed: key["allowed"] as? Bool ?? false,
            configured: key["configured"] as? Bool ?? false,
            keyHint: (key["key_hint"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        )
        keyHelpURL = (object["key_help_url"] as? String).flatMap(URL.init(string:)).flatMap { $0.scheme == "https" ? $0 : nil }
    }
}

/// `POST /api/voice-call/own-key/test`.
nonisolated struct CallKeyTest: Equatable, Sendable {
    var ok: Bool
    var code: String?
    var message: String?

    init(_ body: Any) {
        let object = body as? [String: Any] ?? [:]
        ok = object["ok"] as? Bool ?? false
        code = object["code"] as? String
        message = (object["message"] as? String).flatMap { $0.isEmpty ? nil : $0 }
    }
}

/// What the server says the call is doing; drives the character.
nonisolated enum CallState: String, Sendable {
    case listening, userSpeaking = "user_speaking", thinking, botSpeaking = "bot_speaking"
}

/// The Bot task a call started (`task` frame): the whole state each time.
nonisolated struct CallTask: Equatable, Sendable {
    enum Status: String, Sendable { case running, confirm, done, failed, cancelled }

    var id: String
    var status: Status
    /// The task in one line.
    var title: String
    /// The tool the Bot is using now (localized), while running.
    var step: String
    /// What needs approval (`confirm`), or the start of the answer / the error.
    var summary: String

    var isActive: Bool { status == .running || status == .confirm }
}

/// A JSON frame from the server.
nonisolated enum CallFrame: Equatable, Sendable {
    struct Ready: Equatable, Sendable {
        var callId: String
        var resume: String
        var voice: String?
        var inputRate: Int
        var outputRate: Int
        var threadId: String?
        var resumed: Bool
        var elapsed: TimeInterval
        var maxSeconds: TimeInterval?
        /// The rate quoted for this call; nil in `own_key` mode.
        var creditsPerMinute: Double? = nil
        var mode: String? = nil
    }

    enum Speaker: Equatable, Sendable { case user, bot }

    case ready(Ready)
    case state(CallState)
    case interrupted
    case transcript(Speaker, id: String, text: String, final: Bool)
    case notice(code: String, value: Int?)
    case task(CallTask)
    case error(code: String, message: String?)
    case ended(reason: String, seconds: TimeInterval, threadId: String?)
    case pong(sent: Double)
    case unknown

    static func parse(_ text: String) -> CallFrame? {
        guard let object = try? JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any] else { return nil }
        return parse(object)
    }

    static func parse(_ frame: [String: Any]) -> CallFrame {
        func number(_ key: String) -> Double? { (frame[key] as? NSNumber)?.doubleValue }
        func string(_ key: String) -> String? {
            guard let value = frame[key] as? String, !value.isEmpty else { return nil }
            return value
        }
        switch frame["type"] as? String {
        case "ready":
            guard let callId = string("call_id") else { return .unknown }
            return .ready(Ready(
                callId: callId,
                resume: string("resume") ?? "",
                voice: string("voice"),
                inputRate: Int(number("input_rate") ?? 16_000),
                outputRate: Int(number("output_rate") ?? 24_000),
                threadId: string("thread_id"),
                resumed: frame["resumed"] as? Bool ?? false,
                elapsed: number("elapsed") ?? 0,
                maxSeconds: number("max_seconds"),
                creditsPerMinute: number("credits_per_minute"),
                mode: string("mode")
            ))
        case "state":
            return (frame["state"] as? String).flatMap(CallState.init(rawValue:)).map(CallFrame.state) ?? .unknown
        case "interrupted":
            return .interrupted
        case "user.transcript", "bot.transcript":
            guard let id = string("id") else { return .unknown }
            let speaker: Speaker = frame["type"] as? String == "user.transcript" ? .user : .bot
            return .transcript(speaker, id: id, text: frame["text"] as? String ?? "", final: frame["final"] as? Bool ?? false)
        case "notice":
            let value = number("minutes_left") ?? number("seconds_left")
            return .notice(code: string("code") ?? "", value: value.map { Int($0) })
        case "task":
            guard let id = string("task_id"), let status = string("status").flatMap(CallTask.Status.init(rawValue:)) else {
                return .unknown
            }
            return .task(CallTask(
                id: id,
                status: status,
                title: frame["title"] as? String ?? "",
                step: frame["step"] as? String ?? "",
                summary: frame["summary"] as? String ?? ""
            ))
        case "error":
            return .error(code: string("code") ?? "NETWORK_ERROR", message: string("message"))
        case "ended":
            return .ended(reason: string("reason") ?? "hangup", seconds: number("seconds") ?? 0, threadId: string("thread_id"))
        case "pong":
            return .pong(sent: number("t") ?? 0)
        default:
            return .unknown
        }
    }

    static func encode(_ object: [String: Any]) -> String {
        (try? JSONSerialization.data(withJSONObject: object)).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
    }
}

nonisolated enum CallURL {
    /// `wss://<server>/api/agents/{id}/voice-call/ws?token=…` (http → ws, https → wss, like the chat socket).
    static func socket(base: URL, agent: String, token: String, thread: String?, voice: String?, resume: (call: String, token: String)?) -> URL {
        var components = URLComponents(url: base.appending(path: "/api/agents/\(agent)/voice-call/ws"), resolvingAgainstBaseURL: false)!
        components.scheme = components.scheme == "https" ? "wss" : "ws"
        var items = [URLQueryItem(name: "token", value: token)]
        if let thread, !thread.isEmpty { items.append(URLQueryItem(name: "thread_id", value: thread)) }
        if let voice, !voice.isEmpty { items.append(URLQueryItem(name: "voice", value: voice)) }
        if let resume {
            items.append(URLQueryItem(name: "call_id", value: resume.call))
            items.append(URLQueryItem(name: "resume", value: resume.token))
        }
        components.queryItems = items
        return components.url!
    }

    /// Reconnect delays after a drop: 0.5, 1, 2, then every 4 s until the server's 30 s window closes.
    static func backoff(attempt: Int) -> TimeInterval {
        [0.5, 1, 2, 4][min(max(attempt, 0), 3)]
    }
}
