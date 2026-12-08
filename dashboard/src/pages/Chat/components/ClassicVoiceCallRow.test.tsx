import { act, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ClassicVoiceCallRow from "./ClassicVoiceCallRow";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock("../../../api/modules/voiceCall", () => ({
  voiceCallApi: {
    voices: () =>
      Promise.resolve({
        voices: [{ id: "cherry", name: "Cherry", avatar_url: "/cherry.png" }],
      }),
  },
}));

vi.mock("../../../context/AgentContext", () => ({
  useAgent: () => ({
    activeAgent: { agent_id: "chief", name: "Chief", icon_name: "bot" },
    agents: [{ agent_id: "chief", name: "Chief", icon_name: "bot" }],
  }),
}));

describe("ClassicVoiceCallRow", () => {
  it("puts the expert's avatar beside the card and leaves the voice portrait out", async () => {
    const { container } = render(
      <ClassicVoiceCallRow
        botName="Chief"
        data={{
          callId: "c1",
          seconds: 14,
          mode: "",
          voice: "cherry",
          lines: [{ role: "bot", text: "我在呢" }],
        }}
      />,
    );
    const row = container.firstElementChild as HTMLElement;
    expect(row.className).toMatch(/assistantBubble/);
    expect(row.querySelector('[class*="avatarCol"]')).not.toBeNull();
    expect(
      row.querySelector('[class*="bubbleContent"] [data-voice-call="c1"]'),
    ).not.toBeNull();
    await act(async () => {});
    expect(screen.queryByTitle("Cherry")).toBeNull();
  });
});
