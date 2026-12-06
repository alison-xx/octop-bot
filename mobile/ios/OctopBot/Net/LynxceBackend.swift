import Foundation
import UIKit

/// Signed in with a personal Lynxce (灵策智算) account: chat goes straight to the Lynxce model gateway and
/// conversations sync through Lynxce web-chat sessions, so they also appear in Octop Bot on the desktop.
final class LynxceBackend: ChatBackend {
    struct Grant: Codable, Equatable {
        var accountId: String
        var displayName: String?
        var accessToken: String
        var refreshToken: String
        var signupExpiryDay: String? = nil
    }

    static let origin = URL(string: "https://api.lynxce.cn")!
    /// Same prefix the desktop client uses, so desktop and phone list each other's conversations.
    static let sessionPrefix = "octop-bot-v1-"
    private static let grantKey = "lynxce.grant"

    private(set) var grant: Grant
    var signupCredits: Double?
    var signupExpiryDay: String? { grant.signupExpiryDay }
    private let pending: PendingHistoryStore
    private let session: URLSession
    private var signedOut = false
    private var deletionErrors: [String: (bot: String, message: String)] = [:]
    private let bots: LocalBots
    private var refreshing: Task<Grant, Error>?

    var supportsGroups: Bool { false }
    /// Never the raw account id: with no display name the UI shows a generic name.
    var accountName: String {
        let name = (grant.displayName ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return name.isEmpty ? L("account.genericName") : name
    }

    init(grant: Grant, bots: LocalBots = .shared, historyRoot: URL = .applicationSupportDirectory,
         session: URLSession = HTTP.session) {
        self.session = session
        pending = PendingHistoryStore(origin: Self.origin, account: grant.accountId, root: historyRoot)
        self.grant = grant
        self.bots = bots
    }

    static func restore() -> LynxceBackend? {
        Keychain.codable(Grant.self, for: grantKey).map { LynxceBackend(grant: $0) }
    }

    /// The upgrade may retire only the exact direct-login credential captured before recovery.
    @discardableResult
    static func retireRecoveredGrant(_ grant: Grant, owner: String, for key: String = grantKey) -> Bool {
        guard !owner.isEmpty, grant.accountId == owner else { return false }
        return Keychain.replace(grant, with: nil, for: key)
    }

    static func signIn(account: String, password: String) async throws -> LynxceBackend {
        try signedIn(try await call(.post, "/api/auth/password-login", json: ["account": account, "password": password]))
    }

    /// Where a verification code goes: an email when the text has "@", otherwise a phone number
    /// (Lynxce normalizes China numbers itself, so it is sent as typed).
    enum CodeTarget: Equatable {
        case phone(String)
        case email(String)

        init?(_ text: String) {
            let value = text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !value.isEmpty else { return nil }
            self = value.contains("@") ? .email(value) : .phone(value)
        }

        var isEmail: Bool { if case .email = self { true } else { false } }

        /// The code request; email codes are written in the app's language.
        func codeRequest(chinese: Bool) -> (path: String, body: [String: String]) {
            switch self {
            case .phone(let phone): ("/api/auth/phone-code", ["phone": phone])
            case .email(let email): ("/api/auth/email-code", ["email": email, "locale": chinese ? "zh-CN" : "en"])
            }
        }

        func loginRequest(code: String) -> (path: String, body: [String: String]) {
            switch self {
            case .phone(let phone): ("/api/auth/phone-login", ["phone": phone, "code": code])
            case .email(let email): ("/api/auth/email-login", ["email": email, "code": code])
            }
        }
    }

    static func isCode(_ text: String) -> Bool {
        text.count == 6 && text.allSatisfy { $0.isASCII && $0.isNumber }
    }

    /// Send a sign-in code. The response's `devCode` is deliberately never read.
    static func requestCode(target: CodeTarget) async throws {
        let request = target.codeRequest(chinese: Preferences.shared.language.isChinese)
        _ = try await call(.post, request.path, json: request.body)
    }

    /// Sign in with a code; Lynxce creates the account when it is new, so no password is needed.
    static func signIn(target: CodeTarget, code: String) async throws -> LynxceBackend {
        guard isCode(code) else { throw APIError(kind: .rejected, status: 400, message: L("error.codeFormat")) }
        let request = target.loginRequest(code: code)
        return try signedIn(try await call(.post, request.path, json: request.body))
    }

    /// Friendly text for a failed code send or code sign-in.
    static func codeMessage(for error: Error) -> String {
        guard let error = error as? APIError else { return error.localizedDescription }
        switch error.status {
        case 401: return L("error.codeInvalid")
        case 429: return L("error.tooFrequent")
        default: return error.localizedDescription
        }
    }

    /// Store the grant a login returns (`{accessToken, refreshToken, user}`) and start a backend with it.
    private static func signedIn(_ data: Any) throws -> LynxceBackend {
        guard
            let body = data as? [String: Any],
            let user = body["user"] as? [String: Any],
            let id = user["id"] as? String,
            let access = body["accessToken"] as? String,
            let refresh = body["refreshToken"] as? String
        else { throw APIError(kind: .server, status: 502, message: nil) }
        let grant = Grant(accountId: id, displayName: user["displayName"] as? String, accessToken: access, refreshToken: refresh, signupExpiryDay: signupExpiryDayUTC(body))
        Keychain.setCodable(grant, for: grantKey)
        let backend = LynxceBackend(grant: grant)
        backend.signupCredits = newSignupCredits(body)
        return backend
    }

    // MARK: Transport

    /// Picks Octop Bot's App Store products on Lynxce's in-app purchase endpoints without moving
    /// the sign-in out of the multi-session 'web' channel.
    nonisolated static let iapApp = "cn.lynxce.octopbot"
    /// Lynxce's Octop Bot line: every model it offers Octop Bot is named `tencent/…`.
    nonisolated static let modelPrefix = "tencent/"

    static func headers(_ bearer: String?, iap: Bool = false) -> [String: String] {
        // 'web' is Lynxce's multi-session channel; signing in here never signs other devices out.
        var headers = ["X-Lynxce-Client": "web"]
        // Lynxce serves Octop Bot only the Tencent Cloud TokenHub models and records sign-ups made here.
        headers["X-Lynxce-App"] = "octopbot"
        // An account created here shows Octop Bot as its source (Lynxce admin, sign-up notice);
        // Lynxce reads it only when the account is created.
        headers["X-Lynxce-Signup-Site"] = "octop-bot"
        if let bearer { headers["Authorization"] = "Bearer \(bearer)" }
        if iap { headers["X-Lynxce-Iap-App"] = iapApp }
        return headers
    }

    private static func url(_ path: String, query: [String: String] = [:]) -> URL {
        var components = URLComponents(url: origin.appendingPathComponent(path), resolvingAgainstBaseURL: false)!
        if !query.isEmpty { components.queryItems = query.map { URLQueryItem(name: $0.key, value: $0.value) } }
        return components.url!
    }

    /// Lynxce wraps results as `{code: 0, data}`; anything else is a failure.
    static func unwrap(_ data: Data, status: Int) throws -> Any {
        let object = try? JSONSerialization.jsonObject(with: data)
        guard (200..<300).contains(status) else {
            throw APIError.from(status: status, message: HTTP.errorMessage(data), code: HTTP.errorCode(data))
        }
        guard let envelope = object as? [String: Any], let code = envelope["code"] as? Int else {
            throw APIError(kind: .server, status: 502, message: nil)
        }
        guard code == 0 else {
            let status = code == 402 ? 402 : (code == 401 ? 401 : 400)
            throw APIError.from(status: status, message: envelope["message"] as? String, code: HTTP.errorCode(data))
        }
        return envelope["data"] ?? NSNull()
    }

    private static func call(
        _ method: HTTPMethod, _ path: String, bearer: String? = nil,
        query: [String: String] = [:], json: Any? = nil, form: [FormPart]? = nil, iap: Bool = false,
        session: URLSession = HTTP.session
    ) async throws -> Any {
        let request = try HTTP.request(url(path, query: query), method: method, headers: headers(bearer, iap: iap), json: json, form: form)
        let (data, response) = try await HTTP.data(for: request, using: session, delegate: NoAPIRedirect())
        return try unwrap(data, status: response.statusCode)
    }

    /// Authenticated call that rotates the access token once on 401.
    private func call(
        _ method: HTTPMethod, _ path: String, query: [String: String] = [:], json: Any? = nil, form: [FormPart]? = nil,
        iap: Bool = false
    ) async throws -> Any {
        do {
            return try await Self.call(method, path, bearer: grant.accessToken, query: query, json: json, form: form, iap: iap, session: session)
        } catch let error as APIError where error.kind == .unauthorized {
            let fresh = try await refreshed()
            return try await Self.call(method, path, bearer: fresh.accessToken, query: query, json: json, form: form, iap: iap, session: session)
        }
    }

    private func refreshed() async throws -> Grant {
        guard !signedOut else { throw CancellationError() }
        if let refreshing { return try await refreshing.value }
        let current = grant
        let task = Task { () throws -> Grant in
            let data = try await Self.call(.post, "/api/auth/refresh", json: ["refreshToken": current.refreshToken], session: session)
            guard let body = data as? [String: Any], let access = body["accessToken"] as? String else {
                throw APIError(kind: .unauthorized, status: 401, message: nil)
            }
            var next = current
            next.accessToken = access
            if let refresh = body["refreshToken"] as? String { next.refreshToken = refresh }
            guard Keychain.replace(current, with: next, for: Self.grantKey) else { throw CancellationError() }
            self.grant = next
            return next
        }
        refreshing = task
        defer { refreshing = nil }
        do {
            return try await task.value
        } catch is CancellationError {
            throw CancellationError()
        } catch {
            throw APIError(kind: .unauthorized, status: 401, message: nil)
        }
    }

    func accountPhoto() async -> AccountPhoto? {
        guard let profile = try? await call(.get, "/api/user/profile") as? [String: Any] else { return nil }
        return AccountPhoto.direct(profile, accountId: grant.accountId)
    }

    // MARK: Bots and conversations

    func bots() async throws -> [BotProfile] { bots.all }

    private var sessionBots: [String: String] {
        get { UserDefaults.standard.dictionary(forKey: "lynxce.sessionBots") as? [String: String] ?? [:] }
        set { UserDefaults.standard.set(newValue, forKey: "lynxce.sessionBots") }
    }

    func deletionFailures(for bot: BotProfile) -> [String: String] {
        deletionErrors.filter { $0.value.bot == bot.id }.mapValues { $0.message }
    }

    func deletionQueued(_ session: String, bot: BotProfile) -> Bool {
        pending.interruptedDeletions(bot: bot.id).contains(session)
    }

    func deletionNotice(for bot: BotProfile) -> String? {
        pending.interruptedDeletions(bot: bot.id).isEmpty ? nil : L("chat.deletionQueued")
    }

    func conversations(for bot: BotProfile) async throws -> [ConversationSummary] {
        for session in pending.interruptedDeletions(bot: bot.id) where session.hasPrefix(Self.sessionPrefix) {
            guard !signedOut else { throw CancellationError() }
            try? await deleteHistory(session: session, bot: bot.id)
        }
        let data: Any
        do { data = try await call(.get, "/api/user/web-chat-sessions", query: ["limit": "50"]) }
        catch {
            guard !pending.turns(bot: bot.id).isEmpty else { throw error }
            data = NSNull()
        }
        let items = (data as? [String: Any])?["items"] as? [[String: Any]] ?? []
        let owners = sessionBots
        var rows: [ConversationSummary] = items.compactMap { item in
            guard let id = item["id"] as? String, id.hasPrefix(Self.sessionPrefix), !pending.isDeleted(id) else { return nil }
            let owner = owners[id] ?? LocalBots.chiefId
            guard owner == bot.id else { return nil }
            return ConversationSummary(
                id: id,
                title: (item["title"] as? String).map { $0.components(separatedBy: "\n")[0] } ?? "",
                updatedAt: ISO8601.parse(item["updatedAt"] as? String),
                botId: owner
            )
        }
        for turn in pending.turns(bot: bot.id).reversed() where !rows.contains(where: { $0.id == turn.sessionID }) {
            rows.append(ConversationSummary(id: turn.sessionID, title: turn.title, updatedAt: ISO8601.parse(turn.finishedAt), botId: bot.id))
        }
        return rows.sorted { ($0.updatedAt ?? .distantPast) > ($1.updatedAt ?? .distantPast) }
    }

    func messages(in conversation: ConversationSummary, bot: BotProfile) async throws -> [ChatMessage] {
        let id = conversation.id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? conversation.id
        let atRequest = pending.turns(bot: bot.id, session: conversation.id)
        let data: Any
        do { data = try await call(.get, "/api/user/web-chat-sessions/\(id)") }
        catch {
            guard !atRequest.isEmpty || !pending.turns(bot: bot.id, session: conversation.id).isEmpty else { throw error }
            data = NSNull()
        }
        let items = (data as? [String: Any])?["items"] as? [[String: Any]] ?? []
        var rows: [ChatMessage] = items.compactMap { item in
            guard let role = (item["role"] as? String).flatMap(MessageRole.init(rawValue:)), role != .system else { return nil }
            var message = ChatMessage(role: role, text: Self.stripRole(item["content"] as? String ?? ""))
            message.thinking = item["thinking"] as? String ?? ""
            message.createdAt = ISO8601.parse(item["createdAt"] as? String) ?? .now
            if item["status"] as? String == "failed" { message.status = .failed(L("chat.failed")) }
            return message
        }
        // A write can be acknowledged after this GET reads the server but before it returns.
        let current = pending.turns(bot: bot.id, session: conversation.id)
        let known = Set(current.map(\.id))
        for turn in atRequest where !known.contains(turn.id) { turn.overlay(on: &rows) }
        for turn in current { turn.overlay(on: &rows) }
        return rows.sorted { $0.createdAt < $1.createdAt }
    }

    func pendingSaves(bot: String, session: String) -> [String: HistorySaveError] {
        Dictionary(uniqueKeysWithValues: pending.turns(bot: bot, session: session).map { ($0.id.uuidString, saveFailure($0)) })
    }

    /// Desktop Bot tags the user's first message with a role block; hide it on the phone too.
    static func stripRole(_ text: String) -> String {
        guard let range = text.range(of: "\n\n[Octop Bot role/v1] ", options: .backwards) else { return text }
        return String(text[..<range.lowerBound])
    }

    func deleteConversation(_ conversation: ConversationSummary, bot: BotProfile) async throws {
        try await deleteHistory(session: conversation.id, bot: bot.id)
    }

    private func deletedConversation() -> AsyncThrowingStream<StreamEvent, Error> {
        AsyncThrowingStream { $0.finish(throwing: APIError(kind: .rejected, status: 409, message: L("chat.deletionInProgress"))) }
    }

    private func deleteHistory(session: String, bot: String) async throws {
        guard !signedOut else { throw CancellationError() }
        let id = session.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? session
        chat.stop(session)
        do {
            try await pending.delete(bot: bot, session: session) {
                guard !signedOut else { throw CancellationError() }
                do { _ = try await call(.delete, "/api/user/web-chat-sessions/\(id)") }
                catch let error as APIError where error.status == 404 {
                    // Lynxce already has no copy.
                }
            }
            deletionErrors[session] = nil
        } catch {
            if !(error is CancellationError), !pending.interruptedDeletions(bot: bot).contains(session) {
                deletionErrors[session] = (bot, error.localizedDescription)
            }
            throw error
        }
        sessionBots[session] = nil
    }

    func models() async throws -> [ModelOption] {
        let data = try await call(.get, "/api/models/available")
        let rows = (data as? [[String: Any]])
            ?? ((data as? [String: Any])?["items"] as? [[String: Any]])
            ?? ((data as? [String: Any])?["models"] as? [[String: Any]])
            ?? []
        return rows.compactMap { row in
            guard let id = row["modelId"] as? String else { return nil }
            return ModelOption(id: id, name: row["modelName"] as? String ?? id, supportsImage: row["supportsImage"] as? Bool ?? false)
        }
    }

    // MARK: Chat

    private lazy var chat = CompletionChat(
        stream: { [weak self] turn, body, calls, onEvent in
            guard let self else { throw CancellationError() }
            if let endpoint = turn.endpoint {
                try await CompletionChat.streamEndpoint(endpoint, body, calls: &calls, onEvent: onEvent)
            } else {
                try await streamCompletion(body, calls: &calls, onEvent: onEvent)
            }
        },
        finished: { [weak self, pending] turn, sessionId in
            let receipt = PendingHistory(turn: turn, sessionID: sessionId)
            // Journal first: the account or visible thread may change during the POST.
            // Even if the device is full, still try the server and retain the in-memory retry.
            pending.remember(receipt)
            guard let self else { throw CancellationError() }
            do { try await self.save(receipt) }
            catch { throw self.saveFailure(receipt) }
        }
    )

    func send(
        _ text: String, messageId: String, images: [Data], to bot: BotProfile, conversation: String?,
        history: [ChatMessage], model: String?
    ) -> AsyncThrowingStream<StreamEvent, Error> {
        if let conversation, pending.isDeleted(conversation) { return deletedConversation() }
        let sessionId = conversation ?? Self.sessionPrefix + UUID().uuidString.lowercased()
        // A model the user picked on this phone (their own key, a local server) wins over Lynxce's.
        let endpoint = PhoneModels.shared.endpoint()
        let model = endpoint?.model ?? model
        let tools = DeviceConnectors.shared.offeredSpecs.map(\.openAITool)
        let body = Self.chatBody(
            text: text, images: images, bot: bot, history: history, sessionId: sessionId, model: model, tools: tools
        )
        let turn = CompletionChat.Turn(body: body, user: text, startedAt: Date(), model: model, endpoint: endpoint, botID: bot.id)
        let announce: (() -> Void)? = conversation == nil ? { [weak self] in self?.sessionBots[sessionId] = bot.id } : nil
        return chat.start(turn, sessionId: sessionId, announce: announce)
    }

    func resume(
        _ pause: HitlPause, decisions: [[String: Any]], conversation: String, bot: BotProfile
    ) -> AsyncThrowingStream<StreamEvent, Error> {
        guard !pending.isDeleted(conversation) else { return deletedConversation() }
        return chat.resume(pause, decisions: decisions, conversation: conversation)
    }

    func openPause(in conversation: ConversationSummary) -> HitlPause? { nil }

    /// The model's tool calls answered in order: a result, or the user's refusal.
    static func answering(_ messages: Any?, decisions: [[String: Any]]) -> [[String: Any]] {
        var list = messages as? [[String: Any]] ?? []
        let calls = (list.last?["tool_calls"] as? [[String: Any]]) ?? []
        for (index, call) in calls.enumerated() {
            let decision = index < decisions.count ? decisions[index] : [:]
            let content: String
            if decision["type"] as? String == "respond", let message = decision["message"] as? String {
                content = message
            } else {
                content = DeviceConnectors.json(["error": (decision["message"] as? String) ?? "The user declined."])
            }
            list.append(["role": "tool", "tool_call_id": call["id"] as? String ?? "", "content": content])
        }
        return list
    }

    static func chatBody(
        text: String, images: [Data], bot: BotProfile, history: [ChatMessage], sessionId: String, model: String?,
        tools: [[String: Any]] = [], now: Date = .now, zone: TimeZone = .current
    ) -> [String: Any] {
        var messages: [[String: Any]] = []
        if let prompt = bot.systemPrompt, !prompt.isEmpty {
            messages.append(["role": "system", "content": prompt])
        }
        if !tools.isEmpty {
            // Device tools take local times; the model needs to know "now" to resolve "tomorrow afternoon".
            messages.append(["role": "system", "content": "Now: \(DeviceDates.stamp(now, zone: zone)) (\(zone.identifier))."])
        }
        for message in history.suffix(20) where message.status == .done && !message.text.isEmpty {
            messages.append(["role": message.role.rawValue, "content": message.text])
        }
        if images.isEmpty {
            messages.append(["role": "user", "content": text])
        } else {
            var parts: [[String: Any]] = [["type": "text", "text": text]]
            for image in images {
                parts.append(["type": "image_url", "image_url": ["url": "data:image/jpeg;base64," + image.base64EncodedString()]])
            }
            messages.append(["role": "user", "content": parts])
        }
        var body: [String: Any] = [
            "messages": messages,
            "stream": true,
            "stream_options": ["include_usage": true],
            "sessionId": sessionId,
            "metadata": ["client": "octop-bot-ios", "turnId": UUID().uuidString.lowercased()],
        ]
        if let model { body["model"] = model }
        if !tools.isEmpty {
            body["tools"] = tools
            body["tool_choice"] = "auto"
        }
        return body
    }

    private func streamCompletion(
        _ body: [String: Any], calls: inout ToolCallAccumulator, onEvent: (StreamEvent) -> Void
    ) async throws {
        func open(_ token: String) async throws -> (URLSession.AsyncBytes, HTTPURLResponse) {
            var request = try HTTP.request(Self.url("/api/proxy/v1/chat/completions"), method: .post, headers: Self.headers(token), json: body)
            request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
            request.timeoutInterval = 300
            let (bytes, response): (URLSession.AsyncBytes, URLResponse)
            do {
                (bytes, response) = try await HTTP.session.bytes(for: request, delegate: NoAPIRedirect())
            } catch {
                if Task.isCancelled { throw CancellationError() }
                throw APIError.network
            }
            guard let http = response as? HTTPURLResponse else { throw APIError.network }
            return (bytes, http)
        }
        var (bytes, response) = try await open(grant.accessToken)
        if response.statusCode == 401 {
            (bytes, response) = try await open(try await refreshed().accessToken)
        }
        guard (200..<300).contains(response.statusCode) else {
            var data = Data()
            for try await byte in bytes { data.append(byte); if data.count > 16_384 { break } }
            throw APIError.from(status: response.statusCode, message: HTTP.errorMessage(data), code: HTTP.errorCode(data))
        }
        var completed = false
        for try await event in SSE.events(bytes) {
            if event.data == "[DONE]" { completed = true; break }
            for parsed in try Self.parseChunk(event.data) { onEvent(parsed) }
            calls.add(event.data)
        }
        if !completed && !Task.isCancelled { throw APIError.network }
    }

    /// One OpenAI-style chunk → text / thinking deltas. Error chunks throw.
    static func parseChunk(_ data: String) throws -> [StreamEvent] {
        guard let object = try? JSONSerialization.jsonObject(with: Data(data.utf8)) as? [String: Any] else { return [] }
        if let error = object["error"] {
            let message = (error as? [String: Any])?["message"] as? String ?? error as? String
            let code = (error as? [String: Any])?["code"] as? String
            if APIError.isDailyLimit(code) { throw APIError(kind: .dailyLimit, status: 429, message: message) }
            let type = (error as? [String: Any])?["type"] as? String
            let errorCode = [code, type].contains("insufficient_balance") ? "insufficient_balance" : code
            throw APIError(kind: isCreditError(error) ? .credits : .server, status: isCreditError(error) ? 402 : 500, message: message, code: errorCode)
        }
        guard let choice = (object["choices"] as? [[String: Any]])?.first,
              let delta = choice["delta"] as? [String: Any] else { return [] }
        var events: [StreamEvent] = []
        if let reasoning = (delta["reasoning_content"] ?? delta["reasoning"]) as? String, !reasoning.isEmpty {
            events.append(.thinking(reasoning))
        }
        if let content = delta["content"] as? String, !content.isEmpty {
            events.append(.text(content))
        }
        return events
    }

    /// An OpenAI-style error object that means the wallet is empty.
    static func isCreditError(_ error: Any) -> Bool {
        guard let error = error as? [String: Any] else { return false }
        if (error["code"] as? NSNumber)?.intValue == 402 || (error["status"] as? NSNumber)?.intValue == 402 { return true }
        let tags = [error["code"], error["type"]].compactMap { ($0 as? String)?.lowercased() }
        if tags.contains(where: { $0.contains("credit_limit_reached") }) { return false }
        return tags.contains { $0 == APIError.creditsRequired.lowercased() || $0.contains("insufficient") }
    }

    struct HistorySaveError: LocalizedError {
        var receiptID: String?
        var generationStatus: MessageStatus = .done
        var isPending: @MainActor () -> Bool = { true }
        var canRetry: @MainActor () -> Bool = { true }
        let retry: @MainActor () async throws -> Void
        var errorDescription: String? { L("chat.historySaveFailed") }
    }

    private func saveFailure(_ turn: PendingHistory) -> HistorySaveError {
        HistorySaveError(receiptID: turn.id.uuidString, generationStatus: turn.status, isPending: { [pending] in pending.isPending(turn) }, canRetry: { [pending] in pending.canRetry(turn) }) { [weak self] in
            guard let self else { throw CancellationError() }
            try await self.save(turn)
        }
    }

    private func save(_ turn: PendingHistory) async throws {
        guard !signedOut else { throw CancellationError() }
        let id = turn.sessionID.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? turn.sessionID
        try await pending.write(turn) { [self] in
            guard !signedOut else { throw CancellationError() }
            _ = try await call(.post, "/api/user/web-chat-sessions/\(id)/items", json: turn.body)
        }
    }

    func stop(conversation: String, bot: BotProfile) async {
        chat.stop(conversation)
    }

    // MARK: Voice, push, account

    func transcribe(_ audio: Data) async throws -> String? {
        let lang = Preferences.shared.language.isChinese ? "zh" : "en"
        let data = try await call(.post, "/api/asr/recognize", form: [
            FormPart(name: "langType", value: lang),
            FormPart(name: "file", file: audio, filename: "voice.m4a", mimeType: "audio/mp4"),
        ])
        let body = data as? [String: Any]
        return (body?["text"] as? String) ?? (body?["result"] as? [String])?.first
    }

    func speech(for text: String) async throws -> Data? {
        let data = try await call(.post, "/api/tts/synthesize", json: ["text": String(text.prefix(600)), "format": "mp3"])
        return ((data as? [String: Any])?["audioBase64"] as? String).flatMap { Data(base64Encoded: $0) }
    }

    func registerPush(token: String) async {
        _ = try? await call(.post, "/api/user/push-devices", json: [
            "platform": "ios",
            "token": token,
            "bundleId": Bundle.main.bundleIdentifier ?? "cn.lynxce.octopbot",
            "appVersion": Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0",
            "deviceName": UIDevice.current.model,
        ])
    }

    func unregisterPush(token: String) async {
        _ = try? await call(.delete, "/api/user/push-devices/" + token)
    }

    func wallet() async throws -> Wallet {
        guard let credits = Self.credits(inQuota: try await call(.get, "/api/user/quota")) else {
            throw APIError(kind: .server, status: 502, message: nil)
        }
        return Wallet(credits: credits, accountId: grant.accountId)
    }

    /// What Octop Bot can spend, from `/api/user/quota`: `availableCredits` is the wallet plus the Octop-only
    /// membership and trial credits; older servers only send the wallet in `creditsRemaining`.
    /// (`effectiveCreditsRemaining` can instead be an enterprise member's monthly allowance, so it is not shown.)
    static func credits(inQuota data: Any) -> Double? {
        let quota = data as? [String: Any]
        return ((quota?["availableCredits"] ?? quota?["creditsRemaining"]) as? NSNumber)?.doubleValue
    }

    /// Credits have a cent quantum. Grouped whole numbers, with two decimals only below 1,000 and only
    /// when there is a fraction: 4,454,029.04 → "4,454,029", 12.5 → "12.50", 12 → "12".
    nonisolated static func formatCredits(_ value: Double) -> String {
        let cents = (value * 100).rounded()
        let small = abs(cents) < 100_000 && cents.truncatingRemainder(dividingBy: 100) != 0
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.usesGroupingSeparator = true
        formatter.groupingSeparator = ","
        formatter.minimumFractionDigits = small ? 2 : 0
        formatter.maximumFractionDigits = small ? 2 : 0
        // Large balances drop their cents rather than round up past what the wallet holds.
        formatter.roundingMode = small ? .halfEven : .down
        return formatter.string(from: NSNumber(value: cents / 100)) ?? String(value)
    }

    /// Whole token counts, grouped: 1234567 → "1,234,567".
    static func formatCount(_ value: Int) -> String {
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.usesGroupingSeparator = true
        formatter.groupingSeparator = ","
        return formatter.string(from: NSNumber(value: value)) ?? String(value)
    }

    // MARK: Credit packs (App Store)

    struct CreditPack: Identifiable, Equatable {
        let id: String
        let name: String
        let credits: Double
        let productId: String
    }

    /// Packs sold in this app, and whether Lynxce has App Store purchases switched on for it.
    func creditPacks() async throws -> (packs: [CreditPack], enabled: Bool) {
        Self.creditPacks(from: try await call(.get, "/api/billing/app/recharge-packages", iap: true))
    }

    static func creditPacks(from data: Any) -> (packs: [CreditPack], enabled: Bool) {
        let body = data as? [String: Any] ?? [:]
        let rows = body["packages"] as? [[String: Any]] ?? []
        let packs = rows.compactMap { row -> CreditPack? in
            guard let id = row["id"] as? String, let product = row["appleProductId"] as? String, !product.isEmpty else { return nil }
            return CreditPack(id: id, name: row["name"] as? String ?? "", credits: (row["credits"] as? NSNumber)?.doubleValue ?? 0, productId: product)
        }
        let apple = (body["payment"] as? [String: Any])?["apple"] as? [String: Any]
        return (packs, apple?["enabled"] as? Bool ?? false)
    }

    /// Lynxce ties the purchase to this account through the returned App Store account token.
    func purchaseIntent(packId: String) async throws -> (productId: String, accountToken: UUID) {
        try Self.intent(from: try await call(.post, "/api/billing/apple/purchase-intents", json: ["packageId": packId], iap: true))
    }

    /// Report a StoreKit transaction; Lynxce verifies it with Apple and credits the wallet once.
    func submitTransaction(_ signedTransaction: String) async throws -> CreditReceipt {
        try CreditReceipt(await call(.post, "/api/billing/apple/transactions", json: ["signedTransaction": signedTransaction], iap: true))
    }

    /// App Store rule 5.1.1(v): accounts created in the app can be deleted in the app. Lynxce keeps a
    /// cooling-off period before erasing the account; signing in is refused from now on.
    func requestDeletion() async throws -> Int? {
        let data = try await call(.post, "/api/user/account/deletion-request", json: ["confirm": "注销账号"])
        return ((data as? [String: Any])?["coolingDays"] as? NSNumber)?.intValue
    }

    func signOut() async {
        signedOut = true
        chat.cancelAll()
        Keychain.replace(grant, with: nil, for: Self.grantKey)
        _ = try? await Self.call(.post, "/api/auth/logout", bearer: grant.accessToken, json: [:])
    }
}
