import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { applyPreconfig, loadPreconfig, preconfigPaths } from "./enterprise-preconfig";
import { ServerChoiceStore } from "./server-choice";

const files = (map: Record<string, string>) => (path: string) => {
  if (!(path in map)) throw new Error("ENOENT");
  return map[path]!;
};

test("machine-wide locations per platform", () => {
  assert.deepEqual(preconfigPaths("win32", { ProgramData: "D:\\PD" }), [join("D:\\PD", "Octop Bot", "octop-enterprise.json")]);
  assert.deepEqual(preconfigPaths("darwin", {}), ["/Library/Application Support/Octop Bot/octop-enterprise.json"]);
  assert.deepEqual(preconfigPaths("linux", {}), ["/etc/octop-bot/octop-enterprise.json"]);
});

test("a valid file pins the company server, locked by default", () => {
  const read = files({ "/a": '\uFEFF{"server":"https://octop.corp.example/chat","name":" 示例公司 "}' });
  assert.deepEqual(loadPreconfig(["/missing", "/a"], read), {
    ok: true,
    preconfig: { server: "https://octop.corp.example", name: "示例公司", lock: true, path: "/a" },
  });
  const open = files({ "/b": '{"server":"http://10.0.0.5:8090","lock":false}' });
  assert.deepEqual(loadPreconfig(["/b"], open), {
    ok: true,
    preconfig: { server: "http://10.0.0.5:8090", name: null, lock: false, path: "/b" },
  });
  assert.equal(loadPreconfig(["/missing"], files({})), null);
});

test("broken files are reported and never applied", () => {
  const cases: Record<string, string> = {
    "/json": "{server:",
    "/array": "[]",
    "/insecure": '{"server":"http://octop.corp.example"}',
    "/cloud": '{"server":"https://bot.lynxce.cn"}',
    "/lock": '{"server":"https://octop.corp.example","lock":"yes"}',
  };
  for (const path of Object.keys(cases)) {
    const result = loadPreconfig([path], files(cases));
    assert.equal(result?.ok, false, path);
  }
});

test("locked always points at the company server; unlocked only on first launch", () => {
  const dir = mkdtempSync(join(tmpdir(), "preconfig-"));
  const store = new ServerChoiceStore(join(dir, "server.json"));
  const pre = { server: "https://octop.corp.example", name: null, lock: false, path: "/x" };
  assert.equal(applyPreconfig(store, pre, true), "https://octop.corp.example");
  store.select(null);
  assert.equal(applyPreconfig(store, pre, false), null);
  assert.equal(applyPreconfig(store, { ...pre, lock: true }, false), "https://octop.corp.example");
  assert.equal(store.load().current, "https://octop.corp.example");
});
