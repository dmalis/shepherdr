// The Project vision plugin (dmalis/shepherdr#581): the path check the field uses, the words each state says, and the
// service's reading of shepherdr-task's answer (mods/tasks/bin/shepherdr_task/vision.py, `vision --json`).
import { expect, test } from "bun:test";
import { kb, visionAssistantLine, visionLine, visionPathProblem, visionTone } from "../web/shared/vision.ts";
import { chatPicks, lookOf, visionLook } from "./vision.ts";

test("the field refuses a path out of the project, and takes one that doesn't exist yet", () => {
  for (const out of ["/etc/passwd", "~/VISION.md", "../VISION.md", "docs/../../x", "C:\\x.md"]) expect(visionPathProblem(out)).toMatch(/leaves the project folder/);
  for (const ok of ["VISION.md", "docs/VISION.md", "apps/web/VISION.md", "not-there-yet.md"]) expect(visionPathProblem(ok)).toBeNull();
});

test("every state says what it is in words, never by colour alone", () => {
  expect(visionLine({ state: "used", path: "VISION.md" })).toBe("VISION.md · used");
  expect(visionLine({ state: "missing", path: "VISION.md" })).toBe("No vision file at VISION.md. Work goes on as usual.");
  expect(visionLine({ state: "unreadable", path: "VISION.md", why: "not a text file" })).toBe("Can’t read VISION.md (not a text file). Tasks start without it.");
  expect(visionLine({ state: "too_big", path: "VISION.md", bytes: 48 * 1024, cap: 16 * 1024 })).toBe("VISION.md is 48 KB, over the 16 KB limit: agents get only its path.");
  expect(visionLine({ state: "outside", path: "shared/VISION.md" })).toBe("This path leaves the project folder, so it isn’t used.");
  expect(visionLine({ state: "off", path: "VISION.md", here: true })).toBe("Off for this project");
  expect(visionLine({ state: "off", path: "VISION.md" })).toBe("Project vision is off everywhere");
  // a missing file is neutral, never a warning
  expect(visionTone({ state: "missing", path: "VISION.md" })).toBe("quiet");
  expect(visionTone({ state: "used", path: "VISION.md" })).toBe("ok");
  expect(visionTone({ state: "too_big", path: "VISION.md" })).toBe("warn");
  expect(visionTone({ state: "outside", path: "x" })).toBe("bad");
  // a size just over the limit never reads "16 KB, over the 16 KB limit"
  expect(kb(16 * 1024 + 1)).toBe("17 KB");
  // a used one too long for the Assistant's note is said, with its size; one in its note says nothing more
  expect(visionAssistantLine({ state: "used", path: "VISION.md", bytes: 9 * 1024, assistant: "command" })).toBe("At 9 KB it’s likely too long for the Assistant’s note, so the Assistant reads it by command before it plans work (an estimate: a space’s own settings can change that).");
  expect(visionAssistantLine({ state: "used", path: "VISION.md", bytes: 900, assistant: "note" })).toBe("The Assistant gets it in its session note.");
  // dmalis/shepherdr#620: a Claude Code Assistant, whatever its length up to the cap
  expect(visionAssistantLine({ state: "used", path: "VISION.md", bytes: 9 * 1024, assistant: "instructions" })).toBe("The Assistant gets it in its instructions each time it starts. A resumed conversation keeps the copy it started with until it compacts or starts fresh.");
  // its agent pick not known for sure where the look ran (another machine, no space here): by agent, never a guess
  expect(visionAssistantLine({ state: "used", path: "VISION.md", bytes: 900, assistant: "instructions_or_note" }))
    .toBe("How the Assistant gets it depends on its agent. Claude: in its instructions; Codex: in its session note. A resumed conversation keeps the copy it started with until it compacts or starts fresh.");
  expect(visionAssistantLine({ state: "used", path: "VISION.md", bytes: 9 * 1024, assistant: "instructions_or_command" }))
    .toBe("How the Assistant gets it depends on its agent. Claude: in its instructions; Codex: by command (too long for its note). A resumed conversation keeps the copy it started with until it compacts or starts fresh.");
  expect(lookOf({ state: "used", path: "VISION.md", assistant: "instructions_or_note" })?.assistant).toBe("instructions_or_note");
  expect(lookOf({ state: "used", path: "VISION.md", assistant: "maybe" })).not.toHaveProperty("assistant");
  expect(visionAssistantLine({ state: "used", path: "VISION.md", bytes: 900 })).toBeNull();
  expect(lookOf({ state: "used", path: "VISION.md", assistant: "instructions" })?.assistant).toBe("instructions");
  // the project's spaces differ (their own Assistant settings): each way with its spaces, by name
  expect(visionAssistantLine({ state: "used", path: "VISION.md", bytes: 9 * 1024, assistant: "instructions",
    assistantBySpace: [{ way: "command", spaces: ["shop"] }, { way: "instructions", spaces: ["shop-2", "shop-3"] }] }))
    .toBe("The Assistant gets it by command (too long for its note) in #shop and in its instructions in #shop-2, #shop-3. A resumed conversation keeps the copy it started with until it compacts or starts fresh.");
  const by = [{ way: "command", spaces: ["shop", 3] }, { way: "elsewhere", spaces: ["x"] }, { way: "note", spaces: ["blog"] }];
  expect(lookOf({ state: "used", path: "VISION.md", assistant: "note", assistant_by_space: by })?.assistantBySpace)
    .toEqual([{ way: "command", spaces: ["shop"] }, { way: "note", spaces: ["blog"] }]);
  expect(chatPicks({ sp1: { agent: "codex", model: "x" }, sp2: { agent: "other" }, sp3: null })).toEqual({ sp1: "codex" });
  expect(chatPicks(undefined)).toEqual({});
  // one way left: nothing to tell apart
  expect(lookOf({ state: "used", path: "VISION.md", assistant: "note", assistant_by_space: by.slice(0, 2) })).not.toHaveProperty("assistantBySpace");
});

test("shepherdr-task's answer: only what the page shows, the change time in ms, text only for a used file", () => {
  expect(lookOf({ state: "used", path: "VISION.md", bytes: 900, changed: 1_700_000_000, at: 1_700_000_000_123, text: "x" }))
    .toEqual({ state: "used", path: "VISION.md", bytes: 900, changed: 1_700_000_000_000, at: 1_700_000_000_123, text: "x" });
  expect(lookOf({ state: "too_big", path: "VISION.md", text: "secret" })).toEqual({ state: "too_big", path: "VISION.md" });
  expect(lookOf({ state: "used", path: "VISION.md", assistant: "command" })).toEqual({ state: "used", path: "VISION.md", assistant: "command" });
  expect(lookOf({ state: "used", path: "VISION.md", assistant: "anything" })).toEqual({ state: "used", path: "VISION.md" });
  expect(lookOf({ state: "nonsense", path: "x" })).toBeNull();
  expect(lookOf(null)).toBeNull();
});

const seen: string[][] = [];
const envs: Record<string, string | undefined>[] = [];
const local = (out: string, err = "") => ((argv: string[], o: { env?: Record<string, string | undefined> }) => {
  envs.push(o.env ?? {});
  seen.push(argv);
  return { stdout: new Response(out).body, stderr: new Response(err).body, exited: Promise.resolve(0) };
}) as any;
const remote = (code: number, stdout: string, stderr = "") => async (machine: string, argv: string[]) => {
  seen.push([machine, ...argv]);
  return { code, stdout, stderr };
};

test("here: shepherdr-task itself, moving no data; a task's kept copy by its id", async () => {
  seen.length = 0;
  envs.length = 0;
  expect(await visionLook("/r", null, { text: true }, null, local('{"state":"missing","path":"VISION.md"}'))).toEqual({ state: "missing", path: "VISION.md" });
  expect(seen[0]).toEqual(["shepherdr-task", "vision", "--folder", "/r", "--json", "--text"]);
  await visionLook("/r", null, { task: "SD-1", text: true }, null, local('{"state":"used","path":"VISION.md"}'));
  expect(seen[1]).toEqual(["shepherdr-task", "vision", "SD-1", "--folder", "/r", "--json"]);
  // a look moves no data (shepherdr-task's start-up move off), here as on another machine
  expect(envs.map((e) => e.SHEPHERDR_NO_MIGRATE)).toEqual(["1", "1"]);
});

test("another machine: read only through herdr-core's exec by shepherdr-task's path, never --on, never an install", async () => {
  seen.length = 0;
  expect(await visionLook("/r", "vm", {}, remote(0, 'noise\n{"state":"used","path":"VISION.md"}'))).toEqual({ state: "used", path: "VISION.md" });
  const [machine, ...argv] = seen[0]!;
  expect(machine).toBe("vm");
  expect(argv.slice(0, 2)).toEqual(["sh", "-c"]);
  expect(argv[2]).toContain("SHEPHERDR_NO_MIGRATE=1");
  expect(argv[2]).toContain('exec "$HOME/.local/bin/shepherdr-task"');
  expect(argv.slice(3)).toEqual(["shepherdr-task", "vision", "--folder", "/r", "--json"]);
  expect(argv).not.toContain("--on");
  // without it there, or with one too old, it says so and changes nothing; a failure is said, never an old answer
  await expect(visionLook("/r", "vm", {}, remote(127, "", "sh: not found"))).rejects.toThrow("Shepherdr isn't on vm.");
  await expect(visionLook("/r", "vm", {}, remote(2, "", "shepherdr-task: error: argument cmd: invalid choice: 'vision'"))).rejects.toThrow("vm's Shepherdr is older");
  await expect(visionLook("/r", "vm", {}, remote(1, "", "shepherdr-task: no such folder\n"))).rejects.toThrow("no such folder");
  await expect(visionLook("/r", "vm", {}, null)).rejects.toThrow("can't be checked from here");
});
