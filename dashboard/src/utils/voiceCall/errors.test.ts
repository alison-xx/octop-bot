import { describe, expect, it } from "vitest";
import {
  callErrorAction,
  callErrorKey,
  closeIsFinal,
  isOwnKeyError,
  micErrorKind,
  micPrecheck,
} from "./errors";

describe("call errors", () => {
  it("maps codes to messages, unknown codes to 'unavailable'", () => {
    expect(callErrorKey("VOICE_CALL_KEY_INVALID")).toBe(
      "voiceCall.errors.VOICE_CALL_KEY_INVALID",
    );
    expect(callErrorKey("SOMETHING_NEW")).toBe(
      "voiceCall.errors.VOICE_CALL_UNAVAILABLE",
    );
    expect(callErrorKey(null)).toBe("voiceCall.errors.VOICE_CALL_UNAVAILABLE");
  });

  it("offers top-up for credits and settings for the three key errors", () => {
    expect(callErrorAction("INSUFFICIENT_CREDITS")).toBe("topup");
    for (const code of [
      "VOICE_CALL_KEY_REQUIRED",
      "VOICE_CALL_KEY_INVALID",
      "VOICE_CALL_KEY_NO_BALANCE",
    ]) {
      expect(isOwnKeyError(code)).toBe(true);
      expect(callErrorAction(code)).toBe("settings");
    }
    expect(callErrorAction("NETWORK_ERROR")).toBe("retry");
    expect(callErrorAction("LYNXCE_ACCOUNT_REQUIRED")).toBeNull();
    expect(isOwnKeyError("NETWORK_ERROR")).toBe(false);
  });

  it("never retries auth, ownership, expired calls or a normal close", () => {
    expect([4001, 4003, 4404, 1000].every(closeIsFinal)).toBe(true);
    expect(closeIsFinal(1006)).toBe(false);
    expect(closeIsFinal(1011)).toBe(false);
  });
});

describe("microphone problems", () => {
  it("explains insecure pages before asking", () => {
    expect(
      micPrecheck({
        isSecureContext: false,
        hasMediaDevices: false,
        hasAudioWorklet: true,
      }),
    ).toBe("insecure");
    expect(
      micPrecheck({
        isSecureContext: true,
        hasMediaDevices: true,
        hasAudioWorklet: false,
      }),
    ).toBe("unsupported");
    expect(
      micPrecheck({
        isSecureContext: true,
        hasMediaDevices: true,
        hasAudioWorklet: true,
      }),
    ).toBeNull();
  });

  it("classifies getUserMedia rejections", () => {
    const err = (name: string) => Object.assign(new Error(name), { name });
    expect(micErrorKind(err("NotAllowedError"))).toBe("denied");
    expect(micErrorKind(err("NotFoundError"))).toBe("no_device");
    expect(micErrorKind(err("NotReadableError"))).toBe("busy");
    expect(micErrorKind(err("Weird"))).toBe("unknown");
    expect(micErrorKind("nope")).toBe("unknown");
  });
});
