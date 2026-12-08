import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("the floating call window renders text with textContent and only fixed SVG markup", () => {
  const source = readFileSync(new URL("./call.ts", import.meta.url), "utf8");
  // innerHTML is used only for the built-in icons, never for page-supplied text.
  for (const line of source.split("\n").filter((l) => l.includes("innerHTML")))
    assert.match(line, /innerHTML = icon\(/);
  assert.match(source, /name\.textContent = state\.name/);
  assert.match(source, /status\.textContent = state\.status/);
});
