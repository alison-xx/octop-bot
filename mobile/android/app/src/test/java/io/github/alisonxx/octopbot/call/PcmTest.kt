package io.github.alisonxx.octopbot.call

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder

class PcmTest {
    @Test
    fun frameSizes() {
        assertEquals(1280, Pcm.frameBytes(16_000, 40))
        assertEquals(960, Pcm.frameBytes(24_000, 20))
    }

    @Test
    fun framerKeepsTheRemainder() {
        val framer = PcmFramer(4)
        assertEquals(emptyList<ByteArray>(), framer.push(byteArrayOf(1, 2, 3)))
        val frames = framer.push(byteArrayOf(4, 5, 6, 7, 8, 9, 10))
        assertEquals(2, frames.size)
        assertArrayEquals(byteArrayOf(1, 2, 3, 4), frames[0])
        assertArrayEquals(byteArrayOf(5, 6, 7, 8), frames[1])
        assertArrayEquals(byteArrayOf(9, 10, 11, 12), framer.push(byteArrayOf(11, 12, 13)).single())
    }

    @Test
    fun bytesRoundTripLittleEndian() {
        val samples = shortArrayOf(0, 1, -1, Short.MAX_VALUE, Short.MIN_VALUE)
        val bytes = Pcm.toBytes(samples)
        assertArrayEquals(byteArrayOf(0, 0, 1, 0, -1, -1, -1, 0x7F, 0, -128), bytes)
        assertArrayEquals(samples, Pcm.toShorts(bytes))
    }

    @Test
    fun resampleKeepsDurationAndShape() {
        val ramp = ShortArray(480) { (it * 10).toShort() }
        val up = Pcm.resample(ramp, 16_000, 24_000)
        assertEquals(720, up.size)
        assertEquals(0, up[0].toInt())
        assertEquals(10 * 2, up[3].toInt()) // 3 × 16/24 = sample 2
        val down = Pcm.resample(ramp, 48_000, 16_000)
        assertEquals(160, down.size)
        assertEquals(30, down[1].toInt())
        assertArrayEquals(ramp, Pcm.resample(ramp, 16_000, 16_000))
    }

    @Test
    fun levelIsZeroForSilenceAndRisesWithLoudness() {
        assertEquals(0f, Pcm.level(ByteArray(640)), 0f)
        val quiet = Pcm.level(Pcm.toBytes(ShortArray(320) { if (it % 2 == 0) 500 else -500 }))
        val loud = Pcm.level(Pcm.toBytes(ShortArray(320) { if (it % 2 == 0) 5000 else -5000 }))
        assertTrue(quiet > 0f && loud > quiet && loud <= 1f)
    }

    @Test
    fun wavStereoMixesToMono() {
        val wav = wav(rate = 48_000, channels = 2, samples = shortArrayOf(100, 300, -200, -400))
        val parsed = Wav.parse(wav)!!
        assertEquals(48_000, parsed.rate)
        assertArrayEquals(shortArrayOf(200, -300), parsed.samples)
    }

    @Test
    fun wavRejectsOtherFormats() {
        assertNull(Wav.parse(ByteArray(10)))
        assertNull(Wav.parse(wav(16_000, 1, shortArrayOf(1), bits = 8)))
    }

    /** A minimal RIFF/WAVE with an extra chunk before `data`. */
    private fun wav(rate: Int, channels: Int, samples: ShortArray, bits: Int = 16): ByteArray {
        val data = Pcm.toBytes(samples)
        val buffer = ByteBuffer.allocate(12 + 24 + 10 + 8 + data.size).order(ByteOrder.LITTLE_ENDIAN)
        buffer.put("RIFF".toByteArray()).putInt(buffer.capacity() - 8).put("WAVE".toByteArray())
        buffer.put("fmt ".toByteArray()).putInt(16).putShort(1).putShort(channels.toShort()).putInt(rate)
            .putInt(rate * channels * bits / 8).putShort((channels * bits / 8).toShort()).putShort(bits.toShort())
        buffer.put("LIST".toByteArray()).putInt(2).put(byteArrayOf(0, 0))
        buffer.put("data".toByteArray()).putInt(data.size).put(data)
        return buffer.array()
    }
}
