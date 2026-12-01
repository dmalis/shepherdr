import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setConfig } from "./next.ts";
import { CODEX_TRUST_KEY, codexTrustOf } from "./codex-trust.ts";

// dmalis/shepherdr#784: Settings › Agents › Trust task folders, agents.codex_trust_tasks: off by default, Everywhere's or
// a space's own, as shepherdr-task's codex_trust.py reads it.
function withFile(d: any, fn: (path: string) => void) {
  const dir = mkdtempSync(join(tmpdir(), "shep-784-"));
  const was = process.env.SHEPHERDR_TASK_SETTINGS;
  const path = join(dir, "settings.json");
  process.env.SHEPHERDR_TASK_SETTINGS = path;
  try {
    writeFileSync(path, JSON.stringify(d));
    fn(path);
  } finally {
    process.env.SHEPHERDR_TASK_SETTINGS = was;
    rmSync(dir, { recursive: true, force: true });
  }
}
const read = (path: string) => JSON.parse(readFileSync(path, "utf8"));
const shop = { id: "sp1", name: "shop", machine: null, folder: "/w/shop" };

test("Trust task folders: off by default, on for every space, off again unsets it", () => {
  withFile({ everywhere: { agents: { reactions: false } } }, (path) => {
    expect(codexTrustOf(read(path))).toEqual({ all: false, spaces: {} });
    setConfig("all", CODEX_TRUST_KEY, true);
    expect(read(path).everywhere.agents).toEqual({ reactions: false, codex_trust_tasks: true });
    expect(codexTrustOf(read(path)).all).toBe(true);
    setConfig("all", CODEX_TRUST_KEY, false);
    expect(read(path).everywhere.agents).toEqual({ reactions: false });
    expect(() => setConfig("all", CODEX_TRUST_KEY, "yes")).toThrow();
  });
});

test("Trust task folders: a space's own value, shown as its own, and Reset follows Everywhere again", () => {
  withFile({ everywhere: { agents: { codex_trust_tasks: true } }, spaces: { sp1: { folder: "/w/shop", name: "shop", alerts: "muted" } } }, (path) => {
    setConfig("sp1", CODEX_TRUST_KEY, false, shop);
    expect(read(path).spaces.sp1.agents).toEqual({ codex_trust_tasks: false });
    expect(codexTrustOf(read(path))).toEqual({ all: true, spaces: { sp1: false } });
    // the same as Everywhere's: it follows again, nothing kept as its own
    setConfig("sp1", CODEX_TRUST_KEY, true, shop);
    expect(read(path).spaces.sp1.agents).toBeUndefined();
    setConfig("sp1", CODEX_TRUST_KEY, false, shop);
    setConfig("sp1", CODEX_TRUST_KEY, null, shop);
    expect(read(path).spaces.sp1).toEqual({ folder: "/w/shop", name: "shop", alerts: "muted" });
    expect(() => setConfig("repo:/w/shop", CODEX_TRUST_KEY, true)).toThrow();
  });
});
