// Core rebuild layer 12 (docs/specs/layers/12-the-page.md), behind its switch: the page's socket over revisioned
// patches. A page joining with the revision it has (?rev=) resumes from it; one with none, or a stale one, gets the
// snapshot whole; a page already current is told so once; a slow tab is reset to the snapshot; the switch off sends
// what it sent before (service/quiet-tabs.test.ts pins that path).
import { expect, test } from "bun:test";
import { Live } from "./live.ts";
import { follow, type Feeding } from "../web/shared/patch.ts";

const live = (on = true) => new Live({ on() {} } as any, { on() {}, load: async () => ({}) } as any, () => null, "0", () => null, () => on);
const page = (rev?: string | null, buffered = () => 0) => {
  const got: any[] = [];
  return { got, ws: { readyState: 1, data: { who: "x", rev }, send: (t: string) => got.push(JSON.parse(t)), getBufferedAmount: buffered } as any };
};
const snap = (n: number) => ({ name: "demo", places: [{ id: "p1", chat: "p:p1" }],
  tasks: Array.from({ length: 200 }, (_, i) => ({ id: `t${i}`, title: `Task ${i}`, said: i === 1 ? `step ${n}` : "", prompt: "x".repeat(1000) })) });
const fed = (got: any[]) => got.filter((m) => m.type === "snapshot" || m.type === "patches" || m.type === "patch");
/** what a page builds from what it was sent, as kernel.ts does */
const build = (got: any[]) => {
  let have: { rev: string | null; snap: unknown } = { rev: null, snap: null };
  for (const m of fed(got)) {
    const f: Feeding = m.type === "snapshot" ? { type: "snapshot", rev: m.rev, json: JSON.stringify(m.snapshot) } : m;
    const next = follow(have, f);
    if (!next) throw new Error(`could not build on ${have.rev}`);
    have = next;
  }
  return have;
};

test("switched on: the snapshot with its revision, then steps that each name their base", () => {
  const l = live(), p = page();
  l.setSnapshot(snap(0));
  l.join(p.ws);
  for (let n = 1; n <= 3; n++) l.setSnapshot(snap(n));
  expect(fed(p.got).map((m) => m.type)).toEqual(["snapshot", "patches", "patches", "patches"]);
  const [first, ...rest] = fed(p.got);
  expect(rest.map((m) => m.steps[0].base)).toEqual([first.rev, rest[0].rev, rest[1].rev]);
  expect(build(p.got)).toEqual({ rev: l.feed.rev, snap: snap(3) });
});

test("a page back after a drop resumes from its revision: only what changed, and it is told it is current", () => {
  const l = live(), a = page();
  l.setSnapshot(snap(0));
  l.join(a.ws);
  const had = build(a.got);
  l.leave(a.ws);
  for (let n = 1; n <= 4; n++) l.setSnapshot(snap(n));
  const b = page(had.rev);
  l.join(b.ws);
  expect(fed(b.got).map((m) => m.type)).toEqual(["patches"]);
  expect(fed(b.got)[0].steps.length).toBe(4);
  // bytes on the reconnect: a small part of the snapshot
  expect(JSON.stringify(fed(b.got)[0]).length).toBeLessThan(JSON.stringify(snap(4)).length / 20);
  let have = had;
  have = follow(have, fed(b.got)[0])!;
  expect(have.snap).toEqual(snap(4));
  // nothing changed while it was gone: one empty step list, its "you are current", and nothing more after
  const c = page(have.rev);
  l.join(c.ws);
  expect(fed(c.got)).toEqual([{ type: "patches", rev: have.rev, steps: [] }]);
  l.message(c.ws, JSON.stringify({ type: "watch", chats: [], visible: true }));
  expect(fed(c.got).length).toBe(1);
});

test("a reload, or a revision from before a restart, gets the snapshot whole", () => {
  const before = live();
  before.setSnapshot(snap(0));
  const old = before.feed.rev;
  const l = live();
  l.setSnapshot(snap(0));
  for (const rev of [undefined, null, old, "junk"]) {
    const p = page(rev);
    l.join(p.ws);
    expect(fed(p.got).map((m) => m.type)).toEqual(["snapshot"]);
    expect(build(p.got).snap).toEqual(snap(0));
  }
});

test("two tabs keep their own revisions", () => {
  const l = live(), a = page(), b = page();
  l.setSnapshot(snap(0));
  l.join(a.ws);
  l.setSnapshot(snap(1));
  l.join(b.ws);
  l.setSnapshot(snap(2));
  expect(build(a.got)).toEqual(build(b.got));
  expect(build(a.got).snap).toEqual(snap(2));
});

test("a slow tab is skipped while its buffer is full, then caught up from its own revision, or reset to the snapshot", () => {
  const l = live();
  let full = false;
  const p = page(undefined, () => (full ? 2 << 20 : 0));
  l.setSnapshot(snap(0));
  l.join(p.ws);
  full = true;
  for (let n = 1; n <= 3; n++) l.setSnapshot(snap(n));
  expect(fed(p.got).length).toBe(1);
  full = false;
  l.setSnapshot(snap(4));
  expect(fed(p.got).map((m) => m.type)).toEqual(["snapshot", "patches"]);
  expect(fed(p.got)[1].steps.length).toBe(4);
  expect(build(p.got).snap).toEqual(snap(4));
  // far behind (more steps than the feed keeps): the snapshot whole
  full = true;
  for (let n = 5; n <= 80; n++) l.setSnapshot(snap(n));
  full = false;
  l.setSnapshot(snap(81));
  expect(fed(p.got).at(-1).type).toBe("snapshot");
  expect(build(p.got).snap).toEqual(snap(81));
});

test("a page that asks again (it lost a step) gets the snapshot whole", () => {
  const l = live(), p = page();
  l.setSnapshot(snap(0));
  l.join(p.ws);
  p.got.length = 0;
  l.message(p.ws, JSON.stringify({ type: "resync" }));
  expect(fed(p.got).map((m) => m.type)).toEqual(["snapshot"]);
});

test("switched off: a page with a revision still gets today's snapshot and patches, with no revision", () => {
  const l = live(false), p = page("whatever");
  l.setSnapshot(snap(0));
  l.join(p.ws);
  l.setSnapshot(snap(1));
  expect(fed(p.got).map((m) => m.type)).toEqual(["snapshot", "patch"]);
  expect(fed(p.got).every((m) => m.rev === undefined)).toBe(true);
});

test("the review's blocker: a slow tab catches up when its buffer drains, with no new change to carry it", () => {
  const l = live();
  let full = false;
  const p = page(undefined, () => (full ? 2 << 20 : 0));
  l.setSnapshot(snap(0));
  l.join(p.ws);
  full = true;
  l.setSnapshot(snap(1));
  expect(fed(p.got).length).toBe(1);
  // the same snapshot again (nothing new) and a heartbeat: still nothing could go
  l.setSnapshot(snap(1));
  l.message(p.ws, JSON.stringify({ type: "ping" }));
  expect(fed(p.got).length).toBe(1);
  // the socket drains: what it missed goes now, from its own revision
  full = false;
  l.drain(p.ws);
  expect(fed(p.got).map((m) => m.type)).toEqual(["snapshot", "patches"]);
  expect(build(p.got).snap).toEqual(snap(1));
});

test("the review's blocker: a send the socket dropped doesn't move the page's revision; the next goes from the one it has", () => {
  const l = live();
  let drop = false;
  const got: any[] = [];
  const ws = { readyState: 1, data: { who: "x" }, getBufferedAmount: () => 0, send: (t: string) => (drop ? 0 : (got.push(JSON.parse(t)), t.length)) } as any;
  l.setSnapshot(snap(0));
  l.join(ws);
  drop = true;
  l.setSnapshot(snap(1));
  drop = false;
  l.setSnapshot(snap(2));
  expect(fed(got).map((m) => m.type)).toEqual(["snapshot", "patches"]);
  expect(fed(got)[1].steps.length).toBe(2);
  expect(build(got).snap).toEqual(snap(2));
});
