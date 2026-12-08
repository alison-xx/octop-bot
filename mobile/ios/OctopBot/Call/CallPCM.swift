import AVFoundation

/// PCM helpers for a call: the phone sends PCM16LE mono 16 kHz and plays PCM16LE mono 24 kHz.
nonisolated enum CallPCM {
    static let inputRate: Double = 16_000
    static let outputRate: Double = 24_000
    /// 40 ms at 16 kHz.
    static let frameSamples = 640

    static let inputFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: inputRate, channels: 1, interleaved: true)!
    static let playbackFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: outputRate, channels: 1, interleaved: false)!

    /// Little-endian bytes of the samples.
    static func data(_ samples: ArraySlice<Int16>) -> Data {
        var out = Data(capacity: samples.count * 2)
        for sample in samples {
            let value = UInt16(bitPattern: sample.littleEndian)
            out.append(UInt8(value & 0xFF))
            out.append(UInt8(value >> 8))
        }
        return out
    }

    static func samples(_ data: Data) -> [Int16] {
        var out = [Int16](repeating: 0, count: data.count / 2)
        data.withUnsafeBytes { raw in
            for index in out.indices {
                let low = UInt16(raw[index * 2])
                let high = UInt16(raw[index * 2 + 1])
                out[index] = Int16(bitPattern: low | high << 8)
            }
        }
        return out
    }

    /// A downlink chunk as a buffer for the player (24 kHz float).
    static func playbackBuffer(_ data: Data) -> AVAudioPCMBuffer? {
        let samples = samples(data)
        guard !samples.isEmpty,
              let buffer = AVAudioPCMBuffer(pcmFormat: playbackFormat, frameCapacity: AVAudioFrameCount(samples.count)),
              let channel = buffer.floatChannelData?[0] else { return nil }
        for (index, sample) in samples.enumerated() { channel[index] = Float(sample) / 32_768 }
        buffer.frameLength = AVAudioFrameCount(samples.count)
        return buffer
    }

    /// Loudness for the ring around the character, 0…1 (−50 dBFS … 0 dBFS).
    static func level(_ samples: some Collection<Int16>) -> Float {
        guard !samples.isEmpty else { return 0 }
        var sum: Float = 0
        for sample in samples {
            let value = Float(sample) / 32_768
            sum += value * value
        }
        return level(rms: (sum / Float(samples.count)).squareRoot())
    }

    static func level(_ buffer: AVAudioPCMBuffer) -> Float {
        guard let channel = buffer.floatChannelData?[0], buffer.frameLength > 0 else { return 0 }
        var sum: Float = 0
        for index in 0..<Int(buffer.frameLength) { sum += channel[index] * channel[index] }
        return level(rms: (sum / Float(buffer.frameLength)).squareRoot())
    }

    private static func level(rms: Float) -> Float {
        guard rms > 0 else { return 0 }
        return min(1, max(0, (20 * log10(rms) + 50) / 50))
    }
}

/// Cuts a stream of samples into fixed frames (40 ms each by default).
nonisolated struct PCMFramer {
    let frameSamples: Int
    private var pending: [Int16] = []

    init(frameSamples: Int = CallPCM.frameSamples) { self.frameSamples = frameSamples }

    /// Whole frames ready to send; the remainder waits for the next call.
    mutating func push(_ samples: [Int16]) -> [[Int16]] {
        pending.append(contentsOf: samples)
        var frames: [[Int16]] = []
        var start = 0
        while pending.count - start >= frameSamples {
            frames.append(Array(pending[start..<start + frameSamples]))
            start += frameSamples
        }
        pending.removeFirst(start)
        return frames
    }

    mutating func reset() { pending.removeAll() }
}

/// Microphone (any rate, float or int, any channel count) → PCM16 mono 16 kHz, streaming.
nonisolated final class PCMResampler {
    let source: AVAudioFormat
    private let converter: AVAudioConverter

    init?(from source: AVAudioFormat) {
        guard let converter = AVAudioConverter(from: source, to: CallPCM.inputFormat) else { return nil }
        // Mono from the first channel; voice processing already mixes what it hears into it.
        if source.channelCount > 1 { converter.channelMap = [0] }
        self.source = source
        self.converter = converter
    }

    func convert(_ buffer: AVAudioPCMBuffer) -> [Int16] {
        let ratio = CallPCM.inputRate / source.sampleRate
        let capacity = AVAudioFrameCount((Double(buffer.frameLength) * ratio).rounded(.up)) + 32
        guard let output = AVAudioPCMBuffer(pcmFormat: CallPCM.inputFormat, frameCapacity: capacity) else { return [] }
        nonisolated(unsafe) var supplied = false
        nonisolated(unsafe) let input = buffer
        var error: NSError?
        let status = converter.convert(to: output, error: &error) { _, outStatus in
            if supplied {
                outStatus.pointee = .noDataNow
                return nil
            }
            supplied = true
            outStatus.pointee = .haveData
            return input
        }
        guard status != .error, let channel = output.int16ChannelData?[0] else { return [] }
        return Array(UnsafeBufferPointer(start: channel, count: Int(output.frameLength)))
    }
}
