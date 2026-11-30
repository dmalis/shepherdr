import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { configOf, repoOwn, reposOf, setConfig, spaceRepo } from "./next.ts";
import { repoOwnAt, spaceApplies, taskFacts } from "./applies.ts";
import { REPO_SECTIONS } from "./settings.ts";
import { relocateSettings } from "../core/host.js";

// SHEP-335: the settings that shape a task are the repo's it works in, not the space's that started it. The app lists the
// repos (with tasks or a space, per machine), sets their rows, and a space keeps only its Assistant's.
const pick = { agent: "claude", model: null, effort: null, fast: false, perm: null };
const codex = { agent: "codex", model: "gpt-5", effort: null, fast: false, perm: null };

function withFile(d: any, fn: (path: string) => void) {
  const dir = mkdtempSync(join(tmpdir(), "shep-335-"));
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

const spaces = [
  { id: "sproot", folder: "/", machine: null },
  { id: "spshop", folder: "/home/u/dev/shop/web", machine: null, git: { repo: "/home/u/dev/shop/.git" } },
  { id: "vm/sp9", folder: "/srv/api", machine: "vm" },
];
const tasks = [
  { on: "box", taskFolder: "/home/u/dev/shop" }, { on: "box", taskFolder: "/home/u/dev/shop" },
  { on: "vm", taskFolder: "/srv/api" }, { on: "box", taskFolder: "/home/u/dev/blog" },
];

test("the repos: where tasks work or a space sits, per machine, a subfolder on its repo, most tasks first", () => {
  const r = reposOf(spaces, tasks, "box");
  expect(r.map((x) => [x.key, x.spaces, x.tasks])).toEqual([
    ["/home/u/dev/shop", ["spshop"], 2], ["/home/u/dev/blog", [], 1], ["vm:/srv/api", ["vm/sp9"], 1], ["/", ["sproot"], 0]]);
  expect(spaceRepo(spaces[1])).toBe("/home/u/dev/shop");
  expect(spaceRepo(spaces[2])).toBe("vm:/srv/api");
});

test("a repo's rows: its own or Everywhere's; a space shows only its Assistant's as its own", () => {
  withFile({ everywhere: { tasks: { merge: "checks" } },
    repos: { "/home/u/dev/shop": { tasks: { merge: "auto" }, worker: codex }, "/old/gone": { tasks: { proof: false } } },
    spaces: { sproot: { folder: "/", coordinator: codex, tasks: { merge: "ask" } } } }, () => {
    const c = configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: ["sproot", "spshop"], secrets: [], plans: [], repos: reposOf(spaces, tasks, "box") });
    const shop = c.repos!.find((x) => x.key === "/home/u/dev/shop")!;
    expect([shop.merge, shop.agents.Tasks.agent, shop.own.sort()]).toEqual(["now", "codex", ["agents.Tasks", "merge"]]);
    const blog = c.repos!.find((x) => x.key === "/home/u/dev/blog")!;
    expect([blog.merge, blog.own]).toEqual(["checks", []]);
    // a repo in the file with no task or space now still shows, so it can be reset
    expect(c.repos!.find((x) => x.key === "/old/gone")).toMatchObject({ name: "gone", proof: false, own: ["proof"], tasks: 0 });
    // root: its own Assistant only; a task value it still holds isn't its own row any more
    expect(c.spaces.sproot.own).toEqual(["agents.Chats"]);
    // a file not moved yet: the space sitting on the folder still gives it its task settings
    expect(c.repos!.find((x) => x.key === "/")).toMatchObject({ merge: "done", own: ["merge"] });
  });
});

test("set a repo's row, a space's task row goes to its repo, Reset; a space's Assistant stays the space's", () => {
  withFile({ everywhere: { tasks: { merge: "checks" } }, spaces: { spshop: { folder: "/home/u/dev/shop", worker: codex, tasks: { proof: false } } } }, (path) => {
    const read = () => JSON.parse(readFileSync(path, "utf8"));
    // the first change to a repo takes along what the space on it still kept (a file not moved yet): nothing lost
    setConfig("repo:/home/u/dev/shop", "merge", "now", { id: "spshop", name: "shop", machine: null, repo: "/home/u/dev/shop" });
    expect(read().repos["/home/u/dev/shop"]).toEqual({ worker: codex, tasks: { proof: false, merge: "auto" } });
    expect(read().spaces.spshop).toEqual({ folder: "/home/u/dev/shop" });
    // a voice call's "merge right away for root": root's repo (its folder), never the space
    setConfig("sproot", "merge", "now", { id: "sproot", name: "root", machine: null, folder: "/", repo: "/" });
    expect(read().repos["/"]).toEqual({ tasks: { merge: "auto" } });
    expect(read().spaces.sproot).toBeUndefined();
    setConfig("sproot", "agents.Chats", codex, { id: "sproot", name: "root", machine: null, folder: "/", repo: "/" });
    expect(read().spaces.sproot).toMatchObject({ name: "root", coordinator: codex });
    expect(() => setConfig("repo:/home/u/dev/shop", "agents.Chats", codex)).toThrow("set per space");
    expect(() => setConfig("repo:__proto__", "merge", "now")).toThrow("isn't here any more");
    setConfig("repo:vm:/srv/api", "review", true);
    expect(read().repos["vm:/srv/api"]).toEqual({ tasks: { review_rounds: 1 } });
    setConfig("repo:/home/u/dev/shop", "merge", null);
    expect(read().repos["/home/u/dev/shop"].tasks).toEqual({ proof: false });
  });
});

test("moving the serving machine renames the repos' machines, as the spaces' ids", () => {
  const file = { repos: { "/home/u/shop": { tasks: { merge: "auto" } }, "vm:/srv/api": { tasks: { proof: false } }, "gone:/x": {} } };
  const toVm = (m: string | null) => (m === null ? "box" : m === "vm" ? null : m === "gone" ? undefined : m);
  expect(relocateSettings(file, toVm).repos).toEqual({ "box:/home/u/shop": { tasks: { merge: "auto" } }, "/srv/api": { tasks: { proof: false } } });
});

// dmalis/shepherdr#602, What applies here: a repo's rows say where each value comes from, as shepherdr-task merges the layers.
const rowsOf = (c: any, key: string) => Object.fromEntries(c.repos.find((x: any) => x.key === key).applies.map((r: any) => [r.id, r]));
const cfg = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: ["sproot", "spshop"], secrets: [], plans: [], repos: reposOf(spaces, tasks, "box") });

test("#602: a value set to the shipped default keeps its source; null inherits; false and 0 are values", () => {
  withFile({ everywhere: { tasks: { merge: "ask", proof: true, review_rounds: 2 } },
    repos: { "/home/u/dev/shop": { tasks: { merge: null, proof: false, review_rounds: 0 } } } }, () => {
    const shop = rowsOf(cfg(), "/home/u/dev/shop"), blog = rowsOf(cfg(), "/home/u/dev/blog");
    expect([blog.merge.value, blog.merge.from]).toEqual(["When I mark it as done", "everywhere"]);
    expect([blog.proof.value, blog.proof.from]).toEqual(["On", "everywhere"]);
    // null inherits Everywhere's; a repo's false and 0 are its own
    expect([shop.merge.value, shop.merge.from]).toEqual(["When I mark it as done", "everywhere"]);
    expect([shop.proof.value, shop.proof.from, shop.review.value, shop.review.from]).toEqual(["Off", "project", "Off", "project"]);
    // nothing set: Herdr's default, said so, with when each reaches a task
    expect([blog.decides.from, blog.ask_after.value, blog.ask_after.from, blog.ask_after.when]).toEqual(["default", "5 minutes", "default", "wait"]);
    // a base no one set is the folder's branch when a task's worktree is made, not when it is added
    expect([blog.merge.when, blog.base.when, blog.agent.when]).toEqual(["ready", "worktree", "launch"]);
  });
});

test("#602: an older setting's start command shows as its CLI, model and effort only, never in the config", () => {
  withFile({ everywhere: { worker: { argv: ["/opt/bin/codex", "-m", "gpt-5", "--secret-flag=tok123", "-c", "model_reasoning_effort=high"] } },
    repos: { "/home/u/dev/shop": { tasks: { final_check: true, review_records: false } } } }, () => {
    const c = cfg();
    const shop = rowsOf(c, "/home/u/dev/shop");
    expect([shop.agent.value, shop.agent.from, shop.agent.note]).toEqual(["Codex · gpt-5 · high", "everywhere", "From an older setting’s start command"]);
    expect(shop.agent.pick).toEqual({});
    expect(shop.agent.cmd).toEqual({ agent: "codex", model: "gpt-5", effort: "high" });
    expect(JSON.stringify(c)).not.toContain("tok123");
    expect(JSON.stringify(c)).not.toContain("/opt/bin");
    // Final check set to On where reviewer records are off: it never runs, said beside the choice
    expect([shop.final_check.value, shop.final_check.from, shop.final_check.note]).toEqual(["Off", "project", "Set to On. It needs reviewer records, which are off here"]);
  });
});

test("#602: another machine's repo by its own key, its older machine layer, and a partial agent pick merged by field", () => {
  withFile({ everywhere: { worker: { agent: "claude", model: "opus" }, tasks: { must_fix: "minor" } },
    machines: { vm: { tasks: { merge: "checks" } }, local: { tasks: { merge: "auto" } } },
    repos: { "vm:/srv/api": { worker: { effort: "high" } } } }, () => {
    const api = rowsOf(cfg(), "vm:/srv/api"), shop = rowsOf(cfg(), "/home/u/dev/shop");
    // its machine's older layer, never this machine's
    expect([api.merge.value, api.merge.from]).toEqual(["When all checks pass", "legacy"]);
    expect([shop.merge.value, shop.merge.from]).toEqual(["Right away", "legacy"]);
    // the repo's effort over Everywhere's agent and model, as shepherdr-task merges a pick (the editor's whole-pick overlay
    // shows Everywhere's here)
    expect([api.agent.value, api.agent.from, api.agent.note]).toEqual(["Claude Code · opus · high", "project", "Agent and model from Everywhere"]);
    expect([api.must_fix.value, api.must_fix.from]).toEqual(["Everything", "everywhere"]);
  });
});

test("#602: an older file's two spaces on one folder: a task gets its own space's rows, as shepherdr-task's repo_own", () => {
  const f = { spaces: { spa: { folder: "/r/old", tasks: { merge: "auto" } }, spb: { folder: "/r/old", tasks: { merge: "ask" } } } };
  const first = repoOwn(f, { key: "/r/old", spaces: ["spa", "spb"] });
  expect(first).toEqual({ tasks: { merge: "auto" } });
  const merge = (rows: any) => rows?.find((r: any) => r.id === "merge");
  expect(merge(spaceApplies(f, "/r/old", "/r/old", null, "spb", REPO_SECTIONS))).toMatchObject({ value: "When I mark it as done", from: "project" });
  // the folder's own rows already are the first space's; a "repos" entry wins over every space
  expect(spaceApplies(f, "/r/old", "/r/old", null, "spa", REPO_SECTIONS)).toBeUndefined();
  expect(spaceApplies({ ...f, repos: { "/r/old": {} } }, "/r/old", "/r/old", null, "spb", REPO_SECTIONS)).toBeUndefined();
  // another machine's spaces, keyed "<machine>/<id>" here: its task's own space by that id; one whose space isn't on the
  // folder gets the first one there that is, in the file's order (repo_own), never a space of this machine's
  const remote = { version: 1, spaces: { spa: { folder: "/r", tasks: { merge: "checks" } }, "vm/spa": { folder: "/r", tasks: { merge: "auto" } }, "vm/spb": { folder: "/r", tasks: { merge: "ask" } }, "vm/spc": { folder: "/x" } } };
  expect(merge(spaceApplies(remote, "vm:/r", "/r", "vm", "vm/spb", REPO_SECTIONS))).toMatchObject({ value: "When I mark it as done" });
  // its space isn't on the folder: the folder's rows, which are the first space there's
  expect(spaceApplies(remote, "vm:/r", "/r", "vm", "vm/spc", REPO_SECTIONS)).toBeUndefined();
  expect(repoOwnAt(remote, "vm:/r", "/r", "vm", null, REPO_SECTIONS)).toEqual({ tasks: { merge: "auto" } });
  expect(repoOwnAt(remote, "/r", "/r", null, null, REPO_SECTIONS)).toEqual({ tasks: { merge: "checks" } });
  // the project's rows take the same first space, even one with no task settings (Herdr's default then), never a
  // later one that has some; exact folder only
  const bare = { version: 1, spaces: { "vm/a": { folder: "/r" }, "vm/b": { folder: "/r", tasks: { merge: "auto" } }, "vm/c": { folder: "/r/sub", tasks: { merge: "checks" } } } };
  expect(repoOwnAt(bare, "vm:/r", "/r", "vm", null, REPO_SECTIONS)).toEqual({});
  withFile(bare, () => {
    const cfg = configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: codex }, spaces: [], secrets: [], plans: {} as any, repos: [{ key: "vm:/r", folder: "/r", machine: "vm", name: "r", spaces: ["vm/b"], tasks: 1 }] });
    expect(merge(cfg.repos?.find((r) => r.key === "vm:/r")?.applies)).toMatchObject({ value: "When I mark it as done", from: "default" });
    // the editor on the same page reads the same space: Herdr's default, not the later space's Right away
    expect(cfg.repos?.find((r) => r.key === "vm:/r")?.merge).toBe("done");
  });
});

test("#602: a project's change on an older file changes that one setting for every task, never another", () => {
  const scope = { id: "vm/b", name: "b", machine: "vm", folder: "/r", repo: "vm:/r" };
  const read = (path: string) => JSON.parse(readFileSync(path, "utf8"));
  // what a task in each space gets (shepherdr-task's repo_own with its own space)
  const gets = (f: any, space: string) => repoOwnAt(f, "vm:/r", "/r", "vm", space, REPO_SECTIONS).tasks ?? {};
  // its spaces differ (a task in vm/b starts with Proof off): Merge goes into each, vm/b's Proof stays off, no repo entry
  withFile({ spaces: { "vm/a": { folder: "/r" }, "vm/b": { folder: "/r", tasks: { merge: "auto", proof: false } } } }, (path) => {
    setConfig("repo:vm:/r", "merge", "checks", scope);
    const f = read(path);
    expect(f.repos?.["vm:/r"]).toBeUndefined();
    expect(gets(f, "vm/a")).toEqual({ merge: "checks" });
    expect(gets(f, "vm/b")).toEqual({ merge: "checks", proof: false });
    // the editor and the sheet still read the first space
    expect(repoOwnAt(f, "vm:/r", "/r", "vm", null, REPO_SECTIONS)).toEqual({ tasks: { merge: "checks" } });
  });
  // Reset: that row goes back to Everywhere's in each, the rest as it was
  withFile({ spaces: { "vm/a": { folder: "/r", tasks: { merge: "checks", proof: false } }, "vm/b": { folder: "/r", tasks: { merge: "auto", must_fix: "minor" } } } }, (path) => {
    setConfig("repo:vm:/r", "merge", null, scope);
    const f = read(path);
    expect(f.repos?.["vm:/r"]).toBeUndefined();
    expect(gets(f, "vm/a")).toEqual({ proof: false });
    expect(gets(f, "vm/b")).toEqual({ must_fix: "minor" });
  });
  // an agent pick goes in whole; the task settings stay each space's
  withFile({ spaces: { "vm/a": { folder: "/r" }, "vm/b": { folder: "/r", tasks: { proof: false } } } }, (path) => {
    setConfig("repo:vm:/r", "agents.Tasks", codex, scope);
    const f = read(path);
    expect([f.spaces["vm/a"].worker?.agent, f.spaces["vm/b"].worker?.agent, gets(f, "vm/b")]).toEqual(["codex", "codex", { proof: false }]);
  });
  // they agree: the settings move into a repo entry, as before (settings.ts repoLayer)
  withFile({ spaces: { "vm/a": { folder: "/r", tasks: { proof: false } }, "vm/b": { folder: "/r", tasks: { proof: false } } } }, (path) => {
    setConfig("repo:vm:/r", "merge", "checks", scope);
    expect(read(path).repos["vm:/r"]).toEqual({ tasks: { proof: false, merge: "checks" } });
  });
});

test("#602: the facts a task's record gives for its merge, its own speed, and a moved base", () => {
  const ready = taskFacts({ state: "ready", pr: { number: 3, needs_approval: true }, speed: "fast", base: "main", base_was: { base: "feat", at: 1 } });
  expect(ready).toMatchObject({ handedIn: true, needsApproval: true, ownAgent: { speedOrPerm: true }, baseMoved: true });
  expect(taskFacts({ state: "ready", auto_merge: "checks", pr: {} }).handedIn).toBeUndefined();
  // taken back from Ready: why, while it works again; never once it said ready again
  const back = { back: { at: 1, why: "its pull request doesn't name its issue on GitHub yet" } };
  expect(taskFacts({ state: "running", ...back }).backWhy).toBe("its pull request doesn't name its issue on GitHub yet");
  expect(taskFacts({ state: "ready", ...back }).backWhy).toBeUndefined();
});

test("both Claude Code and Codex review: on Everywhere or for a repo, kept when the Reviewer pick changes, off over a level below", () => {
  withFile({}, (path) => {
    const read = () => JSON.parse(readFileSync(path, "utf8"));
    const conf = () => configOf({ defaults: { Chats: pick, Tasks: pick, Reviews: pick } as any, spaces: [], secrets: [], plans: [], repos: reposOf(spaces, tasks, "box") });
    expect(conf().all.reviewBoth).toBe(false);
    setConfig("all", "reviewBoth", true);
    expect(read().everywhere.reviewer).toEqual({ agents: ["claude", "codex"] });
    expect(conf().all.reviewBoth).toBe(true);
    // picking the Reviewer's model keeps the list (shepherdr-task gives that pick to the reviewer on its CLI)
    setConfig("all", "agents.Reviews", codex);
    expect(read().everywhere.reviewer).toEqual({ ...codex, agents: ["claude", "codex"] });
    setConfig("all", "agents.Reviews", null);
    expect(read().everywhere.reviewer).toEqual({ agents: ["claude", "codex"] });
    // a repo turns it off for its own tasks; Reset goes back to Everywhere's
    setConfig("repo:/home/u/dev/shop", "reviewBoth", false);
    expect(read().repos["/home/u/dev/shop"].reviewer).toEqual({ agents: [] });
    let shop = conf().repos!.find((x) => x.key === "/home/u/dev/shop")!;
    expect([shop.reviewBoth, shop.own]).toEqual([false, ["reviewBoth"]]);
    setConfig("repo:/home/u/dev/shop", "reviewBoth", null);
    shop = conf().repos!.find((x) => x.key === "/home/u/dev/shop")!;
    expect([shop.reviewBoth, shop.own]).toEqual([true, []]);
    setConfig("all", "reviewBoth", false);
    expect(conf().all.reviewBoth).toBe(false);
  });
});
