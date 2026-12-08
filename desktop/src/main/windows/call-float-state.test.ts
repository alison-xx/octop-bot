import assert from "node:assert/strict";
import { test } from "node:test";

import { sanitizeCallFloatState, shouldShowCallFloat } from "./call-float-state";

const portrait = "data:image/webp;base64,UklGRg==";

test("a call state from the page keeps only known, short, plain fields", () => {
  const state = sanitizeCallFloatState({
    name: " Chief \n",
    avatar: portrait,
    state: "bot_speaking",
    status: "正在说话",
    muted: true,
    canMute: true,
    startedAt: 1_765_000_000_000,
    working: "yes",
    dark: true,
    labels: { mute: "静音", unmute: "取消静音", hangup: "挂断", restore: "回到通话", working: "执行中" },
    extra: "dropped",
  });
  assert.deepEqual(state, {
    name: "Chief",
    avatar: portrait,
    state: "bot_speaking",
    status: "正在说话",
    muted: true,
    canMute: true,
    startedAt: 1_765_000_000_000,
    working: false,
    dark: true,
    labels: { mute: "静音", unmute: "取消静音", hangup: "挂断", restore: "回到通话", working: "执行中" },
  });
});

test("the portrait must be an inline image and the state a known one", () => {
  const state = sanitizeCallFloatState({
    name: "Chief",
    avatar: "https://example.com/a.webp",
    state: "<script>",
    startedAt: -5,
  });
  assert.equal(state?.avatar, null);
  assert.equal(state?.state, "connecting");
  assert.equal(state?.startedAt, null);
  assert.equal(state?.labels.hangup, "Hang up");
  assert.equal(sanitizeCallFloatState({ avatar: "data:text/html;base64,PGI+" })?.avatar, null);
  assert.equal(
    sanitizeCallFloatState({ avatar: `data:image/png;base64,${"A".repeat(500_000)}` })?.avatar,
    null,
  );
});

test("no call state ends the floating window", () => {
  assert.equal(sanitizeCallFloatState(null), null);
  assert.equal(sanitizeCallFloatState("call"), null);
});

test("the window shows when the main window is minimized, hidden or in the background", () => {
  assert.equal(shouldShowCallFloat({ visible: true, minimized: false, focused: true }), false);
  assert.equal(shouldShowCallFloat({ visible: true, minimized: false, focused: false }), true);
  assert.equal(shouldShowCallFloat({ visible: true, minimized: true, focused: false }), true);
  assert.equal(shouldShowCallFloat({ visible: false, minimized: false, focused: false }), true);
});
