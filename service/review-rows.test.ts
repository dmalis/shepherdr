import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// fork #11 (dmalis/shepherdr): Review rounds and Must fix are back in the web app's Settings › Tasks, for Everything and
// each repo. The rows show and change what upstream's service and shepherdr-task already keep: tasks.review_rounds and
// tasks.must_fix, with core/settings.js's words. A failure here means upstream changed a seam the patch relies on.
const file = join(mkdtempSync(join(tmpdir(), "fork-11-")), "settings.json");
process.env.SHEPHERDR_TASK_SETTINGS = file;
const { Settings } = await import("./settings.ts");
const { configOf, setConfig } = await import("./next.ts");
const CORE: any = await import("../core/settings.js");

const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const repo = { key: "/r/shop", folder: "/r/shop", machine: null, name: "shop", spaces: [], tasks: 1 };
const read = () => JSON.parse(readFileSync(file, "utf8"));
const config = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: [repo] });

test("#11: the service's own rows keep their keys, words and values", () => {
  expect(CORE.ROUNDS).toEqual([[0, "Off"], [1, "1 round"], [2, "2 rounds"], [3, "3 rounds"]]);
  expect(CORE.MUST_FIX).toEqual([["blocker", "Blockers"], ["major", "Major and up"], ["minor", "Everything"]]);
  expect(CORE.DEFAULTS.tasks).toMatchObject({ review_rounds: 0, must_fix: "major" });
  expect(CORE.TASK_ROWS.filter(([, f]: any) => f === "review_rounds" || f === "must_fix")).toEqual([
    ["tasks", "review_rounds", "Review", CORE.ROUNDS], ["tasks", "must_fix", "Must fix", CORE.MUST_FIX]]);
  // the settings snapshot still sends both, Must fix only while there is a review
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { review_rounds: 2 } } }));
  const s = new Settings();
  s.start();
  const rows = s.sections("https://box/shepherdr/").find((x) => x.name === "Tasks" && x.level === "all")!.rows;
  expect(rows.find((r) => r.key === "tasks.review_rounds")).toMatchObject({ value: "2 rounds", options: ["Off", "1 round", "2 rounds", "3 rounds"] });
  expect(rows.find((r) => r.key === "tasks.must_fix")).toMatchObject({ value: "Major and up", options: ["Blockers", "Major and up", "Everything"] });
});

test("#11: shepherdr-task still reads the same keys and values", () => {
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/settings.py"), "utf8");
  expect(py).toContain('LEVELS = ["blocker", "major", "minor"]');
  expect(py).toMatch(/"review_rounds": 0, "must_fix": "major"/);
  expect(py).toContain('int(k.get("review_rounds") or 0)');
});

test("#11: Everything's and a repo's rounds and Must fix, set and Reset through the window's config path", () => {
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { merge: "checks" } } }));
  expect(config().all).toMatchObject({ review: false, rounds: 0, mustFix: "major" });
  setConfig("all", "review_rounds", 2);
  setConfig("all", "must_fix", "blocker");
  expect(read().everywhere.tasks).toEqual({ merge: "checks", review_rounds: 2, must_fix: "blocker" });
  expect(config().all).toMatchObject({ review: true, rounds: 2, mustFix: "blocker" });
  // a repo follows Everything until it sets its own
  expect(config().repos![0]).toMatchObject({ rounds: 2, mustFix: "blocker", own: [] });
  setConfig("repo:/r/shop", "review_rounds", 3);
  setConfig("repo:/r/shop", "must_fix", "minor");
  expect(read().repos["/r/shop"].tasks).toEqual({ review_rounds: 3, must_fix: "minor" });
  expect(config().repos![0]).toMatchObject({ review: true, rounds: 3, mustFix: "minor", own: ["review", "must_fix"] });
  // the switch and the rounds are one key: turning it off is 0 rounds, on again is upstream's one round
  setConfig("repo:/r/shop", "review", false);
  expect(config().repos![0]).toMatchObject({ review: false, rounds: 0 });
  setConfig("repo:/r/shop", "review", true);
  expect(config().repos![0]).toMatchObject({ review: true, rounds: 1 });
  // Reset: back to Everything's
  setConfig("repo:/r/shop", "review_rounds", null);
  setConfig("repo:/r/shop", "must_fix", null);
  expect(read().repos?.["/r/shop"]?.tasks).toBeUndefined();
  expect(config().repos![0]).toMatchObject({ rounds: 2, mustFix: "blocker", own: [] });
  // only the rows' own choices
  expect(() => setConfig("all", "review_rounds", 7)).toThrow();
  expect(() => setConfig("all", "review_rounds", "2")).toThrow();
  expect(() => setConfig("all", "must_fix", "nits")).toThrow();
  expect(read().everywhere.tasks).toEqual({ merge: "checks", review_rounds: 2, must_fix: "blocker" });
});

test("#11, #730 slice 4, #995: Tasks, Review and Merge and landing draw the rows in the task's life: Review's under Reviewers, then Landing's", () => {
  // the patch's call sites in upstream's Settings page: a release that reworks TaskRows can drop them in a clean merge
  const tsx = readFileSync(join(import.meta.dir, "../web/src/settings.tsx"), "utf8");
  expect(tsx).toContain("import { AskFirstRow, ReviewRows } from './review-rows.tsx'");
  const start = tsx.indexOf("\nfunction TaskRows(");
  expect(start).toBeGreaterThan(-1);
  const body = tsx.slice(start, tsx.indexOf("\n}\n", start));
  const at = (s: string) => body.indexOf(s);
  // #995, #603: Approvals and the Preset first on Tasks; Review and Merge and landing are their own pages, titled by the page
  const order = ["{part === 'Tasks' && <>", "<DecidesRow ", "<PresetRow ", "{title('starting')}", "<StartRows ", "<VisionRow ", "{title('working')}", '<Tgl label="Proof"', "{part === 'Review' && <>",
    "<Seg label={REVIEWERS_LABEL}", "<ReviewRows ", "{part === 'Merge and landing' && <>", '<Seg label="Merge"', "<AskFirstRow ", "<VisionChangesHere ", "{title('telling')}", "<Tgl label={DAILY_NOTE_LABEL}", "<AskAfterRow "]
  for (const s of order) expect(at(s)).toBeGreaterThan(-1);
  for (let i = 1; i < order.length; i++) expect(at(order[i]!)).toBeGreaterThan(at(order[i - 1]!));
  // the removed switches show nowhere
  expect(body).not.toContain("Review by a second agent");
  expect(body).not.toContain("Review by both Claude Code and Codex");
});

test("#588, #730 slice 4: the start and finish notes show as advice, since they only reach the agent's prompt", async () => {
  const { ADVICE } = await import("../web/shared/task-groups.ts");
  for (const k of ["start_notes", "finish_notes"] as const) expect(ADVICE[k]).toStartWith("Advice: ");
  expect(ADVICE.setup).toBeUndefined();   // a command Shepherdr runs, and stops the start when it fails: enforced
  const rows = readFileSync(join(import.meta.dir, "../web/src/start-rows.tsx"), "utf8");
  expect(rows).toContain("about={ADVICE[f] ? `${n.about} ${ADVICE[f]}` : n.about}");
  // shepherdr-task runs nothing for them: the notes go into the agents' starting prompts
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/settings.py"), "utf8");
  expect(py).toContain("nothing itself: the notes go into the agents' starting prompts");
});

test("#730: When review isn't fully green and Ask me first for, set and Reset for Everything and a repo, as shepherdr-task reads them", () => {
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { review_rounds: 1 } } }));
  expect(config().all).toMatchObject({ reviewNotGreen: "decides", askFirstFor: [] });
  setConfig("all", "review_not_green", "merge");
  setConfig("all", "ask_first_for", "billing, Billing,  public   API\ndatabase migrations");
  expect(read().everywhere.tasks).toEqual({ review_rounds: 1, review_not_green: "merge", ask_first_for: ["billing", "public API", "database migrations"] });
  expect(config().repos![0]).toMatchObject({ reviewNotGreen: "merge", askFirstFor: ["billing", "public API", "database migrations"], own: [] });
  // a repo's own: Ask me, and an empty list is "none here" over Everything's
  setConfig("repo:/r/shop", "review_not_green", "ask");
  setConfig("repo:/r/shop", "ask_first_for", []);
  expect(read().repos["/r/shop"].tasks).toEqual({ review_not_green: "ask", ask_first_for: [] });
  expect(config().repos![0]).toMatchObject({ reviewNotGreen: "ask", askFirstFor: [], own: ["review_not_green", "ask_first_for"] });
  setConfig("repo:/r/shop", "review_not_green", null);
  setConfig("repo:/r/shop", "ask_first_for", null);
  expect(read().repos?.["/r/shop"]?.tasks).toBeUndefined();
  // only the row's choices; at most 12 phrases
  for (const bad of ["sometimes", true, 1, ""]) expect(() => setConfig("all", "review_not_green", bad)).toThrow();
  expect(() => setConfig("all", "ask_first_for", Array.from({ length: 13 }, (_, i) => `p${i}`))).toThrow();
  expect(() => setConfig("all", "ask_first_for", 3)).toThrow();
  expect(read().everywhere.tasks.review_not_green).toBe("merge");
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/landing.py"), "utf8");
  expect(py).toContain(`NOT_GREEN_KEY, NOT_GREEN_LABEL = "review_not_green", "When review isn't fully green"`);
  expect(py).toContain('ASK_FIRST_KEY, ASK_FIRST_LABEL = "ask_first_for", "Ask me first for"');
  expect(py).toContain("ITEM_MAX, ITEMS_MAX = 120, 12");
});

test("#730: Ban risk, My Assistant decides by default (#603), set and Reset for Everything and a repo, as shepherdr-task reads it", () => {
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { review_rounds: 1 } } }));
  expect(config().all).toMatchObject({ banRisk: "decides" });   // #603: Prototype's
  expect(config().all.banRiskSet).toBeUndefined();
  setConfig("all", "ban_risk", "decides");
  expect(read().everywhere.tasks).toEqual({ review_rounds: 1, ban_risk: "decides" });
  expect(config().all).toMatchObject({ banRisk: "decides", banRiskSet: true });
  expect(config().repos![0]).toMatchObject({ banRisk: "decides", own: [] });
  // a repo's own Ask me over Everything's
  setConfig("repo:/r/shop", "ban_risk", "ask");
  expect(read().repos["/r/shop"].tasks).toEqual({ ban_risk: "ask" });
  expect(config().repos![0]).toMatchObject({ banRisk: "ask", own: ["ban_risk"] });
  setConfig("repo:/r/shop", "ban_risk", null);
  expect(read().repos?.["/r/shop"]?.tasks).toBeUndefined();
  setConfig("all", "ban_risk", null);
  expect(read().everywhere.tasks).toEqual({ review_rounds: 1 });
  // #801: Off, Everything's, and a repo's own Ask me over it
  setConfig("all", "ban_risk", "off");
  expect(read().everywhere.tasks).toEqual({ review_rounds: 1, ban_risk: "off" });
  expect(config().all).toMatchObject({ banRisk: "off", banRiskSet: true });
  setConfig("repo:/r/shop", "ban_risk", "ask");
  expect(config().repos![0]).toMatchObject({ banRisk: "ask", own: ["ban_risk"] });
  setConfig("repo:/r/shop", "ban_risk", null);
  setConfig("all", "ban_risk", null);
  for (const bad of ["sometimes", "merge", "Off", true, 1, ""]) expect(() => setConfig("all", "ban_risk", bad)).toThrow();
  const py = readFileSync(join(import.meta.dir, "../mods/tasks/bin/shepherdr_task/landing.py"), "utf8");
  expect(py).toContain('BAN_KEY, BAN_LABEL, BAN_DEFAULT = "ban_risk", "Ban risk", "decides"');   // #603
});
// dmalis/shepherdr#602, What applies here: the whole path, the stored task (shepherdr-task's JSON) through the model's row
// and enrich to the task page's rows, beside its repo's. A failure here means a seam the view relies on moved.
test("#602: a task's own seven rounds, its brief's kept rounds and Merge right away beside Waiting for proof", async () => {
  const { Model } = await import("./model.ts");
  const { enrich } = await import("./next.ts");
  const { taskApplies } = await import("../web/shared/applies.ts");
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { review_rounds: 3 } }, repos: { "/r/shop": { tasks: { review_rounds: 2, merge: "auto" } } } }));
  const argv = ["codex", "--no-daemon", "-m", "gpt-5", "-c", 'model_reasoning_effort="high"', "--dangerously-bypass-approvals-and-sandbox"];
  const stored = [
    { id: 1, title: "Seven", state: "ready", mode: "worktree", worktree: "/wt1", base: "main", set: { review_rounds: 7 },
      brief_review: { on: true, by: "repo", rounds: 2, rounds_by: "repo", final_check: false }, proof_held: true,
      agents: [{ argv, agent: "codex" }], review_reviewer: { agent: "claude", command: "env claude --permission-mode dontAsk" } },
    { id: 2, title: "Kept", state: "running", mode: "worktree", worktree: "/wt2", base: "main",
      brief_review: { on: true, by: "all", rounds: 3, rounds_by: "all", final_check: true, final_check_by: "task" },
      // dmalis/shepherdr#643: the vision it started with (vision.take), its path set by the repo then
      vision: { state: "used", path: "docs/v.md", at: 5, by: "repo", copy: "/store/.vision/x.md", sha: "abc" } },
    // said ready under "checks", the project's On its own since; waits for GitHub's approval
    { id: 3, title: "Approval", state: "ready", mode: "worktree", worktree: "/wt3", base: "main", auto_merge: "checks",
      pr: { number: 5, url: "u", needs_approval: true }, review_records: false, set: { final_check: "on" },
      brief_review: { on: true, by: "repo", rounds: 2, rounds_by: "repo" },
      // its pick edited after its last start: the next start takes it
      agents: [{ argv: ["claude", "--model", "opus"], agent: "claude", at: 100 }], effort: "low", pick_at: 200 },
    // queued on Codex before the project moved: its queue entry starts Codex
    { id: 4, title: "Queued", state: "queued", mode: "worktree", base: "main", queue: { argv: ["codex", "-m", "gpt-5", "--private-arg"] } },
  ];
  const m = new Model({ terminals: new Map(), on: () => () => {} } as any, { put: () => {} } as any) as any;
  m.lists = new Map([[null, [{ slug: "shop", name: "shop", prefix: "SHOP", folder: "/r/shop", machine: null, tasks: stored }]]]);
  m.value = () => undefined;
  try { m.build(); } catch { /* the spaces half needs more of the service; the rows are made first */ }
  if (m.settleTimer) clearTimeout(m.settleTimer);
  const t = (id: number, status: string) => ({ id: `SHOP-${id}`, name: "x", place: "sp1", status, state: status, on: "box", created: "", age: "", taskFolder: "/r/shop" });
  const snap: any = { places: [{ id: "sp1", chat: "p:sp1", name: "shop" }], tasks: [t(1, "ready"), t(2, "work"), t(3, "work"), t(4, "queued")], machines: [], needs: [] };
  const c = config();
  const out: any = enrich(snap, { spaces: [], rows: m.rows, archived: [], asked: () => null, reportOf: () => null, config: c } as any);
  const repo = c.repos!.find((r) => r.key === "/r/shop")!;
  const one = out.tasks[0], two = out.tasks[1];
  // by the folder it works in, on its machine; no launch command reaches the app
  expect(one.settings.repo).toBe("/r/shop");
  expect(JSON.stringify(out.tasks)).not.toContain("dontAsk");
  expect(JSON.stringify(out.tasks)).not.toContain("dangerously");
  expect(JSON.stringify(out.tasks)).not.toContain("private-arg");
  const rows = (x: any) => Object.fromEntries(taskApplies(repo.applies!, x.settings, x).map((r) => [r.id, r]));
  const a = rows(one), b = rows(two), c3 = rows(out.tasks[2]), d = rows(out.tasks[3]);
  expect(a.rounds).toMatchObject({ value: "7 rounds", from: "task", when: "round", usual: "2 rounds" });
  // Proof held it at ready: it was set to merge on its own (proof_hold.policy), which way isn't kept
  // its source isn't kept either, so today's is named (dmalis/shepherdr#640)
  expect(a.merge).toMatchObject({ value: "On its own when checks pass", from: "unknown", kept: true, usual: "On its own when checks pass, from This project", hold: "Waiting for proof" });
  // a restart starts its last command again: no next start promised
  expect(a.agent).toMatchObject({ value: "Codex · gpt-5 · high", from: "unknown", note: "A restart starts it the same way" });
  expect(a.agent.pending).toBeUndefined();
  expect(a.reviewer).toMatchObject({ value: "Claude Code", kept: true });
  // its merge as set when it said ready, beside what it waits on now; Final check off without reviewer records
  expect(c3.merge).toMatchObject({ value: "On its own when checks pass", from: "unknown", kept: true, usual: "On its own when checks pass, from This project", hold: "Merges once it's approved" });
  expect(c3.final_check).toMatchObject({ value: "Off", from: "task", note: "Set to On. It needs reviewer records, which are off for it" });
  expect(c3.agent).toMatchObject({ value: "Claude Code · opus", pending: "Next start: Claude Code · low" });
  expect(d.agent).toMatchObject({ value: "Codex · gpt-5", from: "unknown", kept: true, when: "queued" });
  // kept from its brief: Everywhere's 3 then, the repo's 2 now
  expect(b.rounds).toMatchObject({ value: "3 rounds", from: "everywhere", kept: true, usual: "2 rounds" });
  expect(b.final_check).toMatchObject({ value: "On", from: "task", kept: true });
  expect(b.merge.hold).toBeUndefined();
  // dmalis/shepherdr#643: who set its vision's path reaches the task and its sheet's facts alike; its copy's place never
  expect(two.vision).toEqual({ path: "docs/v.md", at: 5, by: "repo" });
  expect(two.settings.visionKept).toEqual({ path: "docs/v.md", by: "repo", state: "used" });
  expect(b.vision).toMatchObject({ value: "docs/v.md", from: "project", kept: true, usual: "VISION.md, from Default" });
  expect(JSON.stringify(out.tasks)).not.toContain("/store/.vision");
});
