import ActivityKit
import AVFoundation
import Observation
import SwiftUI
import UIKit

/// One voice call with a server Bot (mobile/PROTOCOL.md → "V. Voice calls"): the socket, the audio, the
/// captions, reconnecting, and the Live Activity.
@Observable
final class CallSession: Identifiable {
    /// The call in progress, for the Live Activity's hang-up button.
    static weak var current: CallSession?

    enum Phase: Equatable { case connecting, live, reconnecting, ended }

    struct Ending: Equatable {
        var reason: String
        var seconds: TimeInterval
        var threadId: String?
        /// A fatal error code (`INSUFFICIENT_CREDITS`, `NETWORK_ERROR`, …); nil after a normal hang-up.
        var code: String?
        var message: String?
    }

    struct Caption: Identifiable, Equatable {
        var id: String
        var speaker: CallFrame.Speaker
        var text: String
        var final: Bool
    }

    enum Notice: Equatable { case lowBalance(minutes: Int), timeLimit(seconds: Int) }

    let id = UUID()
    let bot: BotProfile
    let creditsPerMinute: Double?
    private let server: ServerBackend

    private(set) var phase: Phase = .connecting
    private(set) var state: CallState = .listening
    private(set) var startedAt: Date?
    private(set) var ending: Ending?
    private(set) var captions: [Caption] = []
    private(set) var micLevel: Float = 0
    private(set) var botLevel: Float = 0
    private(set) var poorNetwork = false
    /// The server is re-opening the model connection (voice change, upstream drop).
    private(set) var upstreamReconnecting = false
    private(set) var audioInterrupted = false
    private(set) var notice: Notice?
    private(set) var voice: String?
    private(set) var threadId: String?
    private(set) var showHeadphoneTip = false
    var muted = false {
        didSet {
            audio?.setMuted(muted)
            updateActivity()
        }
    }
    var speakerOn = true {
        didSet { audio?.setSpeaker(speakerOn) }
    }

    private var callId: String?
    private var resumeToken: String?
    private var socket: URLSessionWebSocketTask?
    private var audio: CallAudio?
    private var receiver: Task<Void, Never>?
    private var pinger: Task<Void, Never>?
    private var reconnector: Task<Void, Never>?
    private var hangupTimeout: Task<Void, Never>?
    private var lastPong = Date()
    private var droppedAt: Date?
    private var attempt = 0
    private var hangingUp = false
    private var activity: Activity<CallActivityAttributes>?

    init(bot: BotProfile, server: ServerBackend, thread: String?, settings: CallSettings?) {
        self.bot = bot
        self.server = server
        threadId = thread
        voice = settings?.voice
        creditsPerMinute = settings?.creditsPerMinute
    }

    var motion: BotMotion {
        switch phase {
        case .connecting, .reconnecting: return .waiting
        case .ended: return .idle
        case .live:
            switch state {
            case .listening, .userSpeaking: return .searching
            case .thinking: return .thinking
            case .botSpeaking: return .working
            }
        }
    }

    /// The ring follows whoever is talking.
    var level: Float { state == .botSpeaking ? botLevel : micLevel }

    var statusText: String {
        if phase == .connecting { return L("call.connecting") }
        if phase == .reconnecting || upstreamReconnecting { return L("call.reconnecting") }
        if phase == .ended { return L("call.ended") }
        switch state {
        case .listening, .userSpeaking: return L("call.state.listening")
        case .thinking: return L("call.state.thinking")
        case .botSpeaking: return L("call.state.speaking")
        }
    }

    // MARK: Lifecycle

    func start() async {
        guard phase == .connecting, socket == nil, ending == nil else { return }
        Self.current = self
        Speaker.shared.stop()
        if Self.injectedAudio == nil, await !AVAudioApplication.requestRecordPermission() {
            finish(reason: "error", code: "MIC_DENIED", message: L("voice.micDenied"))
            return
        }
        await Self.endStaleActivities()
        connect()
    }

    /// The user hung up (button, Live Activity). The server answers `ended`; give it a moment.
    func hangUp() {
        guard ending == nil else { return }
        Haptics.tap()
        guard phase == .live, let socket else {
            finish(reason: "hangup")
            return
        }
        hangingUp = true
        socket.send(.string(CallFrame.encode(["type": "hangup"]))) { _ in }
        hangupTimeout = Task { [weak self] in
            try? await Task.sleep(for: .seconds(2))
            guard !Task.isCancelled else { return }
            self?.finish(reason: "hangup")
        }
    }

    /// Tap on the character: stop the Bot now.
    func interrupt() {
        guard phase == .live else { return }
        send(["type": "interrupt"])
        audio?.flush()
        botLevel = 0
        Haptics.tap()
    }

    func changeVoice(_ id: String) {
        guard phase == .live, id != voice else { return }
        voice = id
        send(["type": "voice", "voice": id])
    }

    // MARK: Socket

    private func connect() {
        let resume = callId.flatMap { call in resumeToken.map { (call: call, token: $0) } }
        let url = server.callSocketURL(agent: bot.id, thread: threadId, voice: resume == nil ? voice : nil, resume: resume)
        let task = HTTP.session.webSocketTask(with: url)
        task.maximumMessageSize = 4 << 20
        socket = task
        task.resume()
        lastPong = Date()
        receiver = Task { [weak self] in
            do {
                while !Task.isCancelled {
                    let message = try await task.receive()
                    guard let self, self.socket === task else { return }
                    self.handle(message)
                }
            } catch {
                guard let self, self.socket === task else { return }
                self.dropped(task)
            }
        }
        startPinging(task)
    }

    private func startPinging(_ task: URLSessionWebSocketTask) {
        pinger?.cancel()
        pinger = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(2))
                guard let self, !Task.isCancelled, self.socket === task else { return }
                guard self.phase == .live else { continue }
                self.send(["type": "ping", "t": Date().timeIntervalSince1970 * 1000])
                if Date().timeIntervalSince(self.lastPong) > 3 { self.poorNetwork = true }
            }
        }
    }

    private func send(_ object: [String: Any]) {
        socket?.send(.string(CallFrame.encode(object))) { _ in }
    }

    private func sendAudio(_ frame: Data) {
        guard phase == .live, !hangingUp, let socket else { return }
        socket.send(.data(frame)) { _ in }
    }

    private func handle(_ message: URLSessionWebSocketTask.Message) {
        switch message {
        case .data(let pcm):
            if phase == .live && !hangingUp { audio?.play(pcm) }
        case .string(let text):
            if let frame = CallFrame.parse(text) { apply(frame) }
        @unknown default:
            break
        }
    }

    func apply(_ frame: CallFrame) {
        switch frame {
        case .ready(let ready):
            let first = startedAt == nil
            callId = ready.callId
            resumeToken = ready.resume
            if let voice = ready.voice { self.voice = voice }
            if let thread = ready.threadId { threadId = thread }
            startedAt = Date().addingTimeInterval(-ready.elapsed)
            phase = .live
            droppedAt = nil
            attempt = 0
            poorNetwork = false
            lastPong = Date()
            if first { connected() }
            updateActivity()
        case .state(let state):
            self.state = state
            if state == .userSpeaking { audio?.flush() }
            updateActivity()
        case .interrupted:
            audio?.flush()
            botLevel = 0
        case .transcript(let speaker, let id, let text, let final):
            upsertCaption(Caption(id: id, speaker: speaker, text: text, final: final))
        case .notice(let code, let value):
            switch code {
            case "low_balance":
                notice = .lowBalance(minutes: value ?? 2)
                Haptics.error()
            case "time_limit":
                notice = .timeLimit(seconds: value ?? 300)
            case "reconnecting":
                upstreamReconnecting = true
            case "reconnected":
                upstreamReconnecting = false
            default:
                break
            }
            updateActivity()
        case .error(let code, let message):
            finish(reason: "error", code: code, message: message)
        case .ended(let reason, let seconds, let thread):
            if let thread { threadId = thread }
            finish(reason: reason, seconds: seconds)
        case .pong(let sent):
            lastPong = Date()
            let rtt = Date().timeIntervalSince1970 * 1000 - sent
            poorNetwork = rtt > 800
        case .unknown:
            break
        }
    }

    func upsertCaption(_ caption: Caption) {
        guard !caption.text.isEmpty else { return }
        if let index = captions.firstIndex(where: { $0.id == caption.id }) {
            captions[index] = caption
        } else {
            captions.append(caption)
            if captions.count > 6 { captions.removeFirst(captions.count - 6) }
        }
    }

    /// The socket closed without `ended`: try to resume within the server's 30 s window.
    private func dropped(_ task: URLSessionWebSocketTask) {
        guard ending == nil else { return }
        pinger?.cancel()
        let code = task.closeCode.rawValue
        if hangingUp {
            finish(reason: "hangup")
            return
        }
        switch code {
        case 4404:
            finish(reason: "timeout")
            return
        case 4001, 4003:
            finish(reason: "error", code: code == 4001 ? "UNAUTHORIZED" : "AGENT_NOT_FOUND")
            return
        default:
            break
        }
        // No call yet: there is nothing to resume.
        guard callId != nil else {
            finish(reason: "error", code: "NETWORK_ERROR")
            return
        }
        let since = droppedAt ?? Date()
        droppedAt = since
        phase = .reconnecting
        audio?.flush()
        updateActivity()
        let delay = CallURL.backoff(attempt: attempt)
        attempt += 1
        reconnector?.cancel()
        reconnector = Task { [weak self] in
            try? await Task.sleep(for: .seconds(delay))
            guard let self, !Task.isCancelled, self.ending == nil else { return }
            if Date().timeIntervalSince(since) > 30 {
                self.finish(reason: "error", code: "NETWORK_ERROR")
            } else {
                self.connect()
            }
        }
    }

    private func finish(reason: String, seconds: TimeInterval? = nil, code: String? = nil, message: String? = nil) {
        guard ending == nil else { return }
        let duration = seconds ?? startedAt.map { Date().timeIntervalSince($0) } ?? 0
        ending = Ending(reason: reason, seconds: duration, threadId: threadId, code: code, message: message)
        phase = .ended
        hangupTimeout?.cancel()
        reconnector?.cancel()
        pinger?.cancel()
        receiver?.cancel()
        socket?.cancel(with: .normalClosure, reason: nil)
        socket = nil
        audio?.stop()
        audio = nil
        micLevel = 0
        botLevel = 0
        endActivity()
        if Self.current === self { Self.current = nil }
        code == nil ? Haptics.success() : Haptics.error()
    }

    // MARK: Audio

    private func connected() {
        Haptics.success()
        if !UserDefaults.standard.bool(forKey: "call.headphoneTipShown") {
            UserDefaults.standard.set(true, forKey: "call.headphoneTipShown")
            showHeadphoneTip = true
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(6))
                self?.showHeadphoneTip = false
            }
        }
        let handlers = CallAudio.Handlers(
            frame: { [weak self] frame in Self.onMain { self?.sendAudio(frame) } },
            micLevel: { [weak self] level in Self.onMain { self?.setLevel(mic: level) } },
            botLevel: { [weak self] level in Self.onMain { self?.setLevel(bot: level) } },
            interrupted: { [weak self] on in Self.onMain { self?.audioInterrupted = on } }
        )
        let audio = CallAudio(handlers: handlers, injected: Self.injectedAudio)
        do {
            try audio.start()
            audio.setMuted(muted)
            self.audio = audio
        } catch {
            finish(reason: "error", code: "MIC_UNAVAILABLE", message: L("voice.micUnavailable"))
            return
        }
        startActivity()
    }

    private func setLevel(mic: Float? = nil, bot: Float? = nil) {
        // Steps of 0.05 are plenty for the ring and keep redraws down.
        if let mic, (mic * 20).rounded() / 20 != micLevel { micLevel = (mic * 20).rounded() / 20 }
        if let bot, (bot * 20).rounded() / 20 != botLevel { botLevel = (bot * 20).rounded() / 20 }
    }

    /// In order, on the main thread (25 frames a second).
    private nonisolated static func onMain(_ work: @escaping @MainActor @Sendable () -> Void) {
        DispatchQueue.main.async { MainActor.assumeIsolated(work) }
    }

    /// DEBUG: `-VoiceCallInjectWAV <path or file in Documents>` replaces the microphone (simulator tests).
    static let injectedAudio: [Int16]? = {
        #if DEBUG
        guard let name = UserDefaults.standard.string(forKey: "VoiceCallInjectWAV"), !name.isEmpty else { return nil }
        let url = name.hasPrefix("/") ? URL(filePath: name) : URL.documentsDirectory.appending(path: name)
        return CallAudio.loadInjection(url)
        #else
        return nil
        #endif
    }()

    // MARK: Live Activity

    private func startActivity() {
        guard activity == nil, ActivityAuthorizationInfo().areActivitiesEnabled, let startedAt else { return }
        let attributes = CallActivityAttributes(botName: bot.name, accentHex: Self.hex(bot.accent), hangUpLabel: L("call.hangUp"))
        let state = CallActivityAttributes.ContentState(startedAt: startedAt, status: statusText, muted: muted)
        activity = try? Activity.request(attributes: attributes, content: .init(state: state, staleDate: nil), pushType: nil)
    }

    private func updateActivity() {
        guard let activity, let startedAt, phase != .ended else { return }
        let state = CallActivityAttributes.ContentState(startedAt: startedAt, status: statusText, muted: muted)
        guard activity.content.state != state else { return }
        // ActivityKit's `Activity` is not Sendable; updates are safe from any thread.
        nonisolated(unsafe) let live = activity
        Task { await live.update(.init(state: state, staleDate: nil)) }
    }

    private func endActivity() {
        guard let activity else { return }
        self.activity = nil
        nonisolated(unsafe) let live = activity
        Task { await live.end(nil, dismissalPolicy: .immediate) }
    }

    /// A call cut short by a crash or a forced quit leaves its activity behind.
    static func endStaleActivities() async {
        for activity in Activity<CallActivityAttributes>.activities where CallSession.current?.activity?.id != activity.id {
            nonisolated(unsafe) let stale = activity
            await stale.end(nil, dismissalPolicy: .immediate)
        }
    }

    private static func hex(_ color: Color) -> String {
        var red: CGFloat = 0, green: CGFloat = 0, blue: CGFloat = 0, alpha: CGFloat = 0
        UIColor(color).resolvedColor(with: UITraitCollection(userInterfaceStyle: .dark)).getRed(&red, green: &green, blue: &blue, alpha: &alpha)
        return String(format: "#%02X%02X%02X", Int(red * 255), Int(green * 255), Int(blue * 255))
    }
}
