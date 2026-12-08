import AVFoundation

/// The call's audio: microphone → 40 ms PCM16 16 kHz frames, and the Bot's 24 kHz voice → speaker.
///
/// Runs on its own queue and audio threads; callbacks arrive off the main thread. The session mixes with
/// other apps (no CallKit) so a game keeps its sound, and voice processing removes the speaker's echo.
nonisolated final class CallAudio: @unchecked Sendable {
    struct Handlers: Sendable {
        /// One 40 ms uplink frame (zeros while muted).
        var frame: @Sendable (Data) -> Void
        var micLevel: @Sendable (Float) -> Void
        var botLevel: @Sendable (Float) -> Void
        /// True while another app (a phone call, Siri) holds the audio.
        var interrupted: @Sendable (Bool) -> Void
        /// The output changed (speaker, earpiece, a headset); nil when the route has no output.
        var route: @Sendable (CallRoute?) -> Void = { _ in }
    }

    enum Failure: Error { case microphone }

    private let handlers: Handlers
    private let queue = DispatchQueue(label: "cn.lynxce.octopbot.call-audio", qos: .userInteractive)
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let lock = NSLock()
    private var muted = false
    private var speaker = true
    private var running = false
    private var framer = PCMFramer()
    private var resampler: PCMResampler?
    private var observers: [NSObjectProtocol] = []
    /// DEBUG only: a WAV played as the microphone (`-VoiceCallInjectWAV`).
    private let injected: [Int16]?
    private var injectTimer: DispatchSourceTimer?
    private var injectSent = 0
    /// Zeros go up while another app holds the audio, so the server keeps the call.
    private var silenceTimer: DispatchSourceTimer?
    /// Our own cue is sounding: send silence so the Bot doesn't hear it as the user.
    private var quietUntil = DispatchTime(uptimeNanoseconds: 0)

    init(handlers: Handlers, injected: [Int16]? = nil, speaker: Bool = true) {
        self.handlers = handlers
        self.injected = injected
        self.speaker = speaker
    }

    var usesMicrophone: Bool { injected == nil }

    func start() throws {
        try queue.sync {
            try configureSession()
            engine.attach(player)
            if usesMicrophone {
                do {
                    try engine.inputNode.setVoiceProcessingEnabled(true)
                    // Keep a game's sound at full volume while we talk.
                    engine.inputNode.voiceProcessingOtherAudioDuckingConfiguration =
                        AVAudioVoiceProcessingOtherAudioDuckingConfiguration(enableAdvancedDucking: false, duckingLevel: .min)
                } catch {
                    // The simulator and some routes refuse voice processing; the call still works, with echo.
                }
            }
            try startEngine()
            running = true
            if !usesMicrophone { startInjection() }
            handlers.route(CallRoute.current())
        }
        observe()
    }

    func stop() {
        for observer in observers { NotificationCenter.default.removeObserver(observer) }
        observers = []
        queue.sync {
            running = false
            injectTimer?.cancel()
            injectTimer = nil
            silenceTimer?.cancel()
            silenceTimer = nil
            player.stop()
            if usesMicrophone { engine.inputNode.removeTap(onBus: 0) }
            player.removeTap(onBus: 0)
            engine.stop()
        }
        Self.deactivateSession()
    }

    /// Gives the audio back to other apps (off the main thread: deactivating can block).
    static func deactivateSession() {
        DispatchQueue.global().async {
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
    }

    func setMuted(_ value: Bool) {
        lock.withLock { muted = value }
    }

    /// Send silence for `seconds` (a cue is playing through the speaker).
    func holdMicrophone(for seconds: TimeInterval) {
        guard seconds > 0 else { return }
        let until = DispatchTime.now() + seconds
        lock.withLock { if until > quietUntil { quietUntil = until } }
    }

    /// Speaker or earpiece. Headphones and Bluetooth win either way. The voice fades out and back in
    /// around the switch, so it neither pops nor cuts off.
    func setSpeaker(_ on: Bool) {
        queue.async { [self] in
            guard speaker != on else { return }
            speaker = on
            guard running else { return }
            fade(to: 0, over: 0.06)
            try? configureSession()
            fade(to: 1, over: 0.12)
            handlers.route(CallRoute.current())
        }
    }

    /// The route as it is now (for the first draw).
    func reportRoute() {
        queue.async { [self] in handlers.route(CallRoute.current()) }
    }

    /// Back from the background after an interruption ended while we could not take the audio back.
    func resumeIfNeeded() {
        queue.async { [self] in
            guard running, !engine.isRunning || silenceTimer != nil else { return }
            restartOnQueue()
        }
    }

    /// One downlink chunk (PCM16LE 24 kHz), played after the ones already queued.
    func play(_ pcm: Data) {
        guard let buffer = CallPCM.playbackBuffer(pcm) else { return }
        queue.async { [self] in
            guard running, engine.isRunning else { return }
            player.scheduleBuffer(buffer)
            if !player.isPlaying { player.play() }
        }
    }

    /// Drop everything queued (the user cut in), with a 30 ms fade instead of a click.
    func flush() {
        queue.async { [self] in
            guard running else { return }
            if player.isPlaying { fade(to: 0, over: 0.03) }
            player.stop()
            if engine.isRunning { player.play() }
            engine.mainMixerNode.outputVolume = 1
            handlers.botLevel(0)
        }
    }

    /// Ramp the output volume. Called on `queue`; the steps are short enough to block it.
    private func fade(to target: Float, over seconds: TimeInterval) {
        guard engine.isRunning else {
            engine.mainMixerNode.outputVolume = target
            return
        }
        let mixer = engine.mainMixerNode
        let start = mixer.outputVolume
        let steps = 6
        for step in 1...steps {
            mixer.outputVolume = start + (target - start) * Float(step) / Float(steps)
            usleep(useconds_t(seconds / Double(steps) * 1_000_000))
        }
    }

    // MARK: Engine

    private func configureSession() throws {
        try Self.configureSession(speaker: speaker)
    }

    /// The call's session: play and record, mixed with other apps. Dialing sets it up too (CallCuePlayer).
    static func configureSession(speaker: Bool) throws {
        let session = AVAudioSession.sharedInstance()
        var options: AVAudioSession.CategoryOptions = [.mixWithOthers, .allowBluetoothHFP]
        if speaker { options.insert(.defaultToSpeaker) }
        // `voiceChat` keeps voice processing (echo cancellation) on in both speaker and earpiece.
        try session.setCategory(.playAndRecord, mode: .voiceChat, options: options)
        try? session.setPreferredSampleRate(48_000)
        try? session.setPreferredIOBufferDuration(0.02)
        // Cue sounds and haptics are muted while recording unless allowed.
        try? session.setAllowHapticsAndSystemSoundsDuringRecording(true)
        try session.setActive(true)
        // A headset that is plugged in wins over the speaker.
        try? session.overrideOutputAudioPort(speaker && !CallRoute.hasExternalOutput(session) ? .speaker : .none)
    }

    /// (Re)build the graph for the current route and start. Called on `queue`.
    private func startEngine() throws {
        engine.connect(player, to: engine.mainMixerNode, format: CallPCM.playbackFormat)
        player.removeTap(onBus: 0)
        player.installTap(onBus: 0, bufferSize: 1024, format: CallPCM.playbackFormat) { [handlers] buffer, _ in
            handlers.botLevel(CallPCM.level(buffer))
        }
        if usesMicrophone {
            let input = engine.inputNode
            input.removeTap(onBus: 0)
            let format = input.outputFormat(forBus: 0)
            guard format.sampleRate > 0, format.channelCount > 0, let resampler = PCMResampler(from: format) else {
                throw Failure.microphone
            }
            self.resampler = resampler
            lock.withLock { framer.reset() }
            input.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
                self?.captured(buffer)
            }
        }
        engine.prepare()
        try engine.start()
        player.play()
    }

    private func captured(_ buffer: AVAudioPCMBuffer) {
        guard let resampler else { return }
        let samples = resampler.convert(buffer)
        let (frames, silent) = lock.withLock { (framer.push(samples), muted || DispatchTime.now() < quietUntil) }
        for frame in frames { send(frame, silent: silent) }
    }

    private func send(_ frame: [Int16], silent: Bool) {
        if silent {
            handlers.micLevel(0)
            handlers.frame(Data(count: frame.count * 2))
        } else {
            handlers.micLevel(CallPCM.level(frame))
            handlers.frame(CallPCM.data(frame[...]))
        }
    }

    private func restart() {
        queue.async { [self] in
            guard running else { return }
            restartOnQueue()
        }
    }

    private func restartOnQueue() {
        engine.stop()
        do {
            try configureSession()
            engine.mainMixerNode.outputVolume = 0
            try startEngine()
            fade(to: 1, over: 0.12)
            stopSilence()
            handlers.interrupted(false)
        } catch {
            startSilence()
            handlers.interrupted(true)
        }
        handlers.route(CallRoute.current())
    }

    /// While the microphone is gone (a phone call, an alarm), keep the uplink's steady stream of zeros.
    private func startSilence() {
        guard silenceTimer == nil, usesMicrophone else { return }
        let timer = DispatchSource.makeTimerSource(queue: queue)
        let frame = Data(count: CallPCM.frameSamples * 2)
        timer.schedule(deadline: .now(), repeating: .milliseconds(40), leeway: .milliseconds(5))
        timer.setEventHandler { [handlers] in
            handlers.micLevel(0)
            handlers.frame(frame)
        }
        silenceTimer = timer
        timer.resume()
    }

    private func stopSilence() {
        silenceTimer?.cancel()
        silenceTimer = nil
    }

    private func observe() {
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: nil) { [weak self] note in
            guard let self, let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt,
                  let type = AVAudioSession.InterruptionType(rawValue: raw) else { return }
            if type == .began {
                queue.async {
                    guard self.running else { return }
                    self.player.stop()
                    self.startSilence()
                }
                handlers.botLevel(0)
                handlers.interrupted(true)
            } else {
                // Resume even without `.shouldResume`: the call is still live on the server.
                restart()
            }
        })
        // Headphones, Bluetooth or the speaker changed: the engine stops and its formats may change.
        observers.append(center.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil) { [weak self] _ in
            self?.restart()
        })
        observers.append(center.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: nil) { [weak self] _ in
            self?.restart()
        })
        observers.append(center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: nil) { [weak self] note in
            guard let self else { return }
            let reason = (note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt).flatMap(AVAudioSession.RouteChangeReason.init(rawValue:))
            queue.async { [self] in
                guard self.running else { return }
                // Headphones unplugged: back to the user's choice (speaker or earpiece), not whatever iOS picks.
                if reason == .oldDeviceUnavailable || reason == .newDeviceAvailable {
                    try? AVAudioSession.sharedInstance().overrideOutputAudioPort(
                        self.speaker && !CallRoute.hasExternalOutput() ? .speaker : .none
                    )
                }
                if !self.engine.isRunning { self.restartOnQueue() }
                self.handlers.route(CallRoute.current())
            }
        })
    }

    // MARK: DEBUG injection

    /// Send the injected samples at real-time pace, then silence.
    private func startInjection() {
        guard let injected else { return }
        let timer = DispatchSource.makeTimerSource(queue: queue)
        let started = DispatchTime.now()
        injectSent = 0
        let frame = CallPCM.frameSamples
        timer.schedule(deadline: .now(), repeating: .milliseconds(20), leeway: .milliseconds(2))
        timer.setEventHandler { [weak self] in
            guard let self else { return }
            let elapsed = Double(DispatchTime.now().uptimeNanoseconds - started.uptimeNanoseconds) / 1e9
            let due = Int(elapsed * CallPCM.inputRate) / frame
            let silent = lock.withLock { muted || DispatchTime.now() < quietUntil }
            while injectSent < due {
                let start = injectSent * frame
                let chunk: [Int16] = start < injected.count
                    ? Array(injected[start..<min(start + frame, injected.count)]) + Array(repeating: 0, count: max(0, start + frame - injected.count))
                    : Array(repeating: 0, count: frame)
                send(chunk, silent: silent)
                injectSent += 1
            }
        }
        injectTimer = timer
        timer.resume()
    }

    /// Any audio file → PCM16 mono 16 kHz (for `-VoiceCallInjectWAV`).
    static func loadInjection(_ url: URL) -> [Int16]? {
        guard let file = try? AVAudioFile(forReading: url),
              let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length)),
              (try? file.read(into: buffer)) != nil,
              let resampler = PCMResampler(from: file.processingFormat) else { return nil }
        return resampler.convert(buffer)
    }
}
