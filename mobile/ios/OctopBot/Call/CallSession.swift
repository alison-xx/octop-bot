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

    nonisolated enum Phase: Equatable, Sendable { case connecting, live, reconnecting, ended }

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
    /// `lynxce` or `own_key`.
    private(set) var mode: String?
    let server: ServerBackend

    private(set) var phase: Phase = .connecting
    private(set) var state: CallState = .listening
    private(set) var startedAt: Date?
    private(set) var ending: Ending?
    private(set) var captions: [Caption] = []
    private(set) var micLevel: Float = 0
    private(set) var botLevel: Float = 0
    private(set) var poorNetwork = false
    private(set) var network: CallNetwork = .good
    /// Where the Bot's voice comes out now.
    private(set) var route: CallRoute?
    /// Bumped on every tap-to-interrupt, so the screen can react at once.
    private(set) var interruptCount = 0
    /// The server is re-opening the model connection (voice change, upstream drop).
    private(set) var upstreamReconnecting = false
    private(set) var audioInterrupted = false
    private(set) var notice: Notice?
    private(set) var voice: String?
    private(set) var threadId: String?
    private(set) var showHeadphoneTip = false
    /// The Bot task this call started; a finished one folds away after a few seconds.
    private(set) var task: CallTask?
    /// A chip button was tapped; its buttons wait for the server's next `task` frame.
    private(set) var taskAnswered = false
    /// The Bot is running a task for this call ("执行中" on the floating window).
    var working: Bool { task?.isActive ?? false }
    var muted = false {
        didSet {
            guard muted != oldValue else { return }
            audio?.setMuted(muted)
            cue(muted ? .muteOn : .muteOff)
            updateActivity()
        }
    }
    /// Speaker or earpiece; the last choice becomes the default for the next call.
    var speakerOn = CallOutputDefault.speaker {
        didSet {
            guard speakerOn != oldValue else { return }
            CallOutputDefault.speaker = speakerOn
            audio?.setSpeaker(speakerOn)
        }
    }

    private var callId: String?
    private var resumeToken: String?
    private var socket: URLSessionWebSocketTask?
    private var audio: CallAudio?
    private var receiver: Task<Void, Never>?
    private var pinger: Task<Void, Never>?
    private var reconnector: Task<Void, Never>?
    private var hangupTimeout: Task<Void, Never>?
    private var taskFold: Task<Void, Never>?
    private var lastPong = Date()
    /// Pings sent on this socket since the last pong.
    private var unansweredPings = 0
    private var lastRTT: TimeInterval?
    /// Dialing set up the audio session; whoever ends the call gives it back.
    private var dialed = false
    private var activeObserver: NSObjectProtocol?
    private var droppedAt: Date?
    private var attempt = 0
    private var hangingUp = false
    private var activity: Activity<CallActivityAttributes>?

    init(bot: BotProfile, server: ServerBackend, thread: String?, settings: CallSettings?) {
        self.bot = bot
        self.server = server
        threadId = thread
        voice = settings?.voice
        mode = settings?.mode
    }

    /// Plays a cue (never over the Bot) and keeps the microphone quiet while it sounds.
    private func cue(_ cue: CallCue) {
        let length = CallCuePlayer.shared.play(cue, botSpeaking: phase == .live && state == .botSpeaking)
        audio?.holdMicrophone(for: length > 0 ? length + 0.15 : 0)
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
        if phase == .ended { return L("call.ended") }
        if phase == .reconnecting || upstreamReconnecting { return L("call.reconnecting") }
        if audioInterrupted { return L("call.paused") }
        if muted && state != .botSpeaking && state != .thinking { return L("call.state.muted") }
        switch state {
        case .listening: return L("call.state.listening")
        case .userSpeaking: return L("call.state.hearing")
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
        guard ending == nil else { return }
        dialed = true
        CallCuePlayer.shared.startDialing(speaker: speakerOn)
        await Self.endStaleActivities()
        // Hung up while the old activities were ending.
        guard ending == nil else { return }
        connect()
    }

    /// The user hung up (button, Live Activity). The server answers `ended`; give it a moment.
    func hangUp() {
        guard ending == nil else { return }
        Haptics.tap()
        guard phase == .live, let socket else {
            // The old socket is gone: tell the server on a short resumed one, or it keeps the call (and bills)
            // through its 30 s resume window.
            if phase == .reconnecting { sendHangupOnResume() }
            finish(reason: "hangup")
            return
        }
        hangingUp = true
        socket.send(.string(CallFrame.encode(["type": "hangup"]))) { _ in }
        // Holds the session (strongly) until it has finished, even when no screen shows it any more.
        hangupTimeout = Task { [self] in
            try? await Task.sleep(for: .seconds(2))
            guard !Task.isCancelled else { return }
            finish(reason: "hangup")
        }
    }

    /// Best effort, a few seconds at most: resume the dropped call only to hang it up.
    private func sendHangupOnResume() {
        guard let callId, let resumeToken else { return }
        let url = server.callSocketURL(agent: bot.id, thread: threadId, voice: nil, resume: (call: callId, token: resumeToken))
        let task = HTTP.session.webSocketTask(with: url)
        task.resume()
        task.send(.string(CallFrame.encode(["type": "hangup"]))) { _ in }
        Task {
            try? await Task.sleep(for: .seconds(3))
            task.cancel(with: .normalClosure, reason: nil)
        }
    }

    /// Tap on the character: stop the Bot now.
    func interrupt() {
        guard phase == .live else { return }
        send(["type": "interrupt"])
        audio?.flush()
        botLevel = 0
        interruptCount += 1
        if state == .botSpeaking { state = .listening }
        CallCuePlayer.fire(.rigid)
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
        unansweredPings = 0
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
                // A half-open connection never answers: drop it (no close frame, so the server keeps the
                // call) and resume like after any other drop.
                if self.unansweredPings >= Self.pingsBeforeResume {
                    task.cancel()
                    return
                }
                self.unansweredPings += 1
                self.send(["type": "ping", "t": Date().timeIntervalSince1970 * 1000])
                self.updateNetwork()
            }
        }
    }

    /// Pings in a row without a pong (one every 2 s) before the socket counts as dropped.
    static let pingsBeforeResume = 4

    private func updateNetwork() {
        let quality = CallNetwork.quality(rtt: lastRTT, sincePong: Date().timeIntervalSince(lastPong))
        if quality != network { network = quality }
        if poorNetwork != (quality == .poor) { poorNetwork = quality == .poor }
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
            if let mode = ready.mode { self.mode = mode }
            let wasReconnecting = phase == .reconnecting
            startedAt = Date().addingTimeInterval(-ready.elapsed)
            phase = .live
            droppedAt = nil
            attempt = 0
            poorNetwork = false
            network = .good
            lastRTT = nil
            lastPong = Date()
            unansweredPings = 0
            if first { connected() } else if wasReconnecting { cue(.reconnected) }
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
                cue(.warning)
            case "time_limit":
                notice = .timeLimit(seconds: value ?? 300)
                cue(.warning)
            case "reconnecting":
                if !upstreamReconnecting { cue(.reconnecting) }
                upstreamReconnecting = true
            case "reconnected":
                if upstreamReconnecting { cue(.reconnected) }
                upstreamReconnecting = false
            default:
                break
            }
            updateActivity()
        case .task(let task):
            showTask(task)
        case .error(let code, let message):
            finish(reason: "error", code: code, message: message)
        case .ended(let reason, let seconds, let thread):
            if let thread { threadId = thread }
            finish(reason: reason, seconds: seconds, code: Self.endCode(reason))
        case .pong(let sent):
            lastPong = Date()
            unansweredPings = 0
            lastRTT = max(0, Date().timeIntervalSince1970 * 1000 - sent) / 1000
            updateNetwork()
        case .unknown:
            break
        }
    }

    /// How long a finished task stays on screen.
    static let taskFoldDelay: Duration = .seconds(6)

    private func showTask(_ next: CallTask) {
        let changed = task?.id != next.id || task?.status != next.status
        task = next
        taskAnswered = false
        taskFold?.cancel()
        if changed && next.status == .confirm { Haptics.tap() }
        updateActivity()
        guard !next.isActive else { return }
        taskFold = Task { [weak self] in
            try? await Task.sleep(for: Self.taskFoldDelay)
            guard !Task.isCancelled, let self, self.task == next else { return }
            self.task = nil
        }
    }

    /// The task chip's 取消 button.
    func cancelTask() {
        guard task?.isActive == true, !taskAnswered else { return }
        Haptics.tap()
        taskAnswered = true
        send(["type": "task.cancel"])
    }

    /// The task chip's 同意 / 拒绝 buttons (the user can also answer out loud).
    func confirmTask(_ approve: Bool) {
        guard task?.status == .confirm, !taskAnswered else { return }
        Haptics.tap()
        taskAnswered = true
        send(["type": "task.confirm", "approve": approve])
    }

    /// Enough to scroll back through a long call.
    static let captionLimit = 60

    func upsertCaption(_ caption: Caption) {
        guard !caption.text.isEmpty else { return }
        if let index = captions.firstIndex(where: { $0.id == caption.id }) {
            captions[index] = caption
        } else {
            captions.append(caption)
            if captions.count > Self.captionLimit { captions.removeFirst(captions.count - Self.captionLimit) }
        }
    }

    /// Why the server hung up, when it wasn't us: shown on the end panel instead of closing it. An `error`
    /// with its own `error` frame has ended the call already; one without is a newer call taking over.
    nonisolated static func endCode(_ reason: String) -> String? {
        switch reason {
        case "balance": "INSUFFICIENT_CREDITS"
        case "time_limit": "VOICE_CALL_TIME_LIMIT"
        case "error": "VOICE_CALL_REPLACED"
        default: nil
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
        if phase != .reconnecting { cue(.reconnecting) }
        phase = .reconnecting
        network = .poor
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
        upstreamReconnecting = false
        CallCuePlayer.shared.stopDialing()
        hangupTimeout?.cancel()
        taskFold?.cancel()
        task = nil
        reconnector?.cancel()
        pinger?.cancel()
        receiver?.cancel()
        socket?.cancel(with: .normalClosure, reason: nil)
        socket = nil
        if let audio {
            audio.stop()
        } else if dialed {
            // Ended before the call's audio started: dialing had set up the session.
            CallAudio.deactivateSession()
        }
        audio = nil
        micLevel = 0
        botLevel = 0
        route = nil
        UIDevice.current.isProximityMonitoringEnabled = false
        if let activeObserver { NotificationCenter.default.removeObserver(activeObserver) }
        activeObserver = nil
        endActivity()
        if Self.current === self { Self.current = nil }
        // A failure plays `failed`; a hang-up (or the server ending it normally) plays `ended`.
        let failed = code != nil && reason != "hangup"
        cue(failed ? .failed : .ended)
        AccessibilityNotification.Announcement(failed ? L("call.failed") : L("call.ended")).post()
    }

    // MARK: Audio

    private func connected() {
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
            interrupted: { [weak self] on in Self.onMain { self?.setInterrupted(on) } },
            route: { [weak self] route in Self.onMain { self?.setRoute(route) } }
        )
        let audio = CallAudio(handlers: handlers, injected: Self.injectedAudio, speaker: speakerOn)
        do {
            try audio.start()
            audio.setMuted(muted)
            self.audio = audio
        } catch {
            // Tear down what start() got going and give the session back.
            audio.stop()
            finish(reason: "error", code: "MIC_UNAVAILABLE", message: L("voice.micUnavailable"))
            return
        }
        // Only now: the dialing session kept the app running in the background until the call's audio took over.
        CallCuePlayer.shared.stopDialing()
        cue(.connected)
        AccessibilityNotification.Announcement(L("call.connected")).post()
        // An interruption that ended while the app was in the background resumes when it comes back.
        activeObserver = NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.audio?.resumeIfNeeded() }
        }
        startActivity()
    }

    private func setInterrupted(_ on: Bool) {
        guard audioInterrupted != on else { return }
        audioInterrupted = on
        if on {
            botLevel = 0
            micLevel = 0
        }
        updateActivity()
    }

    /// The earpiece turns the screen off at the ear; any other output keeps it on.
    private func setRoute(_ route: CallRoute?) {
        guard phase != .ended else { return }
        if self.route != route { self.route = route }
        UIDevice.current.isProximityMonitoringEnabled = route?.kind == .receiver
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
