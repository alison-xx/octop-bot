import { voiceCallSocketUrl } from "../../api/modules/voiceCall";
import { publicUrl } from "../../utils/publicUrl";
import {
  DOWNLINK_RATE,
  PcmFramer,
  RESUME_WINDOW_MS,
  StreamResampler,
  UPLINK_RATE,
  levelFromRms,
  pcm16ToFloat,
  resumeDelay,
  rms,
} from "../../utils/voiceCall/audio";
import { closeIsFinal } from "../../utils/voiceCall/errors";
import { CuePlayer, type CueName } from "./cues";

/**
 * One realtime voice call: microphone → 16 kHz PCM frames up the call socket,
 * the Bot's 24 kHz PCM down into a jitter buffer, JSON frames for state,
 * captions, notices and errors, and resume after a dropped socket
 * (mobile/PROTOCOL.md §V). Audio I/O runs in AudioWorklets, so the call keeps
 * going while the tab is in the background.
 */

export type CallPhase =
  | "connecting"
  | "live"
  | "reconnecting"
  | "ended"
  | "failed";
export type BotState =
  | "listening"
  | "user_speaking"
  | "thinking"
  | "bot_speaking";

export interface Caption {
  id: string;
  role: "user" | "bot";
  text: string;
  final: boolean;
}

export interface CallNotice {
  code: string;
  minutesLeft?: number;
  secondsLeft?: number;
  at: number;
}

export type CallTaskStatus =
  | "running"
  | "confirm"
  | "done"
  | "failed"
  | "cancelled";

/** The Bot task the call handed over (§V **Tasks**); the server sends its full state. */
export interface CallTask {
  id: string;
  status: CallTaskStatus;
  title: string;
  /** The tool the Bot is using now (``running``), localized; may be empty. */
  step: string;
  /** What needs approval (``confirm``) or the start of the answer / error. */
  summary: string;
}

export interface CallSnapshot {
  phase: CallPhase;
  botState: BotState;
  muted: boolean;
  captions: Caption[];
  voice: string | null;
  callId: string | null;
  threadId: string | null;
  mode: string | null;
  maxSeconds: number | null;
  /** Elapsed seconds the server reported at the last ``ready``. */
  elapsedBase: number;
  /** ``performance.now()`` when that ``ready`` arrived; null before. */
  liveSince: number | null;
  rtt: number | null;
  lastPongAt: number;
  notice: CallNotice | null;
  error: { code: string; message: string } | null;
  ended: { reason: string; seconds: number } | null;
  /** The task chip; null when there is none or it has folded away. */
  task: CallTask | null;
  /** The user pressed a chip button; cleared by the next ``task`` frame. */
  taskAnswered: boolean;
  /** Bumped on every interruption, so the UI can flash. */
  interruptions: number;
  /** Hang-up sent; waiting for the server to close the call. */
  ending: boolean;
}

export interface CallEngineOptions {
  agentId: string;
  threadId?: string | null;
  voice?: string | null;
  ctx: AudioContext;
  stream: MediaStream;
}

type Json = Record<string, unknown>;

const READY_TIMEOUT_MS = 15_000;
const PING_EVERY_MS = 2_000;
const HANGUP_GRACE_MS = 2_000;
/** A finished task's chip stays this long, then folds away. */
export const TASK_FOLD_MS = 6_000;
const TASK_STATUSES: CallTaskStatus[] = [
  "running",
  "confirm",
  "done",
  "failed",
  "cancelled",
];
/** Cues that are never held back for the Bot's voice. */
const ALWAYS_CUES: CueName[] = ["ended", "failed"];

export class VoiceCallEngine {
  private state: CallSnapshot;
  private readonly listeners = new Set<() => void>();
  private readonly clockListeners = new Set<() => void>();
  private lastClockAt = 0;
  private readonly cues: CuePlayer;
  private socket: WebSocket | null = null;
  private resumeToken: string | null = null;
  private captureNode: AudioWorkletNode | null = null;
  private playbackNode: AudioWorkletNode | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;
  private sink: GainNode | null = null;
  private up: StreamResampler;
  private down: StreamResampler;
  private readonly framer = new PcmFramer();
  private micLevel = 0;
  private botLevel = 0;
  private botBuffered = 0;
  private lastPingAt = 0;
  private droppedAt: number | null = null;
  private resumeAttempt = 0;
  private timers = new Set<ReturnType<typeof setTimeout>>();
  private hangingUp = false;
  private disposed = false;

  private readonly options: CallEngineOptions;

  constructor(options: CallEngineOptions) {
    this.options = options;
    const rate = options.ctx.sampleRate;
    this.up = new StreamResampler(rate, UPLINK_RATE);
    this.down = new StreamResampler(DOWNLINK_RATE, rate);
    this.cues = new CuePlayer(options.ctx);
    this.state = {
      phase: "connecting",
      botState: "listening",
      muted: false,
      captions: [],
      voice: options.voice ?? null,
      callId: null,
      threadId: options.threadId ?? null,
      mode: null,
      maxSeconds: null,
      elapsedBase: 0,
      liveSince: null,
      rtt: null,
      lastPongAt: performance.now(),
      notice: null,
      error: null,
      ended: null,
      task: null,
      taskAnswered: false,
      interruptions: 0,
      ending: false,
    };
  }

  // ── store ───────────────────────────────────────────────────────────────
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  getSnapshot = () => this.state;
  /**
   * About twice a second, paced by the microphone rather than timers, which a
   * background tab throttles. For clocks shown outside the page (title, floating window).
   */
  subscribeClock = (listener: () => void) => {
    this.clockListeners.add(listener);
    return () => {
      this.clockListeners.delete(listener);
    };
  };
  private patch(next: Partial<CallSnapshot>) {
    this.state = { ...this.state, ...next };
    for (const listener of this.listeners) listener();
  }

  /** 0…1 for the orb; read every animation frame, never stored in state. */
  levels() {
    return { mic: this.state.muted ? 0 : this.micLevel, bot: this.botLevel };
  }

  /** Seconds on the call clock (continues from the server's ``elapsed`` on resume). */
  elapsed(now = performance.now()): number {
    const { liveSince, elapsedBase, ended } = this.state;
    if (ended) return ended.seconds;
    if (liveSince == null) return elapsedBase;
    return elapsedBase + (now - liveSince) / 1000;
  }

  // ── lifecycle ───────────────────────────────────────────────────────────
  async start(): Promise<void> {
    const { ctx, stream } = this.options;
    void this.cues.startLoop("dialing");
    await ctx.audioWorklet.addModule(
      publicUrl("voice-call/voice-call-worklet.js"),
    );
    if (this.disposed) return;
    this.sourceNode = ctx.createMediaStreamSource(stream);
    this.captureNode = new AudioWorkletNode(ctx, "vc-capture", {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      outputChannelCount: [1],
    });
    // A silent sink keeps the capture node pulled by the graph.
    this.sink = ctx.createGain();
    this.sink.gain.value = 0;
    this.sourceNode.connect(this.captureNode);
    this.captureNode.connect(this.sink);
    this.sink.connect(ctx.destination);
    this.captureNode.port.onmessage = (event: MessageEvent) => {
      const data = event.data as { type?: string; samples?: Float32Array };
      if (data.type === "chunk" && data.samples) this.onCapture(data.samples);
    };
    this.playbackNode = new AudioWorkletNode(ctx, "vc-playback", {
      numberOfInputs: 0,
      numberOfOutputs: 1,
      outputChannelCount: [1],
    });
    this.playbackNode.connect(ctx.destination);
    this.playbackNode.port.onmessage = (event: MessageEvent) => {
      const data = event.data as {
        type?: string;
        rms?: number;
        buffered?: number;
      };
      if (data.type !== "level") return;
      this.botLevel = levelFromRms(data.rms ?? 0);
      this.botBuffered = data.buffered ?? 0;
    };
    ctx.onstatechange = () => this.keepRunning();
    document.addEventListener("visibilitychange", this.keepRunning);
    this.keepRunning();
    this.connect();
    this.later(() => {
      if (this.state.phase === "connecting" && !this.state.callId)
        this.fail("NETWORK_ERROR", "");
    }, READY_TIMEOUT_MS);
  }

  /** Browsers may suspend audio (device change, Safari interruptions); resume it. */
  private keepRunning = () => {
    const { ctx } = this.options;
    if (this.disposed || ctx.state === "closed") return;
    if (ctx.state !== "running") void ctx.resume().catch(() => {});
  };

  private connect() {
    const { agentId, voice } = this.options;
    const url = voiceCallSocketUrl(agentId, {
      threadId: this.state.threadId,
      voice,
      callId: this.state.callId,
      resume: this.resumeToken,
    });
    const socket = new WebSocket(url);
    socket.binaryType = "arraybuffer";
    this.socket = socket;
    socket.onmessage = (event) => {
      if (socket !== this.socket) return;
      if (event.data instanceof ArrayBuffer) this.onAudio(event.data);
      else this.onFrame(String(event.data));
    };
    socket.onclose = (event) => {
      if (socket !== this.socket) return;
      this.socket = null;
      this.onClose(event.code);
    };
  }

  private onClose(code: number) {
    const { phase } = this.state;
    if (phase === "ended" || phase === "failed" || this.disposed) return;
    if (this.hangingUp || code === 1000) {
      this.finish("hangup", this.elapsed());
      return;
    }
    if (code === 4404) {
      // The server already ended the call and saved the transcript.
      this.finish("timeout", this.elapsed());
      return;
    }
    if (closeIsFinal(code) || !this.state.callId || !this.resumeToken) {
      this.fail(
        code === 4001 || code === 4003 ? "AUTH_FAILED" : "NETWORK_ERROR",
        "",
      );
      return;
    }
    this.droppedAt ??= performance.now();
    if (phase !== "reconnecting") {
      this.flushPlayback();
      this.patch({ phase: "reconnecting" });
      this.cue("reconnecting");
    }
    if (performance.now() - this.droppedAt > RESUME_WINDOW_MS) {
      this.fail("NETWORK_ERROR", "");
      return;
    }
    const delay = resumeDelay(this.resumeAttempt++);
    this.later(() => {
      if (this.state.phase === "reconnecting" && !this.disposed) this.connect();
    }, delay);
  }

  // ── uplink ──────────────────────────────────────────────────────────────
  private onCapture(samples: Float32Array) {
    this.micLevel = levelFromRms(rms(samples));
    const tick = performance.now();
    if (tick - this.lastClockAt >= 500) {
      this.lastClockAt = tick;
      for (const listener of this.clockListeners) listener();
    }
    const socket = this.socket;
    const live = this.state.phase === "live";
    const resampled = this.up.process(samples);
    if (!live || !socket || socket.readyState !== WebSocket.OPEN) return;
    for (const frame of this.framer.push(resampled, this.state.muted))
      socket.send(frame);
    // The capture clock drives pings, so they keep their pace in a background tab.
    const now = performance.now();
    if (now - this.lastPingAt >= PING_EVERY_MS) {
      this.lastPingAt = now;
      this.sendJson({ type: "ping", t: Date.now() });
    }
  }

  private sendJson(frame: Json) {
    const socket = this.socket;
    if (socket && socket.readyState === WebSocket.OPEN)
      socket.send(JSON.stringify(frame));
  }

  // ── downlink ────────────────────────────────────────────────────────────
  private onAudio(bytes: ArrayBuffer) {
    if (this.state.phase !== "live" || !this.playbackNode) return;
    const samples = this.down.process(pcm16ToFloat(bytes)).slice();
    this.playbackNode.port.postMessage({ type: "push", samples }, [
      samples.buffer,
    ]);
  }

  private flushPlayback() {
    this.playbackNode?.port.postMessage({ type: "flush" });
    this.botLevel = 0;
    this.botBuffered = 0;
  }

  private onFrame(text: string) {
    let frame: Json;
    try {
      frame = JSON.parse(text) as Json;
    } catch {
      return;
    }
    switch (frame.type) {
      case "ready":
        return this.onReady(frame);
      case "state": {
        const value = frame.state;
        if (
          value === "listening" ||
          value === "user_speaking" ||
          value === "thinking" ||
          value === "bot_speaking"
        ) {
          if (value === "user_speaking") this.flushPlayback();
          this.patch({ botState: value });
        }
        return;
      }
      case "interrupted":
        this.flushPlayback();
        this.patch({ interruptions: this.state.interruptions + 1 });
        return;
      case "user.transcript":
      case "bot.transcript":
        return this.onCaption(
          frame.type === "user.transcript" ? "user" : "bot",
          frame,
        );
      case "pong": {
        const sent = typeof frame.t === "number" ? frame.t : null;
        this.patch({
          rtt: sent == null ? this.state.rtt : Math.max(0, Date.now() - sent),
          lastPongAt: performance.now(),
        });
        return;
      }
      case "notice":
        return this.onNotice(frame);
      case "task":
        return this.onTask(frame);
      case "error":
        return this.fail(
          typeof frame.code === "string"
            ? frame.code
            : "VOICE_CALL_UNAVAILABLE",
          typeof frame.message === "string" ? frame.message : "",
        );
      case "ended":
        return this.finish(
          typeof frame.reason === "string" ? frame.reason : "hangup",
          typeof frame.seconds === "number" ? frame.seconds : this.elapsed(),
          typeof frame.thread_id === "string" ? frame.thread_id : null,
        );
    }
  }

  private onReady(frame: Json) {
    const resumed = frame.resumed === true;
    this.resumeToken =
      typeof frame.resume === "string" ? frame.resume : this.resumeToken;
    this.droppedAt = null;
    this.resumeAttempt = 0;
    this.framer.reset();
    this.cues.stopLoop();
    const wasReconnecting = this.state.phase === "reconnecting";
    this.patch({
      phase: "live",
      callId: typeof frame.call_id === "string" ? frame.call_id : null,
      voice: typeof frame.voice === "string" ? frame.voice : this.state.voice,
      threadId:
        typeof frame.thread_id === "string"
          ? frame.thread_id
          : this.state.threadId,
      mode: typeof frame.mode === "string" ? frame.mode : this.state.mode,
      maxSeconds:
        typeof frame.max_seconds === "number" ? frame.max_seconds : null,
      elapsedBase:
        resumed && typeof frame.elapsed === "number" ? frame.elapsed : 0,
      liveSince: performance.now(),
      lastPongAt: performance.now(),
      botState: "listening",
    });
    this.cue(wasReconnecting || resumed ? "reconnected" : "connected");
  }

  private onCaption(role: "user" | "bot", frame: Json) {
    const id = typeof frame.id === "string" ? frame.id : "";
    const text = typeof frame.text === "string" ? frame.text : "";
    if (!id) return;
    const captions = this.state.captions.slice();
    const index = captions.findIndex((c) => c.id === id && c.role === role);
    const caption = { id, role, text, final: frame.final === true };
    if (index >= 0) captions[index] = caption;
    else captions.push(caption);
    this.patch({ captions });
  }

  private onNotice(frame: Json) {
    const code = typeof frame.code === "string" ? frame.code : "";
    if (!code) return;
    this.patch({
      notice: {
        code,
        minutesLeft:
          typeof frame.minutes_left === "number"
            ? frame.minutes_left
            : undefined,
        secondsLeft:
          typeof frame.seconds_left === "number"
            ? frame.seconds_left
            : undefined,
        at: performance.now(),
      },
      voice:
        code === "reconnected" && typeof frame.voice === "string"
          ? frame.voice
          : this.state.voice,
    });
    if (code === "low_balance" || code === "time_limit") this.cue("warning");
    else if (code === "reconnecting") this.cue("reconnecting");
    else if (code === "reconnected") this.cue("reconnected");
  }

  private onTask(frame: Json) {
    const status = frame.status as CallTaskStatus;
    if (!TASK_STATUSES.includes(status)) return;
    const str = (value: unknown) => (typeof value === "string" ? value : "");
    const task: CallTask = {
      id: str(frame.task_id),
      status,
      title: str(frame.title),
      step: str(frame.step),
      summary: str(frame.summary),
    };
    this.patch({ task, taskAnswered: false });
    if (status === "done" || status === "failed" || status === "cancelled") {
      // Fold unless a newer frame replaced it meanwhile.
      this.later(() => {
        if (this.state.task === task) this.patch({ task: null });
      }, TASK_FOLD_MS);
    }
  }

  // ── user actions ────────────────────────────────────────────────────────
  setMuted(muted: boolean) {
    if (muted === this.state.muted) return;
    this.patch({ muted });
    this.cue(muted ? "mute_on" : "mute_off");
  }

  /** Stop the Bot now (tap/click on the character). */
  interrupt() {
    if (this.state.phase !== "live") return;
    this.sendJson({ type: "interrupt" });
    this.flushPlayback();
    this.patch({
      botState: "listening",
      interruptions: this.state.interruptions + 1,
    });
  }

  /** Change voice mid-call; the server reconnects upstream and saves it for the Bot. */
  changeVoice(voice: string) {
    if (this.state.phase !== "live") return;
    this.sendJson({ type: "voice", voice });
  }

  /** Stop the running task (the chip's 取消). */
  cancelTask() {
    if (!this.canAnswerTask()) return;
    this.sendJson({ type: "task.cancel" });
    this.patch({ taskAnswered: true });
  }

  /** Answer a task waiting for approval. */
  confirmTask(approve: boolean) {
    if (!this.canAnswerTask()) return;
    this.sendJson({ type: "task.confirm", approve });
    this.patch({ taskAnswered: true });
  }

  /** One answer per ``task`` frame, so a double click sends once. */
  private canAnswerTask() {
    const { phase, task, taskAnswered } = this.state;
    return phase === "live" && !!task && !taskAnswered;
  }

  hangup() {
    const { phase } = this.state;
    if (phase === "ended" || phase === "failed" || this.hangingUp) return;
    this.hangingUp = true;
    this.flushPlayback();
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.sendJson({ type: "hangup" });
      this.patch({ ending: true });
      this.later(() => this.finish("hangup", this.elapsed()), HANGUP_GRACE_MS);
    } else {
      this.finish("hangup", this.elapsed());
    }
  }

  // ── endings ─────────────────────────────────────────────────────────────
  private finish(reason: string, seconds: number, threadId?: string | null) {
    if (this.state.phase === "ended" || this.state.phase === "failed") return;
    this.flushPlayback();
    this.cues.stopLoop();
    this.patch({
      phase: "ended",
      ended: { reason, seconds: Math.max(0, Math.round(seconds)) },
      threadId: threadId ?? this.state.threadId,
      task: null,
    });
    this.cue("ended");
    this.closeSocket();
    this.stopCapture();
  }

  private fail(code: string, message: string) {
    if (this.state.phase === "ended" || this.state.phase === "failed") return;
    this.flushPlayback();
    this.cues.stopLoop();
    const seconds = this.state.liveSince != null ? this.elapsed() : 0;
    this.patch({
      phase: "failed",
      error: { code, message },
      ended: { reason: "error", seconds: Math.round(seconds) },
      task: null,
    });
    this.cue("failed");
    this.closeSocket();
    this.stopCapture();
  }

  /** Cues never play over the Bot's voice. */
  private cue(name: CueName) {
    const botSpeaking =
      this.state.botState === "bot_speaking" || this.botBuffered > 0.02;
    if (botSpeaking && !ALWAYS_CUES.includes(name)) return;
    void this.cues.load().then(() => this.cues.play(name));
  }

  private closeSocket() {
    const socket = this.socket;
    this.socket = null;
    if (socket && socket.readyState <= WebSocket.OPEN) socket.close(1000);
  }

  private stopCapture() {
    for (const track of this.options.stream.getTracks()) track.stop();
    this.sourceNode?.disconnect();
    this.captureNode?.disconnect();
    this.sourceNode = null;
    this.captureNode = null;
    this.micLevel = 0;
  }

  private later(fn: () => void, ms: number) {
    const timer = setTimeout(() => {
      this.timers.delete(timer);
      fn();
    }, ms);
    this.timers.add(timer);
  }

  /** Release everything; the AudioContext closes after the last cue. */
  dispose() {
    if (this.disposed) return;
    if (this.state.phase !== "ended" && this.state.phase !== "failed")
      this.hangup();
    this.disposed = true;
    for (const timer of this.timers) clearTimeout(timer);
    this.timers.clear();
    this.closeSocket();
    this.stopCapture();
    this.cues.stopLoop();
    document.removeEventListener("visibilitychange", this.keepRunning);
    this.playbackNode?.disconnect();
    this.sink?.disconnect();
    const { ctx } = this.options;
    ctx.onstatechange = null;
    // Let the "ended" cue finish before the context goes away.
    setTimeout(() => void ctx.close().catch(() => {}), 1200);
  }
}
