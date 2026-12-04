// dmalis/shepherdr#601: a Reviewer switch that didn't take effect reaches the web's task while it works, not only once
// it says ready: shepherdr-task's brief_reviewer_fallback (the Reviewer line its brief kept, with its notice) becomes the
// row's and the snapshot's reviewerNotice, which the task page and What applies here show. Fake data: nothing runs.
import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { Compat } from "./compat.ts";

const said = "Reviewer: asked for Codex, runs on Claude Code instead, because Codex isn't signed in here.";

test("a working task carries its Reviewer notice into the snapshot; one that applied carries none", async () => {
  const { Model } = await import("./model.ts");
  const stored = [
    { id: 1, title: "Fix checkout", state: "running", brief_reviewer_fallback: { label: "Reviewer", text: "claude", notice: said } },
    { id: 2, title: "Tidy footer", state: "running" },
  ];
  const m = new Model({ terminals: new Map(), on: () => () => {} } as any, { put: () => {} } as any) as any;
  m.lists = new Map([[null, [{ slug: "shop", name: "shop", prefix: "SHOP", folder: "/srv/shop", machine: null, tasks: stored }]]]);
  m.value = () => undefined;
  let rows: any[] = [];
  m.onBuild = (b: any) => { rows = b.rows; };
  try { m.build(); } catch { /* the spaces half needs more of the service; the rows are made first */ }
  rows = rows.length ? rows : m.rows;
  if (m.settleTimer) clearTimeout(m.settleTimer);
  // both still running (no agent here: Needs you), neither ready
  expect(rows.map((r: any) => [r.title, r.section === "ready", r.reviewerNotice])).toEqual([["Fix checkout", false, said], ["Tidy footer", false, null]]);

  const c = new Compat() as any;
  c.terminalsAll = () => [];
  c.agents = { cached: () => null, fresh: () => ({ sel: null, words: "", label: "", effort: "" }) };
  c.assistantPick = () => null;
  c.shared = { value: () => undefined, set: async () => {} };
  c.host = "mini";
  const snap = c.snapshot({ host: "mini", user: "me", machines: [{ name: "mini", here: true, state: "connected" }], spaces: [{ id: "sp1", name: "shop", folder: "/srv/shop" }], sections: [], rows });
  const by = (name: string) => snap.tasks.find((t: any) => t.name === name);
  expect(by("Fix checkout").reviewerNotice).toBe(said);
  expect("reviewerNotice" in by("Tidy footer")).toBe(false);
});

// dmalis/shepherdr#920: what Herdr does instead this run (a fallback, a limit's wait, not reviewed) wins over the brief's
test("Herdr's own reviewer notice this run shows on the task; one from an earlier run doesn't", async () => {
  const { Model } = await import("./model.ts");
  const wait = "Reviewer: waits for its provider's limit (Out of allowance until 5:00 PM): Herdr starts the same reviewer again on its own at 17:00.";
  const stored = [
    { id: 1, title: "Fix checkout", state: "running", started: 100, review_notice: { text: wait, at: 200 },
      brief_reviewer_fallback: { label: "Reviewer", text: "claude", notice: said } },
    { id: 2, title: "Tidy footer", state: "running", started: 300, review_notice: { text: wait, at: 200 } },
  ];
  const m = new Model({ terminals: new Map(), on: () => () => {} } as any, { put: () => {} } as any) as any;
  m.lists = new Map([[null, [{ slug: "shop", name: "shop", prefix: "SHOP", folder: "/srv/shop", machine: null, tasks: stored }]]]);
  m.value = () => undefined;
  let rows: any[] = [];
  m.onBuild = (b: any) => { rows = b.rows; };
  try { m.build(); } catch { /* the spaces half needs more of the service; the rows are made first */ }
  rows = rows.length ? rows : m.rows;
  if (m.settleTimer) clearTimeout(m.settleTimer);
  expect(rows.map((r: any) => [r.title, r.reviewerNotice])).toEqual([["Fix checkout", wait], ["Tidy footer", null]]);
});

test("the seam: shepherdr-task keeps the brief's Reviewer line with its notice as brief_reviewer_fallback", () => {
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/settings.py"), "utf8");
  expect(py).toContain('t["brief_reviewer_fallback"] = reviewer');
  expect(py).toContain('lines[-1]["notice"] = notice');
  const fb = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/review_fallback.py"), "utf8");
  expect(fb).toContain('t.update(review_notice={"text": text, "at": now()})');
});
