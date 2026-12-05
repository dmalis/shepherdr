import { expect, test } from "bun:test";
import { lastWords, nextWords, scheduleAgentArgs, scheduleId, scheduleOf, schedulesOf, warningsOf, whenWords, catalogOf } from "./next.ts";

test("a schedule says when it runs in words", () => {
  expect(whenWords({ every: { kind: "every", text: "mondays 9:00" } })).toBe("Mondays 9:00");
  expect(whenWords({ on: ["merged"] })).toBe("When a task is merged");
  expect(whenWords({ every: { kind: "once", at: "2026-11-27 09:00", text: "once fri 9:00" } })).toBe("Once · Fri 27 Nov 9:00");
  expect(whenWords({ every: { text: "every 30 minutes" }, on: ["checks-fail"] })).toBe("Every 30 minutes, When checks fail");
});

test("when it runs next, and how its last run ended", () => {
  const now = new Date(2026, 10, 22, 10, 0).getTime();
  expect(nextWords(now + 12 * 60_000, now)).toBe("in 12 min");
  expect(nextWords(now + 9 * 3_600_000, now)).toBe("in 9h");
  expect(nextWords(new Date(2026, 10, 23, 7, 30).getTime(), now)).toBe("tomorrow 7:30");
  expect(nextWords(now + 7 * 86_400_000, now)).toBe("in 7 days");
  expect(nextWords(now - 1, now)).toBe("");
  expect(lastWords({ runs: [{ at: new Date(2026, 10, 22, 9, 0).getTime(), ended: "nothing" }] }, now)).toBe("today 9:00 · nothing to do");
  expect(lastWords({}, now)).toBe("");
});

test("a schedule's id carries its machine, folder and own id, and nothing else passes", () => {
  const id = scheduleId({ machine: "vm", folder: "/home/x/shop", id: 3 });
  expect(scheduleOf(id)).toEqual({ machine: "vm", folder: "/home/x/shop", id: "3" });
  expect(scheduleOf(scheduleId({ machine: null, folder: "/a", id: 1 }))).toEqual({ machine: null, folder: "/a", id: "1" });
  expect(scheduleOf("vm|relative|1")).toBeNull();
  expect(scheduleOf("vm|/a|1; rm -rf")).toBeNull();
});

test("schedules sit under the space they were made for, else the one in their folder, else Everything", () => {
  const spaces = [{ id: "home", folder: "/home/x", machine: null }, { id: "sp1", folder: "/home/x/shop", machine: null }, { id: "vm/sp2", folder: "/srv/garden", machine: "vm" }];
  const out = schedulesOf([
    { id: 1, title: "Dependency check", prompt: "Check", folder: "/home/x/shop", machine: null, every: { text: "mondays 9:00" }, paused: false },
    { id: 2, title: "Morning brief", prompt: "Tell me", folder: "/home/x/shop", machine: null, space: "home", paused: true },
    { id: 1, title: "Water", prompt: "", folder: "/srv/garden", machine: "vm", space: "sp2", every: { kind: "once", at: "2026-11-27 09:00" } },
    { id: 9, title: "Lost", prompt: "", folder: "/nowhere", machine: null },
  ], spaces, "home", () => undefined);
  expect(out.sp1!.map((a) => [a.name, a.on, a.when])).toEqual([["Dependency check", true, "Mondays 9:00"]]);
  expect(out.home!.map((a) => [a.name, a.on])).toEqual([["Morning brief", false], ["Lost", true]]);
  expect(out["vm/sp2"]![0]!.once).toBe(true);
});

// dmalis/shepherdr#754: a provider's stop reaches the app from the list, and an older list's marker alone counts too
test("a schedule its provider stopped carries the stop, whose agent and since when", () => {
  const out = schedulesOf([
    { id: 1, title: "Nightly", folder: "/a", paused: true, provider_stop: { at: 5, by: "limit", why: "Out of allowance", task: "A-1", agent: "claude" },
      last_error: { at: 5, kind: "provider", message: "Paused after the provider stopped a run. Out of allowance" } },
    { id: 2, title: "Old", folder: "/a", paused: true, last_error: { at: 7, kind: "provider", message: "Paused after the provider stopped a run. x" } },
    { id: 3, title: "Hand", folder: "/a", paused: true },
    { id: 4, title: "Codex", folder: "/a", paused: true, provider_stop: { at: 9, by: "error", why: "Signed out: codex login", agent: "codex" } },
  ], [], "home", () => undefined).home!;
  expect(out.map((a) => a.stop)).toEqual([
    { at: 5, limit: true, agent: "Claude Code", why: "Out of allowance" }, { at: 7, limit: false }, undefined,
    { at: 9, limit: false, agent: "Codex", why: "Signed out: codex login" },
  ]);
});

// dmalis/shepherdr#1098: who paused a schedule and since when reaches its row from the list, as schedule_pause.py reads it
test("a paused schedule's row says who paused it, since when, and whether its space is open", () => {
  const spaces = [{ id: "sp1", folder: "/a", machine: null }, { id: "sp2", folder: "/b", machine: null }];
  const rows = schedulesOf([
    { id: 1, title: "Hand", folder: "/a", space: "sp1", paused: true, paused_by: { by: "you", at: 5 } },
    { id: 2, title: "Agent", folder: "/a", space: "sp1", paused: true, paused_by: { by: "agent", at: 6 } },
    { id: 3, title: "Old", folder: "/a", space: "sp1", paused: true },
    { id: 4, title: "Install", folder: "/a", space: "sp1", space_paused: true, space_pause_at: 7 },
    { id: 5, title: "Archived", folder: "/b", space: "sp2", space_paused: true, space_pause_at: 8 },
    { id: 6, title: "Limit", folder: "/a", space: "sp1", paused: true, provider_stop: { at: 9, by: "limit", why: "Out of allowance until Dec 1", reset: 99, agent: "claude", still: { task: "A-9", title: "Other", at: 120 } } },
    { id: 7, title: "Older", folder: "/a", space: "sp1", paused: true, last_error: { at: 10, kind: "provider", message: "Paused after the provider stopped a run. Out of allowance until Dec 1" } },
    { id: 8, title: "Signed out", folder: "/a", space: "sp1", paused: true, provider_stop: { at: 11, by: "error", why: "Signed out" } },
    { id: 9, title: "Jobs off", folder: "/a", space: "sp1", paused: true, recovery_paused: "p1" },
    { id: 10, title: "Triage", folder: "/a", space: "sp1", paused: true, triage: { paused_by: "level" } },
    { id: 11, title: "Runs", folder: "/a", space: "sp1", paused: false },
    { id: 12, title: "By hand", folder: "/a", space: "sp1", space_paused: true, space_pause_at: 12, space_pause_by: "hand" },
  ], spaces, "home", () => undefined, undefined, ["sp2"]);
  expect([...rows.sp1!, ...rows.sp2!].map((a) => [a.name, a.pause])).toEqual([
    ["Hand", { by: "you", at: 5 }], ["Agent", { by: "agent", at: 6 }], ["Old", { by: "unknown" }],
    ["Install", { by: "space", at: 7, spaceOpen: true }],
    ["Limit", { by: "limit", at: 9, reset: 99, still: { title: "Other", at: 120 } }], ["Older", { by: "limit", at: 10 }],
    ["Signed out", { by: "provider", at: 11 }], ["Jobs off", { by: "recovery" }], ["Triage", { by: "triage", triage: "level" }],
    ["Runs", undefined], ["By hand", { by: "space", at: 12, spaceOpen: true, hand: true }], ["Archived", { by: "space", at: 8 }],
  ]);
});

// dmalis/shepherdr#1119: a stop its space lifted by itself is a row of the schedule's runs, with what it said
test("a schedule's runs list each lift of its space's stop", () => {
  const said = 'Its space "Shop" is live again, so the stop it took from it was lifted by itself; one run catches up on what it missed (2 reasons)';
  const [a] = schedulesOf([{ id: 1, title: "Install", folder: "/a", space: "sp1", runs: [
    { at: 5, why: "its space is live again", nothing: "lifted", said }, { at: 6, why: "caught up: merged: A-1; merged: A-2", task: "A-3" },
  ] }], [{ id: "sp1", folder: "/a", machine: null }], "home", () => undefined).sp1!;
  expect(a!.runs).toEqual([{ at: 5, lifted: said }, { at: 6, task: "A-3" }]);
});

test("a schedule's tier is read from the settings its runs inherit, and Standard clears a faster tier", () => {
  const [schedule] = schedulesOf([
    { id: 1, folder: "/repo", agent: "claude", set: { agent: "codex", model: "gpt-6.2-sol", effort: "high", speed: "ultrafast" } },
  ], [], "home", () => undefined).home!;
  expect(schedule!.agent).toMatchObject({ agent: "codex", model: "gpt-6.2-sol", effort: "high", fast: "ultrafast" });
  expect(scheduleAgentArgs({ ...schedule!.agent, fast: false })).toContain("speed=regular");
});

test("the warnings line: a plan past 75%, a disk nearly full, a machine out of reach", () => {
  const snap: any = { machines: [
    { machine: "mini", name: "mini", status: "idle", health: { meters: [{ name: "Disk", pct: 58 }] } },
    { machine: "vm", name: "vm", status: "idle", health: { meters: [{ name: "Disk", pct: 91 }] } },
    { machine: "old", name: "old", status: "off", unreachableSince: "14:02" },
  ] };
  const w = warningsOf(snap, [{ name: "Claude Max", windows: [{ name: "This week", used: 76 }, { name: "These 5 hours", used: 40 }] }, { name: "Codex Pro", windows: [{ name: "This week", used: 12 }] }]);
  expect(w.map((x) => x.text)).toEqual(["You've used 76% of this week's Claude plan", "vm: disk nearly full", "Can't reach old · last seen 14:02"]);
});

test("the picker's lists come from each agent's own menus; an agent Shepherdr can't hold a chat with is greyed", () => {
  const c = catalogOf("mini", [{ kind: "claude", name: "Claude Code", models: [{ id: "opus", label: "Opus 5.5", efforts: ["low", "high"], fast: true }], perms: [{ id: "manual", label: "Manual" }, { id: "plan", label: "Plan" }], permDefault: "manual" }], { claude: true }, [{ key: "pi", name: "Pi" }]);
  expect(c.agents[0]!.models[0]).toEqual({ id: "opus", name: "Opus 5.5", speeds: ["regular", "fast"], efforts: ["low", "high"] });
  expect(c.agents[0]!.perms[0]).toEqual({ id: "manual", label: "Default", about: "Asks before edits and commands" });
  expect(c.agents[1]).toMatchObject({ id: "pi", installed: false, why: "No chat yet" });
});

test("Claude's Full access row says what it means now: no prompts, questions as cards, Claude Code's own delete check", async () => {
  // dmalis/shepherdr#847: it starts without Shepherdr's permission hook, so the developer's variable takes effect
  const { menuFor } = await import("../core/agents.js") as any;
  const perms = typeof menuFor === "function" ? menuFor("claude")?.perms : null;
  const c = catalogOf("mini", [{ kind: "claude", name: "Claude Code", models: [], perms: perms ?? [{ id: "bypassPermissions", label: "Full access" }] }], { claude: true });
  const about = c.agents[0]!.perms.find((p) => p.id === "bypassPermissions")!.about;
  expect(about).toContain("questions still come as cards");
  expect(about).toContain("CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS=1");
  // Shepherdr's guard stands in for no delete command: the row says a guard against them is the developer's to add
  expect(about).toContain("Shepherdr's guard doesn't stop deletes");
  expect(about).not.toBe("Never asks");
});

test("two home spaces on this computer: Everything is always the same one, and neither is listed (SHEP-296)", async () => {
  const { enrich } = await import("./next.ts");
  const { HOME } = await import("./paths.ts");
  const spaces = [{ id: "spH", folder: HOME, machine: null }, { id: "home", folder: `${HOME}/`, machine: null }, { id: "sp1", folder: "/srv/app", machine: null }];
  const snap: any = { places: spaces.map((s) => ({ id: s.id, chat: `p:${s.id}`, name: s.id, machine: "mini" })), tasks: [], machines: [] };
  const f: any = { spaces, rows: [], archived: [], asked: () => null, reportOf: () => null, config: { plans: [] } };
  for (const order of [spaces, [...spaces].reverse()]) {
    const out: any = enrich({ ...snap, places: [...snap.places] }, { ...f, spaces: order });
    expect(out.everything).toBe("home");
    expect(out.places.filter((p: any) => p.home).map((p: any) => p.id).sort()).toEqual(["home", "spH"]);
  }
});

test("another machine's home space keeps the name given it; unnamed it is home, and Everything always is", async () => {
  const { enrich } = await import("./next.ts");
  const { HOME } = await import("./paths.ts");
  const spaces = [{ id: "home", folder: HOME, machine: null }, { id: "vm/a", folder: "/home/x", machine: "vm" }, { id: "pi/b", folder: "/home/y", machine: "pi" }];
  const places = [{ id: "home", name: "Home", unnamed: true }, { id: "vm/a", name: "box" }, { id: "pi/b", name: "Home", unnamed: true }].map((p) => ({ ...p, chat: `p:${p.id}`, machine: "mini" }));
  const out: any = enrich({ places, tasks: [], machines: [] } as any, { spaces, rows: [], archived: ["vm/a"], asked: () => null, reportOf: () => null, config: { plans: [] } } as any);
  expect(out.places.map((p: any) => [p.id, p.name, !!p.home, !!p.archived])).toEqual([["home", "home", true, false], ["vm/a", "box", true, true], ["pi/b", "home", true, false]]);
});

test("Up next: it waits for the tasks not done yet, the first by title and the rest counted (SHEP-356)", async () => {
  const { enrich } = await import("./next.ts");
  const spaces = [{ id: "sp1", folder: "/srv/app", machine: null }];
  const row = (id: number, title: string, section: string, x: any = {}) => ({ ref: `APP-${id}`, id, title, folder: "/srv/app", machine: null, section, x });
  const snapTask = (id: number) => ({ id: `APP-${id}`, name: "", place: "sp1", status: "queued", state: "queued", on: "mini", created: "", age: "" });
  const rows = [row(1, "Old one", "done"), row(2, "Desktop tab: starts by itself", "working"), row(3, "Tasks filter menu", "working"), row(4, "Swap control", "queued"),
    row(9, "Release", "queued", { after: [1, 2, 3, 4], pick: { speed: "regular" } }), row(10, "Docs", "queued", { after: [2] }), row(11, "After a done one", "queued", { after: [1] })];
  const snap: any = { places: [{ id: "sp1", chat: "p:sp1", name: "app", machine: "mini" }], tasks: [9, 10, 11].map(snapTask), machines: [] };
  const f: any = { spaces, rows, archived: [], asked: () => null, reportOf: () => null, config: { plans: [], all: { agents: { Tasks: { agent: "codex", model: "gpt-6.2-sol", fast: "ultrafast" } } } } };
  const out: any = enrich(snap, f);
  const by = (id: string) => out.tasks.find((t: any) => t.id === id);
  expect(by("APP-9")).toMatchObject({ afterTitle: "Desktop tab: starts by itself", afterMore: 2 });
  expect(by("APP-9").plannedAgent).toMatchObject({ agent: "codex", model: "gpt-6.2-sol", fast: false });
  expect(by("APP-10").plannedAgent.fast).toBe("ultrafast");
  expect(by("APP-10").afterTitle).toBe("Desktop tab: starts by itself");
  expect(by("APP-10").afterMore).toBeUndefined();
  // "One wait, one since": everything it waited for is done: it names none of them (its Start dialog said it waited for
  // a task merged days before) and says it can start now
  expect(by("APP-11").afterTitle).toBeUndefined();
  expect(by("APP-11").afterMore).toBeUndefined();
  expect(by("APP-11").afterDone).toBe(true);
  expect(by("APP-9").afterDone).toBeUndefined();
});

test("Up next: a queued task that can't start carries why, for its row (dmalis/shepherdr#706)", async () => {
  const { enrich } = await import("./next.ts");
  const { readFileSync } = await import("node:fs");
  const spaces = [{ id: "sp1", folder: "/srv/app", machine: null }];
  const row = (id: number, title: string, section: string, x: any = {}) => ({ ref: `APP-${id}`, id, title, folder: "/srv/app", machine: null, section, x });
  const snapTask = (id: number) => ({ id: `APP-${id}`, name: "", place: "sp1", status: "queued", state: "queued", on: "mini", created: "", age: "" });
  const rows = [row(1, "Old one", "done"), row(2, "Set aside", "queued", { after: [1], queue_held: "Archived: it won’t start until it’s back" }),
    row(3, "Waits", "queued", { after: [1] })];
  const snap: any = { places: [{ id: "sp1", chat: "p:sp1", name: "app", machine: "mini" }], tasks: [2, 3].map(snapTask), machines: [] };
  const out: any = enrich(snap, { spaces, rows, archived: [], asked: () => null, reportOf: () => null, config: { plans: [], all: { agents: { Tasks: {} } } } } as any);
  const by = (id: string) => out.tasks.find((t: any) => t.id === id);
  expect(by("APP-2").queueHeld).toBe("Archived: it won’t start until it’s back");
  expect(by("APP-3").queueHeld).toBeUndefined();
  // the seam: the service's facts take it from core's queueHeld
  expect(readFileSync(new URL("./model.ts", import.meta.url), "utf8")).toContain("queue_held: queueHeld(task),");
});

test("a paused task carries since when and what it keeps for its resume, for its row (dmalis/shepherdr#756)", async () => {
  const { enrich } = await import("./next.ts");
  const { readFileSync } = await import("node:fs");
  const spaces = [{ id: "sp1", folder: "/srv/app", machine: null }];
  const stop = { stopped_by: "you", stopped_why: "Stopped by you", stopped_at: 1_700_000_000_000 };
  const rows = [{ ref: "APP-1", id: 1, title: "Paused", folder: "/srv/app", machine: null, section: "needs", x: { ...stop, stopped_kept: ["its base moved"] } },
    { ref: "APP-2", id: 2, title: "Paused, nothing kept", folder: "/srv/app", machine: null, section: "needs", x: { ...stop, stopped_kept: [] } }];
  const snap: any = { places: [{ id: "sp1", chat: "p:sp1", name: "app", machine: "mini" }], machines: [],
    tasks: [1, 2].map((id) => ({ id: `APP-${id}`, name: "", place: "sp1", status: "need", state: "running", on: "mini", created: "", age: "" })) };
  const out: any = enrich(snap, { spaces, rows, archived: [], asked: () => null, reportOf: () => null, config: { plans: [], all: { agents: { Tasks: {} } } } } as any);
  const by = (id: string) => out.tasks.find((t: any) => t.id === id);
  expect(by("APP-1").stopped).toEqual({ by: "you", why: "Stopped by you", at: 1_700_000_000_000, kept: ["its base moved"] });
  expect(by("APP-2").stopped).toEqual({ by: "you", why: "Stopped by you", at: 1_700_000_000_000 });
  // the seam: the service's facts read the heads-up shepherdr-task keeps on a paused task (ghnews.resting)
  expect(readFileSync(new URL("./model.ts", import.meta.url), "utf8")).toContain('...(task.heads_up ? ["its base moved"] : [])');
});

test("Up next: another folder's or machine's task it waits for is named too (dmalis/shepherdr#54: its Start dialog says so)", async () => {
  const { enrich } = await import("./next.ts");
  const spaces = [{ id: "sp1", folder: "/srv/app", machine: null }];
  const row = (id: number, title: string, section: string, x: any = {}) => ({ ref: `APP-${id}`, id, title, folder: "/srv/app", machine: null, section, x });
  const snapTask = (id: number) => ({ id: `APP-${id}`, name: "", place: "sp1", status: "queued", state: "queued", on: "mini", created: "", age: "" });
  const rows = [row(1, "Old one", "done"), row(2, "Their API", "working"),
    row(5, "Use their API", "queued", { after_ext: [{ title: "Their part" }] }), row(6, "Both", "queued", { after: [2], after_ext: [{ title: "Their part" }] }),
    row(7, "After a done one and theirs", "queued", { after: [1], after_ext: [{ title: "Their part" }] })];
  const snap: any = { places: [{ id: "sp1", chat: "p:sp1", name: "app", machine: "mini" }], tasks: [5, 6, 7].map(snapTask), machines: [] };
  const out: any = enrich(snap, { spaces, rows, archived: [], asked: () => null, reportOf: () => null, config: { plans: [], all: { agents: { Tasks: {} } } } } as any);
  const by = (id: string) => out.tasks.find((t: any) => t.id === id);
  expect(by("APP-5")).toMatchObject({ afterTitle: "Their part" });
  expect(by("APP-6")).toMatchObject({ afterTitle: "Their API", afterMore: 1 });
  expect(by("APP-7")).toMatchObject({ afterTitle: "Their part" });
  expect(by("APP-7").afterMore).toBeUndefined();
  expect(by("APP-7").afterDone).toBeUndefined();
});

test("a browser sign-in request takes over the task's inferred wait until it is settled", async () => {
  const { enrich } = await import("./next.ts");
  const task = { id: "APP-1", place: "sp1", status: "need", at: 500 };
  const inferred = { id: "attention", task: task.id, place: task.place, chat: "APP-1/worker", at: 500, assistantFirst: true as const };
  const snap: any = { places: [], tasks: [task], needs: [inferred], machines: [] };
  const hands: { what: string; settled?: string } = { what: "Sign in to the shop" };
  const f: any = { spaces: [], rows: [{ ref: task.id }], archived: [], asked: () => null, reportOf: () => null,
    config: { plans: [], all: { agents: { Tasks: { agent: "claude" } } } }, screens: { "task:APP-1": { hands } } };
  expect(enrich(snap, f).needs).toMatchObject([{ id: "hands", hands: true, text: hands.what }]);
  hands.settled = "done";
  expect(enrich(snap, f).needs).toEqual([inferred]);
});

// layer 11b: Settings › Plugins says where the switch guard-intent hasn't reached a machine's guard, or failed to
test("guard-intent's row names the machines that haven't taken it, and where it couldn't apply", async () => {
  const { guardTaken } = await import("./next.ts");
  const here = { name: "this computer", guard: { want: true, on: true } };
  expect(guardTaken(true, [here, { name: "vm-a", guard: { want: true, on: true } }])).toBeUndefined();
  expect(guardTaken(true, [here, { name: "vm-a", guard: { want: false, on: false } }, { name: "vm-b" }]))
    .toBe("Not taken yet on vm-a, vm-b: it applies at the next agent start there.");
  expect(guardTaken(false, [here, { name: "vm-b", guard: { want: true, on: false, failed: "Read-only file system" } }]))
    .toBe("Couldn't apply on vm-b (Read-only file system). Not taken yet on this computer: it applies at the next agent start there.");
});
