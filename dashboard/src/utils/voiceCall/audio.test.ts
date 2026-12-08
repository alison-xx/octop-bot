import { describe, expect, it } from "vitest";
import {
  PcmFramer,
  StreamResampler,
  canAffordCall,
  floatToPcm16,
  formatCallDuration,
  levelFromRms,
  networkQuality,
  pcm16ToFloat,
  resumeDelay,
  rms,
} from "./audio";

const sine = (rate: number, hz: number, seconds: number) =>
  Float32Array.from(
    { length: Math.round(rate * seconds) },
    (_, i) => 0.5 * Math.sin((2 * Math.PI * hz * i) / rate),
  );

describe("StreamResampler", () => {
  it("turns 48 kHz into 16 kHz at a third of the samples", () => {
    const out = new StreamResampler(48000, 16000).process(sine(48000, 440, 1));
    expect(Math.abs(out.length - 16000)).toBeLessThanOrEqual(1);
  });

  it("keeps the length steady across many small chunks", () => {
    const resampler = new StreamResampler(44100, 16000);
    const input = sine(44100, 300, 2);
    let total = 0;
    for (let i = 0; i < input.length; i += 128)
      total += resampler.process(input.subarray(i, i + 128)).length;
    expect(Math.abs(total - 32000)).toBeLessThanOrEqual(2);
  });

  it("chunked output matches one-shot output (no clicks at the seams)", () => {
    const input = sine(48000, 500, 0.1);
    const whole = new StreamResampler(48000, 16000).process(input);
    const chunked = new StreamResampler(48000, 16000);
    const parts: number[] = [];
    for (let i = 0; i < input.length; i += 960)
      parts.push(...chunked.process(input.subarray(i, i + 960)));
    expect(parts.length).toBe(whole.length);
    for (let i = 0; i < whole.length; i++)
      expect(parts[i]).toBeCloseTo(whole[i], 5);
  });

  it("upsamples 24 kHz speech to 48 kHz and keeps the tone", () => {
    const out = new StreamResampler(24000, 48000).process(
      sine(24000, 200, 0.5),
    );
    expect(Math.abs(out.length - 24000)).toBeLessThanOrEqual(2);
    expect(rms(out)).toBeCloseTo(0.5 / Math.SQRT2, 1);
  });

  it("passes a 300 Hz voice tone through the 48→16 kHz filter almost unchanged", () => {
    const out = new StreamResampler(48000, 16000).process(
      sine(48000, 300, 0.5),
    );
    expect(rms(out.subarray(10))).toBeCloseTo(0.5 / Math.SQRT2, 1);
  });
});

describe("PCM16", () => {
  it("round-trips samples, little-endian, clamped", () => {
    const bytes = floatToPcm16(Float32Array.from([0, 0.5, -0.5, 1, -1, 2]));
    expect(bytes.byteLength).toBe(12);
    const view = new DataView(bytes);
    expect(view.getInt16(2, true)).toBe(Math.round(0.5 * 0x7fff));
    expect(view.getInt16(8, true)).toBe(-0x8000);
    expect(view.getInt16(10, true)).toBe(0x7fff);
    const back = pcm16ToFloat(bytes);
    expect(back[1]).toBeCloseTo(0.5, 3);
    expect(back[2]).toBeCloseTo(-0.5, 3);
  });

  it("drops a trailing odd byte", () => {
    expect(pcm16ToFloat(new ArrayBuffer(5)).length).toBe(2);
  });
});

describe("PcmFramer", () => {
  it("cuts 40 ms frames (640 samples = 1280 bytes) and keeps the rest", () => {
    const framer = new PcmFramer();
    expect(framer.push(new Float32Array(600).fill(0.1), false)).toHaveLength(0);
    const frames = framer.push(new Float32Array(700).fill(0.1), false);
    expect(frames).toHaveLength(2);
    expect(frames[0].byteLength).toBe(1280);
  });

  it("sends zeros while muted, keeping the stream steady", () => {
    const framer = new PcmFramer(4);
    const [frame] = framer.push(Float32Array.from([0.9, 0.9, 0.9, 0.9]), true);
    expect(Array.from(new Int16Array(frame))).toEqual([0, 0, 0, 0]);
  });

  it("fits the protocol's 20–100 ms window at 16 kHz", () => {
    const ms = (new PcmFramer().frameSamples / 16000) * 1000;
    expect(ms).toBeGreaterThanOrEqual(20);
    expect(ms).toBeLessThanOrEqual(100);
  });
});

describe("levels", () => {
  it("maps silence to 0 and loud speech to 1", () => {
    expect(levelFromRms(0)).toBe(0);
    expect(levelFromRms(0.0001)).toBe(0);
    expect(levelFromRms(0.5)).toBe(1);
    expect(levelFromRms(0.02)).toBeGreaterThan(0);
    expect(levelFromRms(0.02)).toBeLessThan(1);
  });
});

describe("call numbers", () => {
  it("formats durations", () => {
    expect(formatCallDuration(0)).toBe("0:00");
    expect(formatCallDuration(83.9)).toBe("1:23");
    expect(formatCallDuration(3723)).toBe("1:02:03");
  });

  it("dials only with a minute of credits, or when the balance is unknown", () => {
    expect(canAffordCall(100, 10)).toBe(true);
    expect(canAffordCall(10, 10)).toBe(true);
    expect(canAffordCall(9.5, 10)).toBe(false);
    expect(canAffordCall(null, 10)).toBe(true);
    expect(canAffordCall(0, null)).toBe(true);
  });

  it("reads network quality from RTT and missing pongs", () => {
    expect(networkQuality(null, 0)).toBe("good");
    expect(networkQuality(120, 500)).toBe("good");
    expect(networkQuality(500, 500)).toBe("fair");
    expect(networkQuality(900, 500)).toBe("poor");
    expect(networkQuality(50, 3500)).toBe("poor");
  });

  it("backs off 0.5, 1, 2, 4 s and stays at 4 s", () => {
    expect([0, 1, 2, 3, 4, 9].map(resumeDelay)).toEqual([
      500, 1000, 2000, 4000, 4000, 4000,
    ]);
  });
});
