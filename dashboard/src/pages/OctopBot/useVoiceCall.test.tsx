import { fireEvent, render, screen } from "@testing-library/react";
import {
  Link,
  MemoryRouter,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { VoiceCallHost, useVoiceCall } from "./useVoiceCall";

const engines: { opts: Record<string, unknown>; disposed: boolean }[] = [];

vi.mock("../../components/VoiceCall/callEngine", () => ({
  VoiceCallEngine: class {
    opts: Record<string, unknown>;
    disposed = false;
    constructor(opts: Record<string, unknown>) {
      this.opts = opts;
      engines.push(this);
    }
    start = () => Promise.resolve();
    dispose = () => {
      this.disposed = true;
    };
    getSnapshot = () => ({ callId: "call-1", threadId: "t-call" });
  },
}));

vi.mock("../../components/VoiceCall/VoiceCallOverlay", () => ({
  default: (props: { botName: string; onClose: () => void }) => (
    <div>
      <span>calling {props.botName}</span>
      <button onClick={props.onClose}>end call</button>
    </div>
  ),
}));

vi.mock("../../components/VoiceCall/useVoiceCallVoices", () => ({
  useVoiceCallVoices: () => ({
    data: [],
    reload: () => {},
    find: () => undefined,
  }),
}));

vi.mock("./CreditsWidgets", () => ({
  useRecharge: () => ({ recharge: async () => {}, opening: false }),
}));

vi.mock("../../utils/voiceCall/errors", async (load) => ({
  ...(await load<object>()),
  micPrecheck: () => null,
}));

vi.mock("../../api/modules/voiceCall", () => ({
  voiceCallApi: {
    botSettings: () =>
      Promise.resolve({ available: true, mode: "own_key", voice: null }),
    preferences: () => Promise.resolve({}),
  },
}));

vi.mock("../Chat/hooks/chatStore", () => ({
  invalidateHistory: () => {},
  emitSessionEvent: () => {},
}));

function Chat({ name }: { name: string }) {
  const entry = useVoiceCall({
    agentId: name,
    botName: `Bot ${name}`,
    botAvatar: null,
    threadId: "t-open",
    enabled: true,
  });
  return (
    <button disabled={!entry} onClick={entry?.onClick}>
      call {name}
    </button>
  );
}

function Where() {
  return <output>{useLocation().pathname}</output>;
}

function renderWorkspace(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <VoiceCallHost>
        <Routes>
          <Route path="/octop-bot/bots/a" element={<Chat name="a" />} />
          <Route path="/octop-bot/bots/b" element={<Chat name="b" />} />
          <Route path="/octop-bot/groups/g" element={<p>group</p>} />
          <Route path="*" element={null} />
        </Routes>
        <Where />
        <Link to="/octop-bot/bots/b">to b</Link>
        <Link to="/octop-bot/groups/g">to group</Link>
      </VoiceCallHost>
    </MemoryRouter>,
  );
}

async function dialFromA() {
  const button = await screen.findByRole("button", { name: "call a" });
  await vi.waitFor(() => expect(button).not.toBeDisabled());
  fireEvent.click(button);
  await screen.findByText("calling Bot a");
}

describe("VoiceCallHost", () => {
  beforeEach(() => {
    engines.length = 0;
    vi.stubGlobal(
      "AudioContext",
      class {
        resume = () => Promise.resolve();
        close = () => Promise.resolve();
      },
    );
    vi.stubGlobal("navigator", {
      ...navigator,
      mediaDevices: {
        getUserMedia: () => Promise.resolve({ getTracks: () => [] }),
      },
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  it("keeps the call and its bot while other chats open", async () => {
    renderWorkspace("/octop-bot/bots/a");
    await dialFromA();
    expect(engines[0].opts.agentId).toBe("a");

    fireEvent.click(screen.getByText("to b"));
    await screen.findByRole("button", { name: "call b" });
    expect(screen.getByText("calling Bot a")).toBeInTheDocument();

    fireEvent.click(screen.getByText("to group"));
    expect(screen.getByText("calling Bot a")).toBeInTheDocument();
    expect(engines).toHaveLength(1);
    expect(engines[0].disposed).toBe(false);

    // Ending it there leaves the user where they are.
    fireEvent.click(screen.getByText("end call"));
    expect(engines[0].disposed).toBe(true);
    expect(screen.queryByText("calling Bot a")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("/octop-bot/groups/g");
  });

  it("opens the transcript when the call ends in the same chat", async () => {
    renderWorkspace("/octop-bot/bots/a");
    await dialFromA();
    fireEvent.click(screen.getByText("end call"));
    expect(screen.getByRole("status")).toHaveTextContent(
      "/octop-bot/bots/a/t-call",
    );
  });

  it("ends the call when the workspace goes away", async () => {
    const view = renderWorkspace("/octop-bot/bots/a");
    await dialFromA();
    view.unmount();
    expect(engines[0].disposed).toBe(true);
  });
});
