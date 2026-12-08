import Foundation

/// mobile/PROTOCOL.md → "V. Voice calls": settings, voices and previews.
extension ServerBackend {
    /// Where calls go. DEBUG builds can point them at a test server (`-VoiceCallBaseURL http://127.0.0.1:18795`).
    var callBaseURL: URL {
        #if DEBUG
        if let text = UserDefaults.standard.string(forKey: "VoiceCallBaseURL"), let url = URL(string: text) { return url }
        #endif
        return session.baseURL
    }

    /// DEBUG: call a Bot on another test server than the one signed in (`-VoiceCallToken <jwt> -VoiceCallAgent <id>`).
    private var callToken: String {
        #if DEBUG
        if let token = UserDefaults.standard.string(forKey: "VoiceCallToken"), !token.isEmpty { return token }
        #endif
        return session.token
    }

    func callAgent(_ agent: String) -> String {
        #if DEBUG
        if let override = UserDefaults.standard.string(forKey: "VoiceCallAgent"), !override.isEmpty { return override }
        #endif
        return agent
    }

    private var callHeaders: [String: String] { ["Authorization": "Bearer \(callToken)"] }

    private func callJSON(_ method: HTTPMethod, _ path: String, json body: Any? = nil) async throws -> Any {
        guard callBaseURL != session.baseURL else { return try await json(method, path, json: body) }
        let request = try HTTP.request(callBaseURL.appending(path: path), method: method, headers: callHeaders, json: body)
        let (data, response) = try await HTTP.data(for: request)
        guard (200..<300).contains(response.statusCode) else {
            throw APIError.from(status: response.statusCode, message: HTTP.errorMessage(data), code: HTTP.errorCode(data))
        }
        return (try? JSONSerialization.jsonObject(with: data)) ?? NSNull()
    }

    func callVoices() async throws -> CallVoiceList {
        CallVoiceList(try await callJSON(.get, "/api/voice-call/voices"))
    }

    func callSettings(agent: String) async throws -> CallSettings {
        CallSettings(try await callJSON(.get, "/api/agents/\(callAgent(agent))/voice-call"))
    }

    /// `nil` follows the account default.
    func setCallVoice(_ voice: String?, agent: String) async throws -> CallSettings {
        CallSettings(try await callJSON(.put, "/api/agents/\(callAgent(agent))/voice-call", json: ["voice": voice.map { $0 as Any } ?? NSNull()]))
    }

    func setDefaultCallVoice(_ voice: String) async throws {
        _ = try await callJSON(.put, "/api/voice-call/default", json: ["voice": voice])
    }

    /// The voice's portrait, from the `avatar` path the voice list gave.
    func callAvatarURL(_ voice: CallVoice) -> URL? {
        voice.avatarURL(base: callBaseURL)
    }

    func callPreferences() async throws -> CallPreferences {
        CallPreferences(try await callJSON(.get, "/api/voice-call/preferences"))
    }

    /// "接通后 Bot 先打招呼".
    func setCallGreeting(_ greeting: Bool) async throws -> CallPreferences {
        CallPreferences(try await callJSON(.put, "/api/voice-call/preferences", json: ["greeting": greeting]))
    }

    /// The user's own 千问 key goes to the server only (stored encrypted there); the phone keeps nothing.
    func saveCallKey(_ key: String) async throws -> CallPreferences {
        CallPreferences(try await callJSON(.put, "/api/voice-call/own-key", json: ["api_key": key]))
    }

    func removeCallKey() async throws -> CallPreferences {
        CallPreferences(try await callJSON(.delete, "/api/voice-call/own-key"))
    }

    /// Tests `key`, or the saved key when nil.
    func testCallKey(_ key: String? = nil) async throws -> CallKeyTest {
        CallKeyTest(try await callJSON(.post, "/api/voice-call/own-key/test", json: key.map { ["api_key": $0] } ?? [:]))
    }

    /// The voice's ~5 s sample, downloaded once into Caches.
    func callVoicePreview(_ voice: String) async throws -> URL {
        let folder = URL.cachesDirectory.appending(path: "voice-previews", directoryHint: .isDirectory)
        let file = folder.appending(path: voice.replacingOccurrences(of: "/", with: "_") + ".m4a")
        if FileManager.default.fileExists(atPath: file.path()) { return file }
        let request = try HTTP.request(callBaseURL.appending(path: "/api/voice-call/voices/\(voice)/preview"), headers: callHeaders)
        let (data, response) = try await HTTP.data(for: request)
        guard (200..<300).contains(response.statusCode), !data.isEmpty else {
            throw APIError.from(status: response.statusCode, message: HTTP.errorMessage(data), code: HTTP.errorCode(data))
        }
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try data.write(to: file, options: .atomic)
        return file
    }

    func callSocketURL(agent: String, thread: String?, voice: String?, resume: (call: String, token: String)?) -> URL {
        // A Bot on a DEBUG test server has none of this account's threads.
        let thread = callAgent(agent) == agent ? thread : nil
        return CallURL.socket(base: callBaseURL, agent: callAgent(agent), token: callToken, thread: thread, voice: voice, resume: resume)
    }
}
