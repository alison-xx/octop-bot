import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CallSnapshot, VoiceCallEngine } from "./callEngine";
import VoiceCallOverlay from "./VoiceCallOverlay";

const snapshot: CallSnapshot = {
  phase: "live",
  botState: "listening",
  muted: false,
  captions: [],
  voice: null,
  callId: "call-1",
  threadId: null,
  mode: null,
  maxSeconds: null,
  elapsedBase: 0,
  liveSince: 0,
  rtt: null,
  lastPongAt: 0,
  notice: null,
  error: null,
  ended: null,
  task: null,
  taskAnswered: false,
  interruptions: 0,
  ending: false,
};

function fakeEngine() {
  let state = snapshot;
  const listeners = new Set<() => void>();
  const set = (patch: Partial<CallSnapshot>) => {
    state = { ...state, ...patch };
    listeners.forEach((listener) => listener());
  };
  return {
    set,
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    getSnapshot: () => state,
    subscribeClock: () => () => {},
    levels: () => ({ mic: 0, bot: 0 }),
    elapsed: () => 12,
    hangup: vi.fn(() =>
      set({ phase: "ended", ended: { reason: "hangup", seconds: 12 } }),
    ),
    setMuted: vi.fn((muted: boolean) => set({ muted })),
    interrupt: vi.fn(),
    cancelTask: vi.fn(),
    confirmTask: vi.fn(),
    dispose: vi.fn(),
  };
}

let pipDoc: Document;
let frame: HTMLIFrameElement;
let pipClose: ReturnType<typeof vi.fn>;
let pageHide: (() => void) | null;

beforeEach(() => {
  // An iframe gives the small window's document a window of its own.
  frame = document.createElement("iframe");
  document.body.appendChild(frame);
  pipDoc = frame.contentDocument!;
  pageHide = null;
  pipClose = vi.fn();
  const pipWindow = {
    document: pipDoc,
    addEventListener: (type: string, listener: () => void) => {
      if (type === "pagehide") pageHide = listener;
    },
    close: pipClose,
  } as unknown as Window;
  window.documentPictureInPicture = {
    requestWindow: () => Promise.resolve(pipWindow),
  };
});

afterEach(() => {
  frame.remove();
  delete window.documentPictureInPicture;
});

async function minimizedCall() {
  const engine = fakeEngine();
  const onClose = vi.fn();
  render(
    <VoiceCallOverlay
      view={{ kind: "engine", engine: engine as unknown as VoiceCallEngine }}
      botName="Bot"
      botAvatar={null}
      findVoice={() => undefined}
      onClose={onClose}
      onRetry={vi.fn()}
      onOpenSettings={vi.fn()}
    />,
  );
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  await act(async () => {
    fireEvent.click(screen.getByTestId("voice-call-pip"));
  });
  expect(screen.queryByRole("dialog")).toBeNull();
  return { engine, onClose, mini: within(pipDoc.body) };
}

describe("VoiceCallOverlay small window", () => {
  it("hides the panel and backdrop while minimized, and the call carries on", async () => {
    const { engine, onClose, mini } = await minimizedCall();
    expect(document.body.querySelector('[aria-modal="true"]')).toBeNull();
    expect(mini.getByText("0:12")).toBeTruthy();

    fireEvent.click(
      mini.getByRole("button", { name: "voiceCall.pip.restore" }),
    );
    const dialog = screen.getByRole("dialog");
    const hangup = within(dialog).getByRole("button", {
      name: "voiceCall.hangup",
    });
    expect(hangup).toHaveFocus();
    expect(pipDoc.body.childElementCount).toBe(0);
    expect(engine.hangup).not.toHaveBeenCalled();
    expect(engine.dispose).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.click(hangup);
    expect(engine.hangup).toHaveBeenCalledTimes(1);
  });

  it("mutes from the small window and shows it on the panel", async () => {
    const { engine, mini } = await minimizedCall();
    fireEvent.click(mini.getByRole("button", { name: "voiceCall.mute" }));
    expect(engine.setMuted).toHaveBeenCalledWith(true);
    expect(
      mini
        .getByRole("button", { name: "voiceCall.unmute" })
        .getAttribute("aria-pressed"),
    ).toBe("true");

    fireEvent.click(
      mini.getByRole("button", { name: "voiceCall.pip.restore" }),
    );
    expect(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "voiceCall.unmute",
      }),
    ).toHaveAttribute("aria-pressed", "true");
  });

  it("closes the small window when the call ends from it", async () => {
    const { engine } = await minimizedCall();
    fireEvent.click(
      within(pipDoc.body).getByRole("button", { name: "voiceCall.hangup" }),
    );
    expect(engine.hangup).toHaveBeenCalledTimes(1);
    expect(pipClose).toHaveBeenCalled();
    // The panel comes back with the summary, then closes itself.
    expect(screen.getByRole("dialog")).toHaveAttribute("data-phase", "ended");
  });

  it("closes the small window when the call ends on its own", async () => {
    const { engine } = await minimizedCall();
    act(() =>
      engine.set({ phase: "ended", ended: { reason: "timeout", seconds: 12 } }),
    );
    expect(pipClose).toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toHaveAttribute("data-phase", "ended");
  });

  it("brings the panel back when the small window is closed, without hanging up", async () => {
    const { engine, onClose } = await minimizedCall();
    act(() => pageHide?.());
    expect(screen.getByRole("dialog")).toHaveAttribute("data-phase", "live");
    expect(engine.hangup).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe("VoiceCallOverlay status", () => {
  function renderCall() {
    const engine = fakeEngine();
    render(
      <VoiceCallOverlay
        view={{ kind: "engine", engine: engine as unknown as VoiceCallEngine }}
        botName="Bot"
        botAvatar={null}
        findVoice={() => undefined}
        onClose={vi.fn()}
        onRetry={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );
    return engine;
  }

  it("says it is hanging up and takes no second press meanwhile", () => {
    const engine = renderCall();
    act(() => engine.set({ ending: true, muted: true }));
    const dialog = within(screen.getByRole("dialog"));
    expect(
      dialog.getAllByText("voiceCall.status.ending").length,
    ).toBeGreaterThan(0);
    expect(
      dialog.getByRole("button", { name: "voiceCall.hangup" }),
    ).toBeDisabled();
    expect(
      dialog.getByRole("button", { name: "voiceCall.unmute" }),
    ).toBeDisabled();
  });

  it("shows no empty notice for a code it has no words for", () => {
    const engine = renderCall();
    act(() =>
      engine.set({
        notice: { code: "something_new", at: performance.now() },
      }),
    );
    const dialog = screen.getByRole("dialog");
    // Only the screen-reader status line remains.
    expect(
      within(dialog)
        .queryAllByRole("status")
        .filter((node) => !node.textContent),
    ).toHaveLength(0);
  });

  it("keeps focus in the call when the backdrop is clicked", () => {
    renderCall();
    const dialog = screen.getByRole("dialog");
    const backdrop = dialog.parentElement!;
    // Default prevented: the browser leaves focus where it was.
    expect(fireEvent.mouseDown(backdrop)).toBe(false);
    expect(fireEvent.mouseDown(dialog)).toBe(true);
  });
});

describe("VoiceCallOverlay without Picture-in-Picture", () => {
  function renderCall() {
    const engine = fakeEngine();
    render(
      <VoiceCallOverlay
        view={{ kind: "engine", engine: engine as unknown as VoiceCallEngine }}
        botName="Bot"
        botAvatar={null}
        findVoice={() => undefined}
        onClose={vi.fn()}
        onRetry={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );
    return engine;
  }

  it("minimizes into a small window in the page", () => {
    delete window.documentPictureInPicture;
    const engine = renderCall();
    fireEvent.click(screen.getByTestId("voice-call-pip"));
    expect(screen.queryByRole("dialog")).toBeNull();
    const restore = screen.getByRole("button", {
      name: "voiceCall.pip.restore",
    });
    expect(restore).toHaveFocus();
    expect(screen.getByText("0:12")).toBeInTheDocument();

    fireEvent.click(restore);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "voiceCall.pip.restore" }),
    ).toBeNull();
    expect(engine.hangup).not.toHaveBeenCalled();
  });

  it("falls back to the page when the browser refuses the window", async () => {
    window.documentPictureInPicture = {
      requestWindow: () => Promise.reject(new Error("no gesture")),
    };
    renderCall();
    await act(async () => {
      fireEvent.click(screen.getByTestId("voice-call-pip"));
    });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      screen.getByRole("button", { name: "voiceCall.pip.restore" }),
    ).toBeInTheDocument();
  });

  it("brings the panel back when the call ends while minimized", () => {
    delete window.documentPictureInPicture;
    const engine = renderCall();
    fireEvent.click(screen.getByTestId("voice-call-pip"));
    fireEvent.click(screen.getByRole("button", { name: "voiceCall.hangup" }));
    expect(engine.hangup).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("dialog")).toHaveAttribute("data-phase", "ended");
    expect(
      screen.queryByRole("button", { name: "voiceCall.pip.restore" }),
    ).toBeNull();
  });
});
