package io.github.alisonxx.octopbot.call

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.sqrt

/** PCM16LE helpers for the call audio (pure, so they run in JVM tests). */
object Pcm {
    /** Bytes in [ms] of mono PCM16 at [rate]. */
    fun frameBytes(rate: Int, ms: Int): Int = rate * ms / 1000 * 2

    fun toShorts(bytes: ByteArray, length: Int = bytes.size): ShortArray {
        val out = ShortArray(length / 2)
        ByteBuffer.wrap(bytes, 0, length - length % 2).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(out)
        return out
    }

    fun toBytes(samples: ShortArray, from: Int = 0, count: Int = samples.size - from): ByteArray {
        val buffer = ByteBuffer.allocate(count * 2).order(ByteOrder.LITTLE_ENDIAN)
        buffer.asShortBuffer().put(samples, from, count)
        return buffer.array()
    }

    /** Linear-interpolation resample of mono samples (good enough for speech). */
    fun resample(samples: ShortArray, from: Int, to: Int): ShortArray {
        if (from == to || samples.isEmpty()) return samples.copyOf()
        val size = (samples.size.toLong() * to / from).toInt()
        val out = ShortArray(size)
        val step = from.toDouble() / to
        for (i in 0 until size) {
            val position = i * step
            val left = position.toInt().coerceAtMost(samples.size - 1)
            val right = (left + 1).coerceAtMost(samples.size - 1)
            val fraction = position - left
            out[i] = (samples[left] + (samples[right] - samples[left]) * fraction).toInt().toShort()
        }
        return out
    }

    /**
     * Scales [count] bytes of PCM16LE in place, from gain [from] at the first sample to [to] at the last: a short
     * fade so the Bot's voice never starts or stops with a click.
     */
    fun ramp(bytes: ByteArray, offset: Int, count: Int, from: Float, to: Float) {
        val samples = count / 2
        if (samples == 0) return
        for (i in 0 until samples) {
            val gain = from + (to - from) * (if (samples == 1) 1f else i.toFloat() / (samples - 1))
            val at = offset + i * 2
            val sample = ((bytes[at].toInt() and 0xFF) or (bytes[at + 1].toInt() shl 8)).toShort()
            val scaled = (sample * gain).toInt().coerceIn(Short.MIN_VALUE.toInt(), Short.MAX_VALUE.toInt())
            bytes[at] = scaled.toByte()
            bytes[at + 1] = (scaled shr 8).toByte()
        }
    }

    /** Loudness 0…1 of [length] bytes of PCM16LE (RMS, scaled so normal speech fills most of the range). */
    fun level(bytes: ByteArray, length: Int = bytes.size): Float {
        val count = length / 2
        if (count == 0) return 0f
        var sum = 0.0
        var i = 0
        while (i + 1 < length) {
            val sample = (bytes[i].toInt() and 0xFF) or (bytes[i + 1].toInt() shl 8)
            sum += sample.toDouble() * sample
            i += 2
        }
        val rms = sqrt(sum / count) / Short.MAX_VALUE
        return (rms * 5).toFloat().coerceIn(0f, 1f)
    }
}

/** Cuts a byte stream into fixed-size frames, keeping the remainder for the next push. */
class PcmFramer(private val frameBytes: Int) {
    private val pending = java.io.ByteArrayOutputStream()

    fun push(bytes: ByteArray, length: Int = bytes.size): List<ByteArray> {
        pending.write(bytes, 0, length)
        val all = pending.toByteArray()
        val whole = all.size / frameBytes
        pending.reset()
        pending.write(all, whole * frameBytes, all.size - whole * frameBytes)
        return List(whole) { all.copyOfRange(it * frameBytes, (it + 1) * frameBytes) }
    }
}

/** A PCM16 WAV file, mixed down to mono. */
class Wav(val rate: Int, val samples: ShortArray) {
    companion object {
        /** Reads a RIFF/WAVE with 16-bit PCM; null for anything else. */
        fun parse(bytes: ByteArray): Wav? {
            if (bytes.size < 12 || String(bytes, 0, 4, Charsets.US_ASCII) != "RIFF" || String(bytes, 8, 4, Charsets.US_ASCII) != "WAVE") return null
            val buffer = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
            var offset = 12
            var channels = 0
            var rate = 0
            var bits = 0
            while (offset + 8 <= bytes.size) {
                val id = String(bytes, offset, 4, Charsets.US_ASCII)
                val size = buffer.getInt(offset + 4)
                val body = offset + 8
                if (size < 0) return null
                when (id) {
                    "fmt " -> {
                        if (buffer.getShort(body).toInt() != 1) return null
                        channels = buffer.getShort(body + 2).toInt()
                        rate = buffer.getInt(body + 4)
                        bits = buffer.getShort(body + 14).toInt()
                    }
                    "data" -> {
                        if (bits != 16 || channels < 1 || rate <= 0) return null
                        val end = minOf(bytes.size, body + size)
                        val interleaved = Pcm.toShorts(bytes.copyOfRange(body, end))
                        val frames = interleaved.size / channels
                        val mono = ShortArray(frames) { frame ->
                            var sum = 0
                            for (c in 0 until channels) sum += interleaved[frame * channels + c]
                            (sum / channels).toShort()
                        }
                        return Wav(rate, mono)
                    }
                }
                offset = body + size + (size and 1)
            }
            return null
        }
    }
}

/**
 * Half-duplex help for the loudspeaker: while the Bot talks out of the speaker, quiet microphone frames are
 * most likely its own voice coming back (what echo cancellation left over), so they go up as silence. Real
 * speech is louder than that; once it passes, it keeps passing for [HOLD_FRAMES] so words aren't clipped.
 */
class EchoGuard {
    private var hold = 0

    /** true: send this frame as silence. */
    fun block(micLevel: Float, botLevel: Float, speakerRoute: Boolean, botSpeaking: Boolean): Boolean {
        if (!speakerRoute || !botSpeaking) {
            hold = 0
            return false
        }
        if (micLevel >= maxOf(FLOOR, botLevel * RATIO)) {
            hold = HOLD_FRAMES
            return false
        }
        if (hold > 0) {
            hold--
            return false
        }
        return true
    }

    companion object {
        const val FLOOR = 0.06f
        const val RATIO = 0.35f
        const val HOLD_FRAMES = 8
    }
}
