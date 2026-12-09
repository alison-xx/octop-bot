import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TASK_FOLD_MS, VoiceCallEngine } from "./callEngine";

/** Just enough AudioContext for the constructor (cue gain node). */
function fakeCtx() {
  return {
    sampleRate: 48000,
    destination: {},
    createGain: () => ({ gain: { value: 0 }, connect: () => {} }),
  } as unknown as AudioContext;
}

/** The engine's private socket plumbing, driven directly. */
interface Internals {
  socket: {
    readyState: number;
    send: (data: string) => void;
    close: () => void;
  } | null;
  onFrame(text: string): void;
  patch(next: object): void;
}

function makeEngine() {
  const engine = new VoiceCallEngine({
    agentId: "a1",
    ctx: fakeCtx(),
    stream: { getTracks: () => [] } as unknown as MediaStream,
  });
  const internals = engine as unknown as Internals;
  const send = vi.fn();
  internals.socket = { readyState: WebSocket.OPEN, send, close: () => {} };
  internals.patch({ phase: "live" });
  const frame = (value: object) => internals.onFrame(JSON.stringify(value));
  return { engine, send, frame };
}

const taskFrame = (status: string, extra: object = {}) => ({
  type: "task",
  task_id: "t1",
  status,
  title: "Email the report",
  step: "",
  summary: "",
  ...extra,
});

describe("VoiceCallEngine tasks", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows the task frame and replaces it on each update", () => {
    const { engine, frame } = makeEngine();
    expect(engine.getSnapshot().task).toBeNull();
    frame(taskFrame("running", { step: "Searching the web" }));
    expect(engine.getSnapshot().task).toEqual({
      id: "t1",
      status: "running",
      title: "Email the report",
      step: "Searching the web",
      summary: "",
    });
    frame(taskFrame("confirm", { summary: "Send email" }));
    expect(engine.getSnapshot().task).toMatchObject({
      status: "confirm",
      summary: "Send email",
    });
  });

  it("ignores an unknown status", () => {
    const { engine, frame } = makeEngine();
    frame(taskFrame("running"));
    frame(taskFrame("paused"));
    expect(engine.getSnapshot().task?.status).toBe("running");
  });

  it("folds a finished task after a while unless a newer frame replaced it", () => {
    const { engine, frame } = makeEngine();
    frame(taskFrame("done", { summary: "Sent." }));
    vi.advanceTimersByTime(TASK_FOLD_MS - 100);
    expect(engine.getSnapshot().task?.status).toBe("done");
    vi.advanceTimersByTime(200);
    expect(engine.getSnapshot().task).toBeNull();

    frame(taskFrame("failed"));
    vi.advanceTimersByTime(TASK_FOLD_MS / 2);
    frame(taskFrame("running", { task_id: "t2" }));
    vi.advanceTimersByTime(TASK_FOLD_MS);
    expect(engine.getSnapshot().task).toMatchObject({
      id: "t2",
      status: "running",
    });
  });

  it("sends cancel and confirm once per task frame", () => {
    const { engine, send, frame } = makeEngine();
    engine.cancelTask();
    expect(send).not.toHaveBeenCalled();

    frame(taskFrame("running"));
    engine.cancelTask();
    engine.cancelTask();
    expect(engine.getSnapshot().taskAnswered).toBe(true);

    frame(taskFrame("confirm", { summary: "Send email" }));
    expect(engine.getSnapshot().taskAnswered).toBe(false);
    engine.confirmTask(true);
    engine.confirmTask(false);

    frame(taskFrame("confirm", { summary: "Send email" }));
    engine.confirmTask(false);
    expect(send.mock.calls.map(([data]) => JSON.parse(data))).toEqual([
      { type: "task.cancel" },
      { type: "task.confirm", approve: true },
      { type: "task.confirm", approve: false },
    ]);
  });

  it("clears the task when the call ends", () => {
    const { engine, frame } = makeEngine();
    frame(taskFrame("running"));
    frame({ type: "ended", reason: "hangup", seconds: 12 });
    expect(engine.getSnapshot().phase).toBe("ended");
    expect(engine.getSnapshot().task).toBeNull();
  });
});

describe("VoiceCallEngine hang-up", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("marks the call as ending until the server closes it, and sends once", () => {
    const { engine, send } = makeEngine();
    engine.hangup();
    engine.hangup();
    const hangups = send.mock.calls.filter(([data]) =>
      String(data).includes('"hangup"'),
    );
    expect(hangups).toHaveLength(1);
    expect(engine.getSnapshot()).toMatchObject({ phase: "live", ending: true });
    vi.advanceTimersByTime(2_000);
    expect(engine.getSnapshot().phase).toBe("ended");
  });
});
