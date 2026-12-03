import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// Layer 17a (docs/specs/layers/17a-presets.md): the page's older merge (next.ts levelOf) puts a scope's preset just
// below that scope's own values, as effective_settings.with_presets does. The expected values are
// web/shared/presets.cases.json's, written by hand and played by test/test_presets.py too.
const file = join(mkdtempSync(join(tmpdir(), "layer-17a-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");

const CASES = JSON.parse(readFileSync(join(import.meta.dir, "../web/shared/presets.cases.json"), "utf8"));
const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: CASES.repo, folder: CASES.repo, machine: null, name: "shop", spaces: ["sp1"], tasks: 1 };
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: ["sp1"], secrets: [], plans: [], repos: [repo] });
const read = () => JSON.parse(readFileSync(file, "utf8"));

// a case's key, as the page's level holds it, and its row id in own/byPreset
const FIELD: Record<string, [string, (v: any) => unknown]> = {
  "tasks.merge": ["merge", (v) => v],
  "tasks.proof": ["proof", (v) => v],
  "tasks.review_rounds": ["review", (v) => v],
  "tasks.vision_changes": ["vision_changes", (v) => v],
  "tasks.decides": ["decides", (v) => v],
  "tasks.preset": ["preset", (v) => v],
};
// the page's Merge words for the file's (next.ts MERGE)
const MERGE_FILE: Record<string, string> = { done: "ask", now: "auto" };
const valueOf = (lv: any, key: string) => key === "tasks.review_rounds" ? lv.rounds : key === "tasks.vision_changes" ? lv.visionChanges
  : key === "tasks.merge" ? MERGE_FILE[lv.merge] ?? lv.merge : lv[FIELD[key][0]];

for (const c of CASES.cases) {
  test(`17a: ${c.name}`, () => {
    writeFileSync(file, JSON.stringify(c.file));
    const r: any = config().repos!.find((x) => x.key === CASES.repo);
    for (const [key, value, source] of c.want) {
      const id = FIELD[key][0];
      expect([key, valueOf(r, key)]).toEqual([key, value]);
      // where it comes from: the repo's own (project), the older machine layer (legacy), a preset, or else below
      const from = r.own.includes(id) ? "project" : r.byPreset?.[id] ?? (r.older?.includes(id) ? "legacy" : "below");
      expect([key, from]).toEqual([key, ["everywhere", "default"].includes(source) ? "below" : source]);
    }
  });
}

test("17a: Apply sets the scope's preset and clears its own values for the preset's keys; Undo puts them back", () => {
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { proof: false, review_rounds: 1, merge: "ask", ask_after: 9 } } }));
  setConfig("all", "preset", { id: "live_product", apply: true });
  // its own Proof and Review rounds gave way to the preset's; an approval gate set here (Merge) and what the preset
  // doesn't name stay
  expect(read().everywhere.tasks).toEqual({ preset: "live_product", merge: "ask", ask_after: 9 });
  expect(config().all).toMatchObject({ preset: "live_product", proof: true, rounds: 2, merge: "done", byPreset: { proof: "live_product", review: "live_product" } });
  // Undo: the values it cleared, as they were, and no preset (what Apply answered)
  const undo = { applied: "live_product", preset: null, proof: false, review_rounds: 1 };
  setConfig("all", "preset", { undo });
  expect(read().everywhere.tasks).toEqual({ proof: false, review_rounds: 1, merge: "ask", ask_after: 9 });
  // a repo's: only that repo
  setConfig(`repo:${CASES.repo}`, "preset", { id: "live_product", apply: true });
  expect(read().repos[CASES.repo].tasks).toEqual({ preset: "live_product" });
  expect(read().everywhere.tasks).toEqual({ proof: false, review_rounds: 1, merge: "ask", ask_after: 9 });
  expect(() => setConfig("all", "preset", { id: "fast", apply: true })).toThrow("Not one of its choices.");
});

test("17a review: an Undo never overwrites a change made after Apply", () => {
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { proof: true } } }));
  const back = setConfig("all", "preset", { id: "live_product", apply: true }) as { undo: Record<string, unknown> };
  expect(back.undo).toEqual({ applied: "live_product", preset: null, proof: true });
  setConfig("all", "proof", false);   // the developer's newer change
  expect(() => setConfig("all", "preset", { undo: back.undo })).toThrow("changed after the preset was applied");
  expect(read().everywhere.tasks).toEqual({ preset: "live_product", proof: false });
});

test("17a review: a repo whose older spaces keep different task settings can't take a preset as one", () => {
  writeFileSync(file, JSON.stringify({ spaces: { a: { folder: "/r/two", tasks: { merge: "ask" } }, b: { folder: "/r/two", tasks: { merge: "decides" } } } }));
  expect(() => setConfig("repo:/r/two", "preset", { id: "live_product", apply: true })).toThrow("keep different task settings");
  expect(read().spaces.a.tasks).toEqual({ merge: "ask" });
  expect(read().spaces.b.tasks).toEqual({ merge: "decides" });
});

test("17a: Approvals (tasks.decides) is Auto unless set, and no preset sets it", () => {
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { preset: "live_product" } } }));
  expect(config().all).toMatchObject({ decides: "assistant" });
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { decides: "person", preset: "live_product" } } }));
  expect(config().all).toMatchObject({ decides: "person" });
});

test("17a: What applies here reads the same layers: a repo's preset, below the repo's own", () => {
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { review_rounds: 0 } }, repos: { [CASES.repo]: { tasks: { preset: "live_product", merge: "ask" } } } }));
  const rows = Object.fromEntries((config().repos!.find((x) => x.key === CASES.repo) as any).applies.map((r: any) => [r.id, r]));
  expect(rows.proof).toMatchObject({ value: "On", from: "live_product" });
  expect(rows.rounds).toMatchObject({ value: "2 rounds", from: "live_product" });
  expect(rows.merge).toMatchObject({ from: "project" });
  // nothing set: Shepherdr's defaults, Prototype's
  writeFileSync(file, JSON.stringify({}));
  const none = Object.fromEntries((config().repos!.find((x) => x.key === CASES.repo) as any).applies.map((r: any) => [r.id, r]));
  expect(none.proof).toMatchObject({ value: "Off", from: "default" });
  expect(none.merge).toMatchObject({ value: "On its own when checks pass", from: "default" });
  expect(none.decides).toMatchObject({ label: "Approvals", value: "Auto", from: "default" });
});

test("17: the preset preview says what Apply does, an approval gate inherited from Everywhere too", async () => {
  const { preview } = await import("../web/src/preset-row.tsx");
  const repoOf = () => config().repos!.find((x) => x.key === CASES.repo) as any;
  // Everywhere's explicit Changes to the vision file: any explicit value wins over a preset, so Apply keeps it
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { vision_changes: "merge" } } }));
  const before = repoOf();
  const shown = preview(before, (k) => before.own.includes(k), "live_product").changes.join("\n");
  setConfig(`repo:${CASES.repo}`, "preset", { id: "live_product", apply: true });
  const after = repoOf();
  expect([before.visionChanges, after.visionChanges]).toEqual(["merge", "merge"]);
  expect(shown).not.toContain("vision file");
  // what Apply does change, it says
  expect([before.proof, after.proof]).toEqual([false, true]);
  expect(shown).toContain("Proof: Off → On");
  // a gate nobody set: the preset's gate applies, and the preview says so
  writeFileSync(file, JSON.stringify({}));
  const none = repoOf();
  const said = preview(none, (k) => none.own.includes(k), "live_product").changes.join("\n");
  setConfig(`repo:${CASES.repo}`, "preset", { id: "live_product", apply: true });
  expect([none.visionChanges, repoOf().visionChanges]).toEqual(["merge", "accept"]);
  expect(said).toContain("Changes to the vision file");
});
