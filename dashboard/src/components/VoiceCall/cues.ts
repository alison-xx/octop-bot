import { publicUrl } from "../../utils/publicUrl";

/** The shared call cues (mobile/shared/voice-call-tones), played quietly. */
export type CueName =
  | "dialing"
  | "connected"
  | "ended"
  | "mute_on"
  | "mute_off"
  | "reconnecting"
  | "reconnected"
  | "warning"
  | "failed";

const CUES: CueName[] = [
  "dialing",
  "connected",
  "ended",
  "mute_on",
  "mute_off",
  "reconnecting",
  "reconnected",
  "warning",
  "failed",
];

const VOLUME = 0.28;

export class CuePlayer {
  private readonly buffers = new Map<CueName, AudioBuffer>();
  private readonly gain: GainNode;
  private loop: AudioBufferSourceNode | null = null;
  private loopWanted = false;
  private loading: Promise<void> | null = null;

  private readonly ctx: AudioContext;

  constructor(ctx: AudioContext) {
    this.ctx = ctx;
    this.gain = ctx.createGain();
    this.gain.gain.value = VOLUME;
    this.gain.connect(ctx.destination);
  }

  /** Fetch and decode every cue; a cue that fails to load stays silent. */
  load(): Promise<void> {
    this.loading ??= Promise.all(
      CUES.map(async (name) => {
        try {
          const response = await fetch(
            publicUrl(`voice-call/tones/${name}.wav`),
          );
          if (!response.ok) return;
          const data = await response.arrayBuffer();
          this.buffers.set(name, await this.ctx.decodeAudioData(data));
        } catch {
          /* A missing cue is not worth failing a call over. */
        }
      }),
    ).then(() => undefined);
    return this.loading;
  }

  play(name: CueName): void {
    const buffer = this.buffers.get(name);
    if (!buffer || this.ctx.state === "closed") return;
    const source = this.ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(this.gain);
    source.start();
  }

  /** The dialing tone, looped until ``stopLoop``. */
  async startLoop(name: CueName): Promise<void> {
    this.stopLoop();
    this.loopWanted = true;
    await this.load();
    const buffer = this.buffers.get(name);
    if (!this.loopWanted || !buffer || this.ctx.state === "closed") return;
    const source = this.ctx.createBufferSource();
    source.buffer = buffer;
    source.loop = true;
    source.connect(this.gain);
    source.start();
    this.loop = source;
  }

  stopLoop(): void {
    this.loopWanted = false;
    if (!this.loop) return;
    try {
      this.loop.stop();
    } catch {
      /* already stopped */
    }
    this.loop.disconnect();
    this.loop = null;
  }
}
