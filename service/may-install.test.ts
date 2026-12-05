import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setConfig } from "./next.ts";
import { MAY_INSTALL_KEY, lastRuns, mayInstallOf } from "./may-install.ts";

// layer 11f: Settings › Agents › Shepherdr may install and restart itself, agents.may_install: a space's own, off by
// default, as the guard's one decision reads it; the space's last run (the guard's guard-let.json) shown under it.
function withFile(d: any, fn: (path: string, dir: string) => void) {
  const dir = mkdtempSync(join(tmpdir(), "shep-11f-"));
  const was = process.env.SHEPHERDR_TASK_SETTINGS;
  const path = join(dir, "settings.json");
  process.env.SHEPHERDR_TASK_SETTINGS = path;
  try {
    writeFileSync(path, JSON.stringify(d));
    fn(path, dir);
  } finally {
    process.env.SHEPHERDR_TASK_SETTINGS = was;
    rmSync(dir, { recursive: true, force: true });
  }
}
const read = (path: string) => JSON.parse(readFileSync(path, "utf8"));
const shop = { id: "sp1", name: "shop", machine: null, folder: "/w/shop" };

test("off by default; on for one space only; off unsets it", () => {
  withFile({ spaces: { sp1: { folder: "/w/shop", name: "shop", agents: { reactions: false } } } }, (path, dir) => {
    const none = join(dir, "no-runs.json");
    expect(mayInstallOf(read(path), none)).toEqual({ spaces: {}, last: {} });
    setConfig("sp1", MAY_INSTALL_KEY, true, shop);
    expect(read(path).spaces.sp1.agents).toEqual({ reactions: false, may_install: true });
    expect(mayInstallOf(read(path), none).spaces).toEqual({ sp1: true });
    setConfig("sp1", MAY_INSTALL_KEY, null, shop);
    expect(read(path).spaces.sp1.agents).toEqual({ reactions: false });
    expect(() => setConfig("all", MAY_INSTALL_KEY, true)).toThrow("each space on its own");
    expect(() => setConfig("repo:/w/shop", MAY_INSTALL_KEY, true)).toThrow("each space on its own");
    expect(() => setConfig("sp1", MAY_INSTALL_KEY, "yes", shop)).toThrow();
    expect(() => setConfig("sp9", MAY_INSTALL_KEY, true, null)).toThrow();
    // never from a card: only the developer's own switch
    expect(() => setConfig("sp1", MAY_INSTALL_KEY, true, shop, { value: false } as any)).toThrow("from a card");
  });
});

test("each space's last run, the newest one", () => {
  const dir = mkdtempSync(join(tmpdir(), "shep-11f-let-"));
  try {
    const rec = join(dir, "guard-let.json");
    const at = new Date(2026, 11, 5, 14, 2).getTime();
    writeFileSync(rec, JSON.stringify({ runs: [{ at: at - 60000, command: "shepherdr update", space: "sp1", ran: ["install"] },
      { at, command: "systemctl --user restart shepherdr.service", space: "sp1", ran: ["service"] },
      { at, command: "shepherdr update", space: "sp2", ran: ["install"] }, { at, command: 7, space: "sp3" }, null] }));
    expect(lastRuns(rec)).toEqual({ sp1: "`systemctl --user restart shepherdr.service`, 5 Dec 14:02", sp2: "`shepherdr update`, 5 Dec 14:02" });
    writeFileSync(rec, "not json");
    expect(lastRuns(rec)).toEqual({});
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
