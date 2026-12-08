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

    init(handlers: Handlers, injected: [Int16]? = nil) {
        self.handlers = handlers
        self.injected = injected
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
            player.stop()
            if usesMicrophone { engine.inputNode.removeTap(onBus: 0) }
            player.removeTap(onBus: 0)
            engine.stop()
        }
        DispatchQueue.global().async {
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
    }

    func setMuted(_ value: Bool) {
        lock.withLock { muted = value }
    }

    /// Speaker or earpiece. Headphones and Bluetooth win either way.
    func setSpeaker(_ on: Bool) {
        queue.async { [self] in
            speaker = on
            try? configureSession()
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

    /// Drop everything queued (the user cut in).
    func flush() {
        queue.async { [self] in
            guard running else { return }
            player.stop()
            if engine.isRunning { player.play() }
            handlers.botLevel(0)
        }
    }

    // MARK: Engine

    private func configureSession() throws {
        let session = AVAudioSession.sharedInstance()
        var options: AVAudioSession.CategoryOptions = [.mixWithOthers, .allowBluetoothHFP]
        if speaker { options.insert(.defaultToSpeaker) }
        try session.setCategory(.playAndRecord, mode: .voiceChat, options: options)
        try? session.setPreferredSampleRate(48_000)
        try? session.setPreferredIOBufferDuration(0.02)
        try session.setActive(true)
        try? session.overrideOutputAudioPort(speaker ? .speaker : .none)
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
        let (frames, silent) = lock.withLock { (framer.push(samples), muted) }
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
            engine.stop()
            do {
                try configureSession()
                try startEngine()
                handlers.interrupted(false)
            } catch {
                handlers.interrupted(true)
            }
        }
    }

    private func observe() {
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: nil) { [weak self] note in
            guard let self, let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt,
                  let type = AVAudioSession.InterruptionType(rawValue: raw) else { return }
            if type == .began {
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
        observers.append(center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: nil) { [weak self] _ in
            self?.queue.async {
                guard let self, self.running else { return }
                if !self.engine.isRunning { self.restart() }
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
            let silent = lock.withLock { muted }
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
