import { afterAll, expect, test } from "bun:test";
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, existsSync, rmSync, readdirSync, renameSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// a throwaway app home: never the real data/chat-asks
const home = mkdtempSync(join(tmpdir(), "shep-asks-"));
process.env.HERDR_APP_HOME = home;
const dir = join(home, "data", "chat-asks");
for (const d of ["req", "ans", "end", "open"]) mkdirSync(join(dir, d), { recursive: true });
const { Asks } = await import("./asks.ts");
const { Compat } = await import("./compat.ts");

const put = (id: string, req: unknown) => writeFileSync(join(dir, "req", `${id}.json`), JSON.stringify(req));

// The hook's side (ask-hook.sh): it takes an answer by renaming it (here into took/, what the agent got), writes it to
// the CLI and leaves its receipt (<answer>.sent), and its request goes. One to an id in `away` it never takes: its hook
// stopped waiting (dmalis/shepherdr#670). One to an id in `cut` it takes, then stops before writing it (Claude's
// timeout, between the two): no receipt.
const took = join(dir, "took");
mkdirSync(took, { recursive: true });
const away = new Set<string>(), cut = new Set<string>();
setInterval(() => {
  for (const f of readdirSync(join(dir, "ans"))) {
    if (!f.endsWith(".json") || away.has(f.slice(0, -5))) continue;
    try {
      renameSync(join(dir, "ans", f), join(took, f));
      if (!cut.has(f.slice(0, -5))) writeFileSync(join(dir, "ans", `${f}.sent`), readFileSync(join(took, f)));
      rmSync(join(dir, "req", f), { force: true });
    } catch {}
  }
}, 10).unref();
// the other machines' hook loops (Bun.spawn below) stop after the file, whatever its tests did
const loops: { kill: () => void }[] = [];
afterAll(() => { for (const l of loops) l.kill(); });
/** the answer the agent got (or, before the hook took it, the one waiting for it) */
const sent = (f: string) => JSON.parse(readFileSync(existsSync(join(took, f)) ? join(took, f) : join(dir, "ans", f), "utf8"));

test("a permission becomes a card, and Allow answers the hook as the window's card does", () => {
  put("t5.100.1", { tool_name: "Bash", tool_input: { command: "npm test", description: "Run the tests" }, cwd: "/x" });
  const asks = new Asks();
  asks.start();
  expect(asks.of("t5").length).toBe(1);
  // #1078: marked seen, so a Codex hook knows a card shows it (else Codex asks in its terminal in seconds)
  expect(existsSync(join(dir, "seen", "t5.100.1"))).toBe(true);
  const q = new Compat().question(asks.of("t5")[0], "p:sp1");
  // 3.2's permission card: the request in the agent's own words, Allow once and Decline
  expect(q).toMatchObject({ title: "Run a command", kind: "Question", command: "Run the tests\nnpm test", choices: [{ label: "Allow once" }, { label: "Decline" }] });
  asks.answer("t5.100.1", { choice: 0 });
  expect(sent("t5.100.1.json").hookSpecificOutput.decision.behavior).toBe("allow");
  expect(readFileSync(join(dir, "end", "t5.100.1"), "utf8")).toBe("Allowed on the web\n");
  expect(asks.of("t5").length).toBe(0);
});

test("a question's pick goes back as its answer; a plan sent back says why", async () => {
  put("t6.100.1", { tool_name: "AskUserQuestion", tool_input: { questions: [{ question: "Which color?", header: "Color", options: [{ label: "Red (Recommended)" }, { label: "Blue" }] }] } });
  put("t7.100.1", { tool_name: "ExitPlanMode", tool_input: { plan: "1. Do it" } });
  const asks = new Asks();
  asks.start();
  const q = new Compat().question(asks.of("t6")[0], "x/worker");
  expect(q.choices.map((c) => c.label)).toEqual(["Red", "Blue"]);
  asks.answer("t6.100.1", { choice: 1 });
  const a = sent("t6.100.1.json");
  expect(a.hookSpecificOutput.decision.updatedInput.answers).toEqual({ "Which color?": "Blue" });
  asks.answer("t7.100.1", { choice: 1 });
  const p = sent("t7.100.1.json");
  expect(p.hookSpecificOutput.decision).toMatchObject({ behavior: "deny" });
  await expect(asks.answer("t7.100.1", { choice: 0 })).rejects.toThrow();
  expect(existsSync(join(dir, "end", "t7.100.1"))).toBe(true);
});

test("several questions: one card with a part for each, answered all at once in order", async () => {
  put("t9.100.1", { tool_name: "AskUserQuestion", tool_input: { questions: [
    { question: "Which color?", header: "Color", options: [{ label: "Red (Recommended)" }, { label: "Blue" }] },
    { question: "Which sizes?", header: "Size", multiSelect: true, options: [{ label: "S" }, { label: "M" }] }] } });
  const asks = new Asks();
  asks.start();
  const q = new Compat().question(asks.of("t9")[0], "p:sp1");
  expect(q).toMatchObject({ title: "2 questions", parts: [{ title: "Which color?", header: "Color", choices: [{ label: "Red", recommended: true }, { label: "Blue" }] }, { title: "Which sizes?", multi: true }] });
  await expect(asks.answer("t9.100.1", { answers: ["Red"] })).rejects.toThrow();
  asks.answer("t9.100.1", { answers: ["Red", "S, M"] });
  const out = sent("t9.100.1.json").hookSpecificOutput.decision;
  expect(out.updatedInput.answers).toEqual({ "Which color?": "Red", "Which sizes?": "S, M" });
});

// GitHub #573: a card closed without an answer, as Esc in Claude's prompt; Claude hears it was declined and goes on.
test("Dismiss closes a question, a permission or a plan without an answer, and says so", async () => {
  put("t40.100.1", { tool_name: "AskUserQuestion", tool_input: { questions: [{ question: "Rerun CI?", header: "CI", options: [{ label: "Yes" }, { label: "No" }] }] } });
  put("t41.100.1", { tool_name: "Bash", tool_input: { command: "rm -rf build" } });
  put("t42.100.1", { tool_name: "ExitPlanMode", tool_input: { plan: "1. Do it" } });
  const asks = new Asks();
  asks.start();
  const said: Record<string, string> = {};
  for (const id of ["t40.100.1", "t41.100.1", "t42.100.1"]) {
    await asks.answer(id, { dismiss: true });
    const d = sent(`${id}.json`).hookSpecificOutput.decision;
    expect(d.behavior).toBe("deny");
    expect(d.updatedInput).toBeUndefined();
    expect(d.interrupt).toBeUndefined();
    said[id] = d.message;
    expect(readFileSync(join(dir, "end", id), "utf8")).toBe("Dismissed on the web\n");
  }
  expect(said["t40.100.1"]).toMatch(/dismissed.*carry on/i);
  expect(said["t41.100.1"]).toMatch(/dismissed.*don't do it/i);
  expect(said["t42.100.1"]).toMatch(/dismissed.*plan isn't approved/i);
  for (const t of ["t40", "t41", "t42"]) expect(asks.of(t).length).toBe(0);
  expect(asks.endsOf("t41").at(-1)?.how).toBe("Dismissed on the web");
});

// The web served from another machine than the agent's: its asks wait in its own machine's data/chat-asks, read and
// answered through herdr-core's link (machine.exec there; here a sh on a second throwaway home).
test("another machine's ask: a card here, answered there", async () => {
  const there = mkdtempSync(join(tmpdir(), "shep-asks-m3-"));
  const td = join(there, "data", "chat-asks");
  for (const d of ["req", "ans", "end"]) mkdirSync(join(td, d), { recursive: true });
  writeFileSync(join(td, "req", "t12.1700000000.7.json"), JSON.stringify({ tool_name: "Bash", tool_input: { command: "npm\ttest", description: "Run\nthe tests" } }));
  // its hook there (ask-hook.sh): takes the answer by renaming it, leaves its receipt, and its request goes
  const hookThere = Bun.spawn(["sh", "-c", 'while :; do for f in "$0"/ans/*.json; do [ -f "$f" ] && mv "$f" "$f.got" && cp "$f.got" "$f.sent" && rm -f "$0/req/${f##*/}"; done; sleep 0.05; done', td], { stdout: "ignore", stderr: "ignore" });
  loops.push(hookThere);
  const calls: any[] = [];
  const hub: any = {
    async call(method: string, p: any) {
      calls.push({ method, ...p });
      const r = Bun.spawnSync(p.argv, { env: { ...process.env, HERDR_APP_HOME: there }, stdin: p.input ? Buffer.from(p.input, "base64") : "ignore" });
      return { code: r.exitCode, stdout: Buffer.from(r.stdout).toString("base64") };
    },
  };
  const asks = new Asks();
  asks.remote(hub, () => ["m3/t12"]);
  await (asks as any).poll();
  const [a] = asks.of("m3/t12");
  expect(a).toMatchObject({ id: "m3/t12.1700000000.7", machine: "m3", local: "t12.1700000000.7" });
  expect(a.req.tool_input.command).toBe("npm\ttest");
  // #1078: marked seen there, so a Codex hook knows a card shows it and keeps waiting
  expect(existsSync(join(td, "seen", "t12.1700000000.7"))).toBe(true);
  expect(calls.find((c) => c.method === "machine.exec")).toMatchObject({ method: "machine.exec", on: "m3" });
  // what is open here stays across a read of this machine's own
  (asks as any).read();
  expect(asks.of("m3/t12").length).toBe(1);
  await asks.answer(a.id, { choice: 0 });
  hookThere.kill();
  expect(JSON.parse(readFileSync(join(td, "ans", "t12.1700000000.7.json.got"), "utf8")).hookSpecificOutput.decision.behavior).toBe("allow");
  expect(readFileSync(join(td, "end", "t12.1700000000.7"), "utf8")).toBe("Allowed on the web\n");
  expect(asks.of("m3/t12").length).toBe(0);
  expect(asks.endsOf("m3/t12")[0]).toMatchObject({ how: "Allowed on the web" });
});

test("another machine's ask answered there first: it closes here with how", async () => {
  const there = mkdtempSync(join(tmpdir(), "shep-asks-m4-"));
  const td = join(there, "data", "chat-asks");
  for (const d of ["req", "ans", "end"]) mkdirSync(join(td, d), { recursive: true });
  writeFileSync(join(td, "req", "t13.1700000000.8.json"), JSON.stringify({ tool_name: "Bash", tool_input: { command: "ls" } }));
  const hub: any = { async call(_m: string, p: any) {
    const r = Bun.spawnSync(p.argv, { env: { ...process.env, HERDR_APP_HOME: there }, stdin: "ignore" });
    return { code: r.exitCode, stdout: Buffer.from(r.stdout).toString("base64") };
  } };
  const asks = new Asks();
  asks.remote(hub, () => ["m4/t13"]);
  await (asks as any).poll();
  expect(asks.of("m4/t13").length).toBe(1);
  writeFileSync(join(td, "end", "t13.1700000000.8"), "Answered in the terminal\n");
  rmSync(join(td, "req", "t13.1700000000.8.json"));
  await (asks as any).poll();
  expect(asks.of("m4/t13").length).toBe(0);
  expect(asks.endsOf("m4/t13")[0]).toMatchObject({ how: "Answered in the terminal" });
  // once answered there, a card here says so
  writeFileSync(join(td, "req", "t13.1700000001.9.json"), JSON.stringify({ tool_name: "Bash", tool_input: { command: "ls" } }));
  await (asks as any).poll();
  rmSync(join(td, "req", "t13.1700000001.9.json"));
  await expect(asks.answer("m4/t13.1700000001.9", { choice: 0 })).rejects.toThrow("answered already");
});

test("an agent asking with a card needs you once: its card, not a second need for its waiting too", () => {
  put("t21.100.1", { tool_name: "AskUserQuestion", tool_input: { questions: [{ question: "Can I take the window?", header: "Go", options: [{ label: "Yes" }, { label: "No" }] }] } });
  const asks = new Asks();
  asks.start();
  const c = new Compat() as any;
  c.asks = asks;
  const row = { section: "needs", worker: "t21", ref: "SHEP-17", machine: "m3", folder: "/x", slug: "x", id: 17, title: "Reactions", sub: "Question for you" };
  const snap = c.snapshot({ host: "mini", user: "me", machines: [], spaces: [], sections: [], rows: [row, { ...row, worker: "t22", ref: "SHEP-18", id: 18 }] });
  // SHEP-17's card is its one need; SHEP-18 waits with no card
  expect(snap.needs.map((n: any) => [n.chat, n.id === "attention"])).toEqual([["m3:SHEP-18/worker", true], ["m3:SHEP-17/worker", false]]);
});

// SHEP-139: an option's preview shows on the card, and the answer carries it back (with the person's note) as Claude's
// own prompt does: updatedInput.annotations[question] = { preview, notes }.
test("a question's previews show on the card and go back with the pick and its note", async () => {
  put("t50.100.1", { tool_name: "AskUserQuestion", tool_input: { questions: [{ question: "Which layout?", header: "Layout",
    options: [{ label: "Grid", description: "Cards", preview: "+--+--+\n|a |b |\n+--+--+" }, { label: "List", preview: "- a\n- b" }] }] } });
  const asks = new Asks();
  asks.start();
  const q = new Compat().question(asks.of("t50")[0], "x/worker");
  expect(q.choices.map((c: any) => c.preview)).toEqual(["+--+--+\n|a |b |\n+--+--+", "- a\n- b"]);
  await asks.answer("t50.100.1", { choice: 1, note: "  keep it short " });
  const d = sent("t50.100.1.json").hookSpecificOutput.decision;
  expect(d.updatedInput.answers).toEqual({ "Which layout?": "List" });
  expect(d.updatedInput.annotations).toEqual({ "Which layout?": { preview: "- a\n- b", notes: "keep it short" } });
});

// GitHub #1428: the web card sends each step as it was picked ({ choice }, { choices }), through the answer action, not
// as words: each must reach Claude as the option's name, never "[object Object]". Its body as cards.tsx sends it.
test("a several-question card's picks, through the answer action, reach Claude as the options' names", async () => {
  const { act } = await import("./actions.ts");
  put("t60.100.1", { tool_name: "AskUserQuestion", tool_input: { questions: [
    { question: "Which color?", header: "Color", options: [{ label: "Red (Recommended)" }, { label: "Blue" }] },
    { question: "Which sizes?", header: "Size", multiSelect: true, options: [{ label: "S" }, { label: "M" }, { label: "L" }] },
    { question: "Anything else?", header: "Else", options: [{ label: "No" }] }] } });
  const asks = new Asks();
  asks.start();
  const compat = { asks } as any;
  // a missing pick or an empty one is still refused
  await expect(act({} as any, { type: "answer", chat: "p:sp1", question: "t60.100.1", answers: [{ choice: 0 }, { choices: [] }, { choice: 0 }] }, compat)).rejects.toThrow("Answer every question first.");
  await expect(act({} as any, { type: "answer", chat: "p:sp1", question: "t60.100.1", answers: [{ choice: 9 }, { choices: [0] }, { choice: 0 }] }, compat)).rejects.toThrow("Answer every question first.");
  await act({} as any, { type: "answer", chat: "p:sp1", question: "t60.100.1", answers: [{ choice: 0 }, { choices: [0, 2] }, { other: "Ship it Friday" }] }, compat);
  const out = sent("t60.100.1.json").hookSpecificOutput.decision;
  expect(out.updatedInput.answers).toEqual({ "Which color?": "Red", "Which sizes?": "S, L", "Anything else?": "Ship it Friday" });
});

test("a one-question card through the answer action: a pick, several picks, or typed words", async () => {
  const { act } = await import("./actions.ts");
  const q = { tool_name: "AskUserQuestion", tool_input: { questions: [{ question: "Which sizes?", header: "Size", multiSelect: true, options: [{ label: "S" }, { label: "M" }] }] } };
  put("t61.100.1", q); put("t62.100.1", q); put("t63.100.1", q);
  const asks = new Asks();
  asks.start();
  const compat = { asks } as any;
  await act({} as any, { type: "answer", chat: "p:sp1", question: "t61.100.1", choice: 1 }, compat);
  await act({} as any, { type: "answer", chat: "p:sp1", question: "t62.100.1", choices: [0, 1] }, compat);
  await act({} as any, { type: "answer", chat: "p:sp1", question: "t63.100.1", other: "XL" }, compat);
  const got = (id: string) => sent(`${id}.json`).hookSpecificOutput.decision.updatedInput.answers["Which sizes?"];
  expect([got("t61.100.1"), got("t62.100.1"), got("t63.100.1")]).toEqual(["M", "S, M", "XL"]);
});

test("dmalis/shepherdr#598: typed words go whole, and words longer than the card takes are refused, never sent cut", async () => {
  const { act } = await import("./actions.ts");
  const q = { tool_name: "AskUserQuestion", tool_input: { questions: [{ question: "Which sizes?", header: "Size", options: [{ label: "S" }, { label: "M" }] }] } };
  put("t64.100.1", q); put("t65.100.1", q);
  const asks = new Asks();
  asks.start();
  const compat = { asks } as any;
  const whole = "y".repeat(1500);
  await act({} as any, { type: "answer", chat: "p:sp1", question: "t64.100.1", other: whole }, compat);
  expect(sent("t64.100.1.json").hookSpecificOutput.decision.updatedInput.answers["Which sizes?"]).toBe(whole);
  await expect(act({} as any, { type: "answer", chat: "p:sp1", question: "t65.100.1", other: "z".repeat(4001) }, compat))
    .rejects.toThrow("at most 4,000 characters, and yours has 4,001");
  expect([existsSync(join(dir, "ans", "t65.100.1.json")), existsSync(join(took, "t65.100.1.json"))]).toEqual([false, false]);
});

test("dmalis/shepherdr#670: a pick that comes after its hook stopped waiting is refused, and how it ended stays", async () => {
  const id = "t70.100.1";
  put(id, { tool_name: "AskUserQuestion", tool_input: { questions: [{ question: "Which way?", header: "Way", options: [
    { label: "North" }, { label: "East" }, { label: "South" }, { label: "West" }] }] } });
  const asks = new Asks();
  asks.start();
  expect(asks.of("t70").length).toBe(1);
  // the hook's wait ran out: it wrote how it ended and took its request back, before the next refresh
  writeFileSync(join(dir, "end", id), "No answer in the app in 24 hours, so it waits in its terminal\n");
  rmSync(join(dir, "req", `${id}.json`));
  await expect(asks.answer(id, { choice: 2 })).rejects.toThrow("answer it in its terminal");
  expect(existsSync(join(dir, "ans", `${id}.json`))).toBe(false);
  expect(readFileSync(join(dir, "end", id), "utf8")).toBe("No answer in the app in 24 hours, so it waits in its terminal\n");
  expect(asks.of("t70").length).toBe(0);
});

const RAN_OUT = "No answer in the app in 24 hours, so it waits in its terminal\n";
const four = { tool_name: "AskUserQuestion", tool_input: { questions: [{ question: "Which way?", header: "Way", options: [
  { label: "North" }, { label: "East" }, { label: "South" }, { label: "West" }] }] } };

test("dmalis/shepherdr#670's review: a pick its hook never took, as it stopped waiting, is taken back and never counted", async () => {
  // the pick passes the request check, then the hook (in its last look at the terminal) stops without reading it
  const id = "t71.100.1";
  put(id, four);
  away.add(id);
  const asks = new Asks();
  asks.start();
  const p = asks.answer(id, { choice: 1 });
  writeFileSync(join(dir, "end", id), RAN_OUT);   // ask-hook.sh's ended(): its how over the app's, then its request goes
  rmSync(join(dir, "req", `${id}.json`));
  await expect(p).rejects.toThrow("answer it in its terminal");
  expect(existsSync(join(dir, "ans", `${id}.json`))).toBe(false);
  expect(readFileSync(join(dir, "end", id), "utf8")).toBe(RAN_OUT);
  expect(asks.endsOf("t71").at(-1)?.how).toBe(RAN_OUT.trim());
  expect(asks.of("t71").length).toBe(0);
});

test("dmalis/shepherdr#670's review: a hook that stopped first keeps its own how; one that doesn't take the pick in time gets it back", async () => {
  // its end came before the app's how: never written over
  const id = "t72.100.1";
  put(id, four);
  away.add(id);
  writeFileSync(join(dir, "end", id), RAN_OUT);
  const asks = new Asks();
  asks.start();
  const p = asks.answer(id, { choice: 0 });
  rmSync(join(dir, "req", `${id}.json`));
  await expect(p).rejects.toThrow("answer it in its terminal");
  expect(readFileSync(join(dir, "end", id), "utf8")).toBe(RAN_OUT);
  // still waiting, but not taken in time: taken back, and the card stays to try again
  const slow = "t73.100.1";
  put(slow, four);
  away.add(slow);
  asks.deliverWait = 200;
  (asks as any).read();
  await expect(asks.answer(slow, { choice: 3 })).rejects.toThrow("try again");
  expect(existsSync(join(dir, "ans", `${slow}.json`))).toBe(false);
  expect(asks.of("t73").length).toBe(1);
  // taken: counted as answered
  away.delete(slow);
  await asks.answer(slow, { choice: 3 });
  expect(sent(`${slow}.json`).hookSpecificOutput.decision.updatedInput.answers["Which way?"]).toBe("West");
  expect(asks.endsOf("t73").at(-1)?.how).toMatch(/on the web/);
});

test("dmalis/shepherdr#670's review: a hook stopped after it took the answer, before writing it to Claude: not delivered", async () => {
  const id = "t75.100.1";
  put(id, { tool_name: "Bash", tool_input: { command: "ls" } });
  cut.add(id);
  const asks = new Asks();
  asks.start();
  await expect(asks.answer(id, { choice: 0 })).rejects.toThrow("answer it in its terminal");
  expect(existsSync(join(dir, "end", id))).toBe(false);
  expect(asks.endsOf("t75").at(-1)?.how).not.toMatch(/on the web/);
});

test("dmalis/shepherdr#670's review: an Allow not taken in time, then a Deny taken: the Deny is what counts and is recorded", async () => {
  const id = "t76.100.1";
  put(id, { tool_name: "Bash", tool_input: { command: "rm -r build" } });
  away.add(id);
  const asks = new Asks();
  asks.start();
  asks.deliverWait = 200;
  await expect(asks.answer(id, { choice: 0 })).rejects.toThrow("try again");
  expect(existsSync(join(dir, "end", id))).toBe(false);
  away.delete(id);
  await asks.answer(id, { choice: 1 });
  expect(sent(`${id}.json`).hookSpecificOutput.decision.behavior).toBe("deny");
  expect(readFileSync(join(dir, "end", id), "utf8")).toBe("Denied on the web\n");
  expect(asks.endsOf("t76").at(-1)?.how).toBe("Denied on the web");
});

// A limit of their own for the next test and the one after it: the other machine's side is a real sh (ANSWER) that
// syncs to disk before it goes on, and a sync(1) that flushes the whole disk for one file (uutils') takes seconds on a
// busy one.
const REAL_SYNCS = 30_000;

test("dmalis/shepherdr#670's review: two picks on another machine at once: only the one its hook took counts", async () => {
  const there = mkdtempSync(join(tmpdir(), "shep-asks-m6-"));
  const td = join(there, "data", "chat-asks");
  for (const d of ["req", "ans", "end"]) mkdirSync(join(td, d), { recursive: true });
  const local = "t77.1700000000.9";
  writeFileSync(join(td, "req", `${local}.json`), JSON.stringify(four));
  // its hook there looks once a pick was refused (so another's answer is in place), takes that one and is done
  const refused = join(there, "refused");
  const hookThere = Bun.spawn(["sh", "-c", 'until [ -e "$1" ]; do sleep 0.05; done; for f in "$0"/ans/*.json; do [ -f "$f" ] && mv "$f" "$f.got" && cp "$f.got" "$f.sent" && rm -f "$0/req/${f##*/}" && exit 0; done', td, refused], { stdout: "ignore", stderr: "ignore" });
  loops.push(hookThere);
  // herdr-core runs each machine.exec on its own, side by side
  const hub: any = { async call(_m: string, p: any) {
    const r = Bun.spawn(p.argv, { env: { ...process.env, HERDR_APP_HOME: there }, stdin: p.input ? Buffer.from(p.input, "base64") : "ignore", stdout: "pipe", stderr: "ignore" });
    const out = await new Response(r.stdout).arrayBuffer();
    const code = await r.exited;
    if (code === 5) writeFileSync(refused, ""); // ANSWER's exit for a second pick
    return { code, stdout: Buffer.from(out).toString("base64") };
  } };
  const asks = new Asks();
  asks.remote(hub, () => ["m6/t77"]);
  await (asks as any).poll();
  const picks = await Promise.allSettled([asks.answer(`m6/${local}`, { choice: 0 }), asks.answer(`m6/${local}`, { choice: 3 })]);
  expect(picks.map((x) => x.status).sort()).toEqual(["fulfilled", "rejected"]);
  await hookThere.exited;
  const got = JSON.parse(readFileSync(join(td, "ans", `${local}.json.got`), "utf8")).hookSpecificOutput.decision.updatedInput.answers["Which way?"];
  const way = ["North", "East", "South", "West"];
  expect(way[picks[0].status === "fulfilled" ? 0 : 3]).toBe(got);
  const no = picks.find((x) => x.status === "rejected") as PromiseRejectedResult;
  expect(String(no.reason)).toMatch(/wasn't sent|answered already/);
}, REAL_SYNCS);

test("dmalis/shepherdr#670's review: another machine's hook that stopped without the pick: refused there too", async () => {
  const there = mkdtempSync(join(tmpdir(), "shep-asks-m5-"));
  const td = join(there, "data", "chat-asks");
  for (const d of ["req", "ans", "end"]) mkdirSync(join(td, d), { recursive: true });
  writeFileSync(join(td, "req", "t74.1700000000.9.json"), JSON.stringify(four));
  // its hook there runs out as the pick arrives: its how, its request gone, the pick left where it was
  const hookThere = Bun.spawn(["sh", "-c", 'while :; do for f in "$0"/ans/*.json; do [ -f "$f" ] || continue; n=${f##*/}; '
    + 'printf "%s\\n" "$1" > "$0/end/${n%.json}"; rm -f "$0/req/$n"; done; sleep 0.05; done', td, RAN_OUT.trim()], { stdout: "ignore", stderr: "ignore" });
  loops.push(hookThere);
  const hub: any = { async call(_m: string, p: any) {
    const r = Bun.spawnSync(p.argv, { env: { ...process.env, HERDR_APP_HOME: there }, stdin: p.input ? Buffer.from(p.input, "base64") : "ignore" });
    return { code: r.exitCode, stdout: Buffer.from(r.stdout).toString("base64") };
  } };
  const asks = new Asks();
  asks.remote(hub, () => ["m5/t74"]);
  await (asks as any).poll();
  expect(asks.of("m5/t74").length).toBe(1);
  await expect(asks.answer("m5/t74.1700000000.9", { choice: 2 })).rejects.toThrow();
  hookThere.kill();
  expect(existsSync(join(td, "ans", "t74.1700000000.9.json"))).toBe(false);
  expect(readFileSync(join(td, "end", "t74.1700000000.9"), "utf8")).toBe(RAN_OUT);
  expect(asks.of("m5/t74").length).toBe(0);
}, REAL_SYNCS);
