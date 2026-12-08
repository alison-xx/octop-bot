import { describe, expect, it } from "vitest";
import {
  hideVoiceCallTurns,
  parseVoiceCallCard,
  voiceCallKwargsFromEntry,
  voiceCallTurnId,
} from "./card";

const marker = (call: Record<string, unknown>) => ({
  id: "call:c1:0",
  metadata: { additional_kwargs: { octop_voice_call: call } },
});
const turn = (id: string, callId: string) => ({
  id,
  metadata: { additional_kwargs: { octop_voice_call_turn: callId } },
});

describe("parseVoiceCallCard", () => {
  it("reads the call metadata", () => {
    const card = parseVoiceCallCard(
      marker({
        call_id: "c1",
        seconds: 83,
        credits: 13.8,
        mode: "lynxce",
        voice: "Cherry",
        lines: [
          { role: "user", text: " 你好 " },
          { role: "bot", text: "你好呀" },
          { role: "bot", text: "  " },
          "junk",
        ],
      }),
    );
    expect(card).toEqual({
      callId: "c1",
      seconds: 83,
      mode: "lynxce",
      voice: "Cherry",
      lines: [
        { role: "user", text: "你好" },
        { role: "bot", text: "你好呀" },
      ],
    });
  });

  it("ignores ordinary and malformed messages", () => {
    expect(parseVoiceCallCard({})).toBeNull();
    expect(parseVoiceCallCard({ metadata: {} })).toBeNull();
    expect(parseVoiceCallCard(marker({ seconds: 3 }))).toBeNull();
    expect(
      parseVoiceCallCard({
        metadata: { additional_kwargs: { octop_voice_call: [] } },
      }),
    ).toBeNull();
  });
});

describe("hideVoiceCallTurns", () => {
  it("hides the sentences of a call whose card is drawn", () => {
    const messages = [
      { id: "before" },
      marker({ call_id: "c1", seconds: 10 }),
      turn("t1", "c1"),
      turn("t2", "c1"),
      turn("other", "c2"),
      { id: "after" },
    ];
    expect(hideVoiceCallTurns(messages).map((m) => m.id)).toEqual([
      "before",
      "call:c1:0",
      "other",
      "after",
    ]);
  });

  it("keeps everything when no card is present", () => {
    const messages = [turn("t1", "c1"), { id: "x" }];
    expect(hideVoiceCallTurns(messages)).toBe(messages);
    expect(voiceCallTurnId(messages[0])).toBe("c1");
  });
});

describe("voiceCallKwargsFromEntry", () => {
  it("accepts the fields on the history entry itself", () => {
    expect(
      voiceCallKwargsFromEntry({
        role: "assistant",
        octop_voice_call: { call_id: "c1" },
      }),
    ).toEqual({ octop_voice_call: { call_id: "c1" } });
    expect(voiceCallKwargsFromEntry({ octop_voice_call_turn: "c1" })).toEqual({
      octop_voice_call_turn: "c1",
    });
  });

  it("accepts them nested in additional_kwargs", () => {
    expect(
      voiceCallKwargsFromEntry({
        additional_kwargs: { octop_voice_call_turn: "c9", other: 1 },
      }),
    ).toEqual({ octop_voice_call_turn: "c9" });
  });

  it("returns null for plain messages", () => {
    expect(
      voiceCallKwargsFromEntry({ role: "user", content: "hi" }),
    ).toBeNull();
  });
});
