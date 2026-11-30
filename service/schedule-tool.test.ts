import { afterEach, expect, test } from "bun:test";
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { forPeople, resumeWords, scheduleOp, scheduleTool } from "./schedule-tool.ts";

// dmalis/shepherdr#563: the web app's Resume runs the CLI and hands back its own words: a refusal as the action's
// error, a success with what it did. A fake shepherdr-task (SHEPHERDR_HERDR_TASK) answers as the real one does.
const was = process.env.SHEPHERDR_HERDR_TASK;
let dir = "";
afterEach(() => {
  if (was === undefined) delete process.env.SHEPHERDR_HERDR_TASK; else process.env.SHEPHERDR_HERDR_TASK = was;
  if (dir) rmSync(dir, { recursive: true, force: true });
  dir = "";
});

function fake(json: unknown, code: number) {
  dir = mkdtempSync(join(tmpdir(), "sched-tool-"));
  const bin = join(dir, "shepherdr-task");
  writeFileSync(join(dir, "answer.json"), JSON.stringify(json));
  writeFileSync(bin, `#!/bin/sh\nprintf '%s\\n' "$*" > "${dir}/args"\ncat "${dir}/answer.json"\nexit ${code}\n`);
  chmodSync(bin, 0o755);
  process.env.SHEPHERDR_HERDR_TASK = bin;
  return () => readFileSync(join(dir, "args"), "utf8").trim();
}

test("Resume refused by the CLI: its words are the error, and nothing else is said", async () => {
  const refused = "Can't check the space: mini, the machine that serves Shepherdr, can't be reached now. “Sweep” stays stopped and nothing was changed; try again once that machine answers.";
  const args = fake({ error: refused }, 1);
  await expect(scheduleTool({ id: 1, folder: "/w/app", machine: "vm" }, ["resume", "1"])).rejects.toThrow(refused);
  expect(args()).toBe("--on vm auto resume 1 --folder /w/app --json");
});

test("Resume done: the CLI's words, and whether it is still paused", async () => {
  fake({ id: 1, active: false, still_paused: "still paused by hand", said: "“Sweep” is back in the space “Shop”, but it is still paused by hand: resume it again to run it." }, 0);
  expect(resumeWords(await scheduleTool({ id: 1, folder: "/w/app" }, ["resume", "1"])))
    .toEqual({ said: "“Sweep” is back in the space “Shop”, but it is still paused by hand: resume it again to run it.", still: true });
});

test("a refusal in the app leaves out the command it names: the person can't run it there", async () => {
  fake({ error: "“Sweep” can't resume: the space “Shop” is archived. Nothing was changed: unarchive that space, or move it to a live space (/opt/x/mods/tasks/bin/shepherdr-task auto edit APP-A1 --space <space id> --folder /w/app), then resume it." }, 1);
  await expect(scheduleTool({ id: 1, folder: "/w/app" }, ["resume", "1"])).rejects.toThrow(
    /^“Sweep” can't resume: the space “Shop” is archived\. Nothing was changed: unarchive that space, or move it to a live space, then resume it\.$/);
  expect(forPeople("give it a new time (shepherdr-task auto edit APP-A1 --when 'once <day> <time>' --folder /w/app), then resume it.")).toBe("give it a new time, then resume it.");
  expect(forPeople("Can't check the space: mini can't be reached now (no answer).")).toBe("Can't check the space: mini can't be reached now (no answer).");
});

test("the Scheduled menu's answer: a refusal is {ok: false, error}, a resume its words, Run now and Pause a plain yes", async () => {
  const args = fake({ error: "“Sweep” can't resume: the space sp1 was removed. Nothing was changed: move it to a live space (shepherdr-task auto edit APP-A1 --space <space id> --folder /w/app), then resume it." }, 1);
  expect(await scheduleOp({ id: "1", folder: "/w/app" }, "resume")).toEqual({ ok: false, error: "“Sweep” can't resume: the space sp1 was removed. Nothing was changed: move it to a live space, then resume it." });
  expect(args()).toBe("auto resume 1 --folder /w/app --json");
  fake({ id: 1, active: true, said: "“Sweep” resumed in the space “Notes”: Every 30 minutes." }, 0);
  expect(await scheduleOp({ id: "1", folder: "/w/app" }, "resume")).toEqual({ ok: true, said: "“Sweep” resumed in the space “Notes”: Every 30 minutes." });
  const ran = fake({ id: 1, active: true }, 0);
  expect(await scheduleOp({ id: "1", folder: "/w/app", machine: "vm" }, "run")).toEqual({ ok: true });
  expect(ran()).toBe("--on vm auto run-now 1 --folder /w/app --json");
  fake({ id: 1, active: false, said: "unused" }, 0);
  expect(await scheduleOp({ id: "1", folder: "/w/app" }, "pause")).toEqual({ ok: true });
});

test("the service's automation action answers Run now, Pause and Resume through scheduleOp", () => {
  const main = readFileSync(join(import.meta.dir, "main.ts"), "utf8");
  const action = main.slice(main.indexOf('if (body?.type === "automation"'), main.indexOf("// Everything is never removed or archived"));
  expect(action).toContain('if (body.op === "run" || body.op === "pause" || body.op === "resume") {\n        const r = await scheduleOp(at, body.op);');
  expect(action).toContain("return json(r);");
});

test("a schedule's Resume answer: its words, and whether it is still paused", () => {
  expect(resumeWords({ id: 1, said: '"Sweep" resumed in the space "Shop": Every 30 minutes.' })).toEqual({ said: '"Sweep" resumed in the space "Shop": Every 30 minutes.' });
  expect(resumeWords({ said: '"Sweep" is back,\n resume it again.', still_paused: "still paused by hand" })).toEqual({ said: '"Sweep" is back, resume it again.', still: true });
  // an older shepherdr-task says nothing of its own: the action's plain yes
  expect(resumeWords({ id: 1, active: true })).toEqual({});
  expect(resumeWords(null)).toEqual({});
  expect(resumeWords({ said: "x".repeat(1000) }).said).toHaveLength(400);
});
