import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// dmalis/shepherdr#617 ("Switches are law"): Settings › Tasks' "Shepherdr may add" row (tasks.assistant_rounds) for
// Everything and each repo, as shepherdr-task reads it; What applies here's words for it, for who added a task's rounds
// and who set its own values; a hand-up's choices Herdr does itself. Made-up data. A failure in the last test means
// upstream moved a seam the patch relies on.
const file = join(mkdtempSync(join(tmpdir(), "fork-617-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { configOf, setConfig } = await import("./next.ts");
const { taskFacts } = await import("./applies.ts");
const { handUpOf } = await import("./wait-record.ts");
const { repoApplies, taskApplies, BUILT_IN } = await import("../web/shared/applies.ts");
const { addedWords, askWords, extraRoundsOf, whoSet } = await import("../web/shared/overrides.ts");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });
const byId = (rows: { id: string }[]) => Object.fromEntries(rows.map((r) => [r.id, r])) as any;

test("#730: Shepherdr may add is retired: its key is no longer set here, and a tasks write keeps it and Final check for tasks started before", () => {
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { merge: "checks", assistant_rounds: 2, final_check: true } }, repos: { "/r/shop": { tasks: { assistant_rounds: 0 } } } }));
  // read live by shepherdr-task for a task started before (landing.covers), never shown as a setting
  expect(config().all).not.toHaveProperty("assistantRounds");
  expect(config().all).not.toHaveProperty("finalCheck");
  for (const v of [2, 0, null]) expect(() => setConfig("all", "assistant_rounds", v)).toThrow();
  expect(() => setConfig("all", "final_check", true)).toThrow();
  // a tasks write at a layer keeps both, so a task started before keeps its allowance (review finding)
  setConfig("all", "review_not_green", "ask");
  expect(read().everywhere.tasks).toEqual({ merge: "checks", assistant_rounds: 2, final_check: true, review_not_green: "ask" });
  expect(read().repos["/r/shop"].tasks).toEqual({ assistant_rounds: 0 });
  setConfig("repo:/r/shop", "must_fix", "minor");
  expect(read().repos["/r/shop"].tasks).toEqual({ assistant_rounds: 0, must_fix: "minor" });
});

test("#640: the editor and What applies here resolve a repo through the same layers, the older machine one too", () => {
  const MERGE: Record<string, string> = { decides: "Your Assistant decides", done: "Ask the developer first", checks: "On its own when checks pass", now: "On its own when checks pass" };
  const same = () => {
    const r = config().repos![0]!;
    expect(MERGE[r.merge]).toBe(byId(r.applies!).merge.value);
    return r;
  };
  // the older machine layer (set before machine scope went) says checks; a repo Merge of its own, then Reset
  writeFileSync(file, JSON.stringify({ everywhere: {}, machines: { local: { tasks: { merge: "checks" }, coordinator: { agent: "codex" } } } }));
  expect(same()).toMatchObject({ merge: "checks", own: [] });
  setConfig("repo:/r/shop", "merge", "now");
  expect(same()).toMatchObject({ merge: "now", own: ["merge"] });
  setConfig("repo:/r/shop", "merge", null);
  const r = same();
  expect(r).toMatchObject({ merge: "checks", own: [] });
  expect(byId(r.applies!).merge.from).toBe("legacy");
  // only its task sections: an older layer's Assistant pick isn't the repo's
  expect(r.agents.Chats.agent).toBe("claude");
  // Everywhere's still shows Everywhere's own
  expect(config().all.merge).toBe("checks")   // #603: Prototype's, Shepherdr's default;
  // the editor's small print names the older layer for what it sets (Own reads `older`)
  expect(r.older).toEqual(["merge"]);
  // a pushed file names its machine with "here"
  writeFileSync(file, JSON.stringify({ here: "mini", everywhere: { tasks: { merge: "auto" } }, machines: { mini: { tasks: { merge: "checks" } }, local: { tasks: { merge: "auto" } } } }));
  expect(same()).toMatchObject({ merge: "checks" });
});

test("#640: a pick merged field by field, as shepherdr-task's settings_for does, in the editor and the sheet alike", () => {
  // Everywhere's Tasks agent and reviewer; the older machine layer sets only an effort, the repo only a model
  writeFileSync(file, JSON.stringify({ everywhere: { worker: { agent: "claude", model: "opus" }, reviewer: { agent: "codex", model: "gpt-5" } },
    machines: { local: { worker: { effort: "high" } } }, repos: { "/r/shop": { reviewer: { effort: "low", model: null } } } }));
  const r = config().repos![0]!;
  const rows = byId(r.applies!);
  expect(r.agents.Tasks).toMatchObject({ agent: "claude", model: "opus", effort: "high" });
  expect(rows.agent.value).toBe("Claude Code · opus · high");
  // null inherits, as shepherdr-task's update skips None
  expect(r.agents.Reviews).toMatchObject({ agent: "codex", model: "gpt-5", effort: "low" });
  expect(rows.reviewer.value).toBe("Codex · gpt-5 · low");
  expect(r.own).toEqual(["agents.Reviews"]);
  expect(r.older).toEqual(["agents.Tasks"]);
  // Everywhere's own level is unchanged: a whole pick
  expect(config().all.agents.Tasks).toMatchObject({ agent: "claude", model: "opus", effort: null });
});

test("#640: a repo that inherits Project vision Off from the older machine layer can turn it on with a path of its own", () => {
  writeFileSync(file, JSON.stringify({ everywhere: {}, machines: { local: { tasks: { vision: false } } } }));
  let r = config().repos![0]!;
  expect([r.vision, byId(r.applies!).vision.value, byId(r.applies!).vision.from, r.older]).toEqual([false, "Off", "legacy", ["vision"]]);
  // what the toggle sends then (vision-row.tsx): the path, not null, which would leave the older Off in place
  setConfig("repo:/r/shop", "vision", "VISION.md");
  r = config().repos![0]!;
  expect([r.vision, byId(r.applies!).vision.value, byId(r.applies!).vision.from]).toEqual(["VISION.md", "VISION.md", "project"]);
  const row = readFileSync(join(import.meta.dir, "../web/src/vision-row.tsx"), "utf8");
  expect(row).toContain("value: !on ? false : own(VISION_KEY) && !repo.older?.includes(VISION_KEY) ? null : path");
  const own = readFileSync(join(import.meta.dir, "../web/src/settings-source.tsx"), "utf8");
  expect(own).toContain("const id = k === 'review_rounds' || k === 'reviewers' ? 'review' : k");
  expect(own).toContain("?.older?.includes(id)");
  expect(own).toContain("'From this machine’s older setting'");
});

test("#643: the vision a task kept, and its own path, as taskFacts passes them on", () => {
  // take keeps "by" only when a layer set the path; none is Herdr's default
  expect(taskFacts({ vision: { state: "used", path: "docs/v.md", at: 5, by: "repo", copy: "/private/store/x.md", sha: "abc" } }).visionKept).toEqual({ path: "docs/v.md", by: "repo", state: "used" });
  expect(taskFacts({ vision: { state: "missing", path: "VISION.md", at: 5 } }).visionKept).toEqual({ path: "VISION.md", by: null, state: "missing" });
  // nothing kept, or not a kept copy: none
  for (const v of [undefined, null, "VISION.md", { state: "off", path: "VISION.md" }, { state: "used" }]) expect(taskFacts({ vision: v }).visionKept).toBeUndefined();
  expect(taskFacts({ set: { vision: false } }).set).toEqual({ vision: false });
  expect(taskFacts({ set: { vision: "part/VISION.md" } }).set).toEqual({ vision: "part/VISION.md" });
  expect(taskFacts({ set: { vision: "" } }).set).toBeUndefined();
});

test("#617: shepherdr-task's reading, the same as the app's: 0 to 3, anything else 0", () => {
  expect([extraRoundsOf(undefined), extraRoundsOf(0), extraRoundsOf(2), extraRoundsOf(3)]).toEqual([null, 0, 2, 3]);
  for (const bad of [4, 11, -1, "3", true, 1.5]) expect(extraRoundsOf(bad)).toBe(0);
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/overrides.py"), "utf8");
  expect(py).toContain('KEY = "assistant_rounds"');
  expect(py).toContain("MAX = 3");
  expect(py).toContain("isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX");
});

test("#617: What applies here: who added a task's rounds and who set its own values", () => {
  const l = (project: object, everywhere: object = {}) => ({ everywhere, legacy: {}, project });
  const project = repoApplies(l({ tasks: { review_rounds: 2, assistant_rounds: 2 } }));
  const f = taskFacts({ review_rounds_added: 2, round_grants: [{ by: "assistant", n: 1, of: 2, for: "a" }, { by: "person", how: "direct" }],
    set: { merge: "auto" }, overrides: { merge: { by: "person", how: "confirmed", asked_by: "the Assistant", words: "private words" } },
    override_asks: [{ id: "abcdef123456", field: "final_check", value: "off", by: "its worker", at: 5, words: "private too" }] });
  expect(JSON.stringify(f)).not.toContain("private");
  expect(addedWords(2, f.roundGrants)).toBe("1 added by Shepherdr (1 of 2), 1 added by you");
  expect(addedWords(3, f.roundGrants)).toBe("1 added before Shepherdr kept who added it, 1 added by Shepherdr (1 of 2), 1 added by you");
  const rows = byId(taskApplies(project, { repo: "/r/shop", ...f }, { status: "work" }));
  expect(rows.rounds.note).toContain("1 added by Shepherdr (1 of 2), 1 added by you");
  expect(rows.merge.note).toContain("Set by you, on its card, when Shepherdr asked");
  // the person's own words in an answer --final-check are theirs to see; an agent's never are
  const own = taskFacts({ set: { final_check: "off" }, overrides: { final_check: { by: "person", how: "direct", words: "Ship it, the parser is out of scope" } } });
  expect(byId(taskApplies(project, { repo: "/r/shop", ...own }, { status: "work" })).final_check.note).toContain("Set by you: “Ship it, the parser is out of scope”");
  expect(askWords(f.overrideAsks![0]!)).toBe("Final check to Off");
  expect(whoSet({ repo: "", overrides: { merge: { by: "triage", rule: "an outside issue's fix asks you first" } } }, "merge")).toBe("Set by Triage: an outside issue's fix asks you first");
  expect(BUILT_IN.filter((b) => b.issue === 617).map((b) => b.label)).toEqual(["Extra review rounds", "Changes to a task", "Triage’s fixes"]);
  // the app's words name Shepherdr, never the Assistant
  for (const b of BUILT_IN.filter((x) => x.issue === 617)) expect(b.words).not.toContain("Assistant");
});

test("layer 10b part 2 (#920): a worker's Proof request reaches the developer's card, and the Assistant's own value says so", () => {
  const l = (project: object) => ({ everywhere: {}, legacy: {}, project });
  const f = taskFacts({ set: { proof: "on", review: "off" },
    overrides: { proof: { by: "assistant", how: "own" }, review: { by: "assistant", how: "own" } },
    override_asks: [{ id: "abcdef123456", field: "proof", value: "off", by: "its worker", at: 5 }] });
  expect(f.overrideAsks!.map((r) => askWords(r))).toEqual(["Proof to Off"]);
  expect(whoSet({ repo: "", ...f }, "proof")).toBe("Set by Shepherdr");
  const rows = byId(taskApplies(repoApplies(l({})), { repo: "/r/shop", ...f }, { status: "work" }));
  expect(rows.proof.note).toContain("Set by Shepherdr");
  expect(rows.review.note).toContain("Set by Shepherdr");
});

test("#882: a Merge card says the Settings row's own words, and who asked more of the developer", () => {
  const ask = (value: string) => ({ id: "abcdef123456", field: "merge" as const, value, by: "its worker", at: 5 });
  expect(askWords(ask("decides"))).toBe("Merge to Your Assistant decides");
  expect(askWords(ask("ask"))).toBe("Merge to Ask the developer first");
  expect(askWords(ask("checks"))).toBe("Merge to On its own when checks pass");
  const by = (who: string) => taskFacts({ set: { merge: "ask" }, overrides: { merge: { by: who, how: "stricter", asked_by: "the Assistant" } } });
  expect(whoSet({ repo: "", ...by("assistant") }, "merge")).toBe("Set by Shepherdr: it asks more of you");
  expect(whoSet({ repo: "", ...by("agent") }, "merge")).toBe("Set by its task agent: it asks more of you");
  expect(whoSet({ repo: "", ...taskFacts({ set: { merge: "ask" }, overrides: { merge: { by: "agent", how: "direct" } } }) }, "merge")).toBeUndefined();
});

test("#617: a hand-up's choices Herdr does itself, only those it offers", () => {
  const u = handUpOf({ at: 1, what: "Review is used up: add a review round?", lead: "w1", choices: ["Add a review round", "Move it to a follow-up issue"],
    acts: { "Add a review round": "review_more", "Move it to a follow-up issue": "rm -rf", "Not offered": "final_check_off" } } as any);
  expect(u?.acts).toEqual({ "Add a review round": "review_more" });
});

test("#617: the seams: the card's choices, shepherdr-task's commands and the one call site of each", () => {
  const py = (f: string) => readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task", f), "utf8");
  expect(py("review_decide.py")).toContain('CHOICES = ("Add a review round"');
  expect(py("review_decide.py")).toContain('"Turn Final check off for it"');
  expect(py("cli.py")).toContain('cmd("override", overrides.cmd_override');
  expect(py("cli.py")).toContain('c.add_argument("--review-more"');
  expect(py("review_ledger.py")).toContain("overrides.keep_grant(t, overrides.plan(s, t, labels, wait, why))");
  const actions = readFileSync(join(import.meta.dir, "actions.ts"), "utf8");
  expect(actions).toContain('case "task-decide":');
  expect(actions).toContain('case "task-override":');
  const tasks = readFileSync(join(import.meta.dir, "../web/plugins/tasks/client.tsx"), "utf8");
  expect(tasks).toContain("...handUpCards(snap, t), ...overrideCards(t)]");
});
