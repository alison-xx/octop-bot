/**
 * Pure audio helpers for voice calls: resampling, PCM16 framing, levels,
 * and the numbers shown during a call (duration, network quality).
 *
 * The call protocol sends PCM16LE mono at 16 kHz up and receives 24 kHz down;
 * browsers capture and play at the AudioContext rate (usually 44.1/48 kHz).
 */

/** Uplink rate the server expects. */
export const UPLINK_RATE = 16000;
/** Downlink rate the server sends. */
export const DOWNLINK_RATE = 24000;
/** 40 ms per uplink frame (inside the protocol's 20–100 ms window). */
export const UPLINK_FRAME_SAMPLES = 640;

/**
 * Streaming linear resampler. Keeps the fractional read position and the
 * previous chunk's tail, so chunk boundaries do not click. When downsampling
 * it first runs a short box filter (one sample per output step) to keep the
 * worst aliasing out of the speech band.
 */
export class StreamResampler {
  private readonly step: number;
  private readonly taps: number;
  private readonly history: Float32Array;
  private pos = 0;
  private last = 0;

  readonly inRate: number;
  readonly outRate: number;

  constructor(inRate: number, outRate: number) {
    this.inRate = inRate;
    this.outRate = outRate;
    this.step = inRate / outRate;
    this.taps = this.step >= 2 ? Math.floor(this.step) : 1;
    this.history = new Float32Array(Math.max(0, this.taps - 1));
  }

  process(input: Float32Array): Float32Array {
    const source = this.taps > 1 ? this.smooth(input) : input;
    const n = source.length;
    if (n === 0) return new Float32Array(0);
    if (this.inRate === this.outRate) return Float32Array.from(source);
    const out = new Float32Array(Math.ceil((n - this.pos) / this.step) + 1);
    let count = 0;
    let pos = this.pos;
    // x[-1] is the previous chunk's last sample; x[0..n-1] this chunk.
    while (pos < n - 1) {
      const i = Math.floor(pos);
      const frac = pos - i;
      const a = i < 0 ? this.last : source[i];
      const b = source[i + 1];
      out[count++] = a + (b - a) * frac;
      pos += this.step;
    }
    this.pos = pos - n;
    this.last = source[n - 1];
    return out.subarray(0, count);
  }

  /** Moving average over ``taps`` samples, continuing across chunks. */
  private smooth(input: Float32Array): Float32Array {
    const taps = this.taps;
    const keep = taps - 1;
    const joined = new Float32Array(keep + input.length);
    joined.set(this.history, 0);
    joined.set(input, keep);
    const out = new Float32Array(input.length);
    let sum = 0;
    for (let i = 0; i < keep; i++) sum += joined[i];
    for (let i = 0; i < input.length; i++) {
      sum += joined[i + keep];
      out[i] = sum / taps;
      sum -= joined[i];
    }
    if (keep > 0) this.history.set(joined.subarray(joined.length - keep));
    return out;
  }
}

/** Float samples (−1…1) → PCM16 little-endian bytes. */
export function floatToPcm16(samples: Float32Array): ArrayBuffer {
  const buffer = new ArrayBuffer(samples.length * 2);
  const view = new DataView(buffer);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(
      i * 2,
      s < 0 ? Math.round(s * 0x8000) : Math.round(s * 0x7fff),
      true,
    );
  }
  return buffer;
}

/** PCM16 little-endian bytes → float samples. A trailing odd byte is dropped. */
export function pcm16ToFloat(bytes: ArrayBuffer): Float32Array {
  const count = Math.floor(bytes.byteLength / 2);
  const view = new DataView(bytes, 0, count * 2);
  const out = new Float32Array(count);
  for (let i = 0; i < count; i++) out[i] = view.getInt16(i * 2, true) / 0x8000;
  return out;
}

/**
 * Cuts a stream of 16 kHz samples into fixed frames of PCM16LE bytes. While
 * muted the frames keep coming, filled with zeros: the server's VAD and
 * timing need a steady stream.
 */
export class PcmFramer {
  private readonly pending: Float32Array;
  private fill = 0;
  readonly frameSamples: number;

  constructor(frameSamples: number = UPLINK_FRAME_SAMPLES) {
    this.frameSamples = frameSamples;
    this.pending = new Float32Array(frameSamples);
  }

  push(samples: Float32Array, muted: boolean): ArrayBuffer[] {
    const frames: ArrayBuffer[] = [];
    let offset = 0;
    while (offset < samples.length) {
      const take = Math.min(
        this.frameSamples - this.fill,
        samples.length - offset,
      );
      if (muted) this.pending.fill(0, this.fill, this.fill + take);
      else this.pending.set(samples.subarray(offset, offset + take), this.fill);
      this.fill += take;
      offset += take;
      if (this.fill === this.frameSamples) {
        frames.push(floatToPcm16(this.pending));
        this.fill = 0;
      }
    }
    return frames;
  }

  reset(): void {
    this.fill = 0;
  }
}

/** Root mean square of a block of samples. */
export function rms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

/** RMS → 0…1 for animation: −55 dBFS is silence, −10 dBFS is loud speech. */
export function levelFromRms(value: number): number {
  if (value <= 0) return 0;
  const db = 20 * Math.log10(value);
  return Math.max(0, Math.min(1, (db + 55) / 45));
}

/** "m:ss", or "h:mm:ss" past an hour. */
export function formatCallDuration(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

/** Enough credits to dial: unknown balance (null) dials anyway. */
export function canAffordCall(
  creditsLeft: number | null | undefined,
  creditsPerMinute: number | null | undefined,
): boolean {
  if (creditsLeft == null || creditsPerMinute == null) return true;
  return creditsLeft >= creditsPerMinute;
}

export type NetworkQuality = "good" | "fair" | "poor";

/** Ping every 2 s; RTT > 800 ms or no pong for 3 s reads as poor. */
export function networkQuality(
  rttMs: number | null,
  msSinceLastPong: number,
): NetworkQuality {
  if (msSinceLastPong > 3000) return "poor";
  if (rttMs == null) return "good";
  if (rttMs > 800) return "poor";
  if (rttMs > 300) return "fair";
  return "good";
}

/** Reconnect backoff after a dropped socket (protocol: 0.5, 1, 2, 4 s). */
export const RESUME_DELAYS_MS = [500, 1000, 2000, 4000] as const;
/** The server keeps a dropped call for 30 s. */
export const RESUME_WINDOW_MS = 30_000;

export function resumeDelay(attempt: number): number {
  return RESUME_DELAYS_MS[Math.min(attempt, RESUME_DELAYS_MS.length - 1)];
}
