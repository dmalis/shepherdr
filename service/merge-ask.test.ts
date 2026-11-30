import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { acceptBy } from "./actions.ts";
import { callerInode, callerOf, callerPids, inCore, psTable, type Proc } from "./caller.ts";
import { askerWords, mergeAskOf, receiptOf, receiptWords } from "../web/shared/merge-ask.ts";

// dmalis/shepherdr#274: who calls Shepherdr's service, from the process family (caller.ts), and what it tells herdr-task
// accept; a merge an agent asked the person for, and the receipt, as the app gets them. Made-up processes. A failure in
// the last test means upstream moved a seam the patch relies on.

// pid -> parent, session, argv[0]'s name: an agent terminal under herdr-core's holder, the person's own shell, the service
const PROCS: Record<number, Proc> = {
  2: { ppid: 1, sid: 2, name: "systemd" },
  11: { ppid: 2, sid: 11, name: "herdr-core" },
  20: { ppid: 11, sid: 20, name: "zsh" },
  22: { ppid: 20, sid: 20, name: "curl" },
  23: { ppid: 1, sid: 20, name: "curl" }, // double-forked out of the agent's shell
  31: { ppid: 2, sid: 31, name: "zsh" },
  32: { ppid: 31, sid: 31, name: "curl" },
  50: { ppid: 51, sid: 50, name: "a" }, 51: { ppid: 50, sid: 50, name: "b" },
};
const info = (p: number) => PROCS[p] ?? null;

test("#274: a caller that descends from herdr-core is an agent's, whatever its environment says", () => {
  expect(inCore(22, info)).toBe(true);
  expect(inCore(23, info)).toBe(true); // its parent gone: the terminal's session still names it
  expect(inCore(32, info)).toBe(false); // the person's own shell
  expect(inCore(11, info)).toBe(false); // the core itself isn't counted as its own caller
  expect(inCore(50, info)).toBeNull(); // a loop: can't be told
  expect(inCore(999, info)).toBeNull(); // a process it can't read
  expect(inCore(60, (p) => (p === 60 ? { ppid: 61, sid: 60, name: "zsh" } : null))).toBeNull(); // its parent can't be read
  expect(inCore(70, (p) => (p === 70 ? { ppid: 1, sid: 71, name: "x" } : null))).toBe(false); // its session leader gone
});

test("#274: macOS's ps listing", () => {
  const t = psTable("    1     0 /sbin/launchd\n  410     1 /opt/homebrew/bin/herdr-core hold --socket x\n  411   410 -zsh\n  412   411 curl -s http://127.0.0.1:7777\n");
  expect(t.get(410)?.name).toBe("herdr-core");
  expect(inCore(412, (p) => t.get(p) ?? null)).toBe(true);
});

test("#274: Linux's socket table names the caller's side of one loopback connection", () => {
  const head = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n";
  const line = (l: string, r: string, st: string, inode: string) => `   0: ${l} ${r} ${st} 00000000:00000000 00:00000000 00000000  1000        0 ${inode} 1 0 20 4 30 10 -1\n`;
  // caller 127.0.0.1:50000 -> service 127.0.0.1:7777 (0x1E61), and the service's own side
  const tcp = head + line("0100007F:C350", "0100007F:1E61", "01", "4242") + line("0100007F:1E61", "0100007F:C350", "01", "4343") + line("0100007F:C351", "0100007F:1E61", "06", "77");
  expect(callerInode([tcp], 50000, 7777)).toBe("4242");
  expect(callerInode([tcp], 50001, 7777)).toBeNull(); // not established
  const tcp6 = head + line("0000000000000000FFFF00000100007F:C352", "0000000000000000FFFF00000100007F:1E61", "01", "99");
  expect(callerInode([tcp, tcp6], 50002, 7777)).toBe("99");
});

test("#274: who called, and what herdr-task accept is told", () => {
  const agent = { pids: () => [22], agent: () => true }, person = { pids: () => [32], agent: () => false };
  const unread = { pids: () => [22], agent: () => null }, none = { pids: () => [], agent: () => false };
  expect(callerOf("local", 50000, 7777, agent)).toEqual({ agent: true, via: "terminal" });
  expect(callerOf("tailnet", 50000, 7777, agent)).toEqual({ agent: true, via: "terminal" }); // a Tailscale header sent from an agent's shell
  expect(callerOf("tailnet", 50000, 7777, person)).toEqual({ agent: false, via: "app" });
  expect(callerOf("local", 50000, 7777, person)).toEqual({ agent: false, via: "app" }); // the app opened on this machine
  // the reviewer's finding: what can't be told is never the person's yes
  expect(callerOf("local", 50000, 7777, unread)).toEqual({ agent: true, via: "terminal" });
  expect(callerOf("tailnet", 50000, 7777, unread)).toEqual({ agent: true, via: "terminal" });
  expect(callerOf("local", 50000, 7777, none)).toEqual({ agent: true, via: "terminal" }); // no process found over loopback
  expect(callerOf("local", undefined, 7777, person)).toEqual({ agent: true, via: "terminal" });
  expect(acceptBy(callerOf("local", 50000, 7777, none))).toEqual(["--by-agent"]);
  // through tailscaled (root: the person's browser on another device), no process here: the app's
  expect(callerOf("tailnet", 50000, 7777, none)).toEqual({ agent: false, via: "app" });
  expect(acceptBy({ agent: true, via: "terminal" })).toEqual(["--by-agent"]);
  expect(acceptBy({ agent: false, via: "app" })).toEqual(["--via", "app"]);
  expect(acceptBy({ agent: false, via: "terminal" })).toEqual([]);
  expect(acceptBy(undefined)).toEqual([]);
});

test.skipIf(process.platform !== "linux")("#274: the real caller of a loopback request is found by its pid", async () => {
  let seen: number[] = [];
  const srv = Bun.serve({ hostname: "127.0.0.1", port: 0, fetch(req, s) { seen = callerPids(s.requestIP(req)!.port, s.port!); return new Response("ok"); } });
  try {
    const child = Bun.spawn(["curl", "-s", `http://127.0.0.1:${srv.port}/`], { stdout: "pipe", stderr: "ignore" });
    expect(await new Response(child.stdout).text()).toBe("ok");
    await child.exited;
    expect(seen).toEqual([child.pid]);
  } finally { srv.stop(true); }
});

test("#274: a merge request and a receipt, as the app gets them and says them", async () => {
  const { enrich } = await import("./next.ts");
  const row = (id: number, x: any) => ({ ref: `APP-${id}`, id, title: "", folder: "/srv/app", machine: null, section: "ready", worktree: "/wt", x })
  const t = (id: number, status: string) => ({ id: `APP-${id}`, name: "", place: "sp1", status, state: status, on: "mini", created: "", age: "" })
  const ask = { id: "abcdef123456", by: "the Assistant", how: "accept", at: 5 }, receipt = { by: "person", via: "app", at: 9, commit: "a1b2c3d4e5" }
  const rows = [row(1, { merge_ask: ask }), row(2, { merge_ask: { id: "--yes" } }), row(3, { merge_ask: ask, receipt }), row(4, { receipt: { by: "root", via: "app" } })]
  const snap: any = { places: [{ id: "sp1", chat: "p:sp1", name: "app", machine: "mini" }], tasks: [t(1, "ready"), t(2, "ready"), t(3, "done"), t(4, "done")], machines: [] }
  const out: any = enrich(snap, { spaces: [{ id: "sp1", folder: "/srv/app", machine: null }], rows, archived: [], asked: () => null, reportOf: () => null, config: { plans: [], all: { agents: { Tasks: { agent: "claude" } } } } } as any)
  const by = (id: string) => out.tasks.find((x: any) => x.id === id)
  expect(by("APP-1").mergeAsk).toEqual(ask)
  expect(by("APP-2").mergeAsk).toBeUndefined() // not a request id
  expect(by("APP-3").mergeAsk).toBeUndefined() // done: no card
  expect(by("APP-3").receipt).toEqual(receipt)
  expect(by("APP-4").receipt).toBeUndefined()
  expect(mergeAskOf(null)).toBeNull();
  expect(receiptOf({ by: "person", via: "app", commit: "not a sha" })).toEqual({ by: "person", via: "app" });
  // the app's words name Shepherdr, never the Assistant
  expect(askerWords("the Assistant")).toBe("Shepherdr");
  expect(askerWords("its worker")).toBe("Its task agent");
  expect(askerWords("an agent")).toBe("An agent");
  // the time as the app writes one (web/src/states.ts timeWords, passed in): here a stand-in
  const at = 1_700_000_000_000, time = (x: number) => (x === at ? "14:02" : "21 Nov");
  expect(receiptWords({ by: "person", via: "app", at, commit: "a1b2c3d4e5" }, time)).toBe("Merged by you in the app · 14:02 · a1b2c3d");
  expect(receiptWords({ by: "person", via: "terminal", at: at - 1 }, time, false)).toBe("by you from your terminal · 21 Nov");
  expect(receiptWords({ by: "assistant", via: "chat", at }, time, false)).toBe("by Shepherdr · 14:02");
  expect(receiptWords({ by: "agent", via: "agent" }, time)).toBe("Merged by an agent");
  expect(receiptWords({ by: "setting", via: "setting" }, time)).toBe("Merged by its Merge setting");
  expect(receiptWords({ by: "github", via: "github" }, time)).toBe("Merged on GitHub");
  expect(receiptWords({ by: "outside", via: "outside" }, time)).toBe("Merged outside Shepherdr");  // review round 2: no pull request
  expect(receiptOf({ by: "outside", via: "outside" })).toEqual({ by: "outside", via: "outside" });
});

test("#274: the seams it relies on", () => {
  const main = readFileSync(join(import.meta.dir, "main.ts"), "utf8"), actions = readFileSync(join(import.meta.dir, "actions.ts"), "utf8");
  // the app's API route says who opened the connection; the accept passes it on
  expect(main).toMatch(/doAction\(await req\.json\(\)\.catch\(\(\) => null\), \(\) => callerOf\(via, port, PORT\)\)/);
  expect(main).toContain("const r = await act(hub, body, compat, who)");
  expect(actions).toContain('task(["accept", ref, ...visionPairArgs(b), ...acceptBy(who?.())], folder, machine)');
  // the card in the task's thread, and Not now through the settings request's action
  const tasks = readFileSync(join(import.meta.dir, "../web/plugins/tasks/client.tsx"), "utf8");
  expect(tasks).toContain("...mergeAskCards(t), ...handUpCards(snap, t)");
  expect(actions).toContain('task(["override", ref, "--request", id, b.yes ? "--yes" : "--no"], folder, machine)');
  // gate()'s pass says which way it came in, and the peer finder caller.ts reuses on macOS is still there
  expect(readFileSync(join(import.meta.dir, "auth.ts"), "utf8")).toMatch(/via: "tailnet"/);
  expect(readFileSync(join(import.meta.dir, "peer.ts"), "utf8")).toMatch(/export function darwinPids\(/);
});
