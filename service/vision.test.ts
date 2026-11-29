// The Project vision plugin (dmalis/shepherdr#581): the path check the field uses, the words each state says, and the
// service's reading of herdr-task's answer (mods/tasks/bin/herdr_task/vision.py, `vision --json`).
import { expect, test } from "bun:test";
import { kb, visionLine, visionPathProblem, visionTone } from "../web/shared/vision.ts";
import { lookOf, visionLook } from "./vision.ts";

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
});

test("herdr-task's answer: only what the page shows, the change time in ms, text only for a used file", () => {
  expect(lookOf({ state: "used", path: "VISION.md", bytes: 900, changed: 1_700_000_000, at: 1_700_000_000_123, text: "x" }))
    .toEqual({ state: "used", path: "VISION.md", bytes: 900, changed: 1_700_000_000_000, at: 1_700_000_000_123, text: "x" });
  expect(lookOf({ state: "too_big", path: "VISION.md", text: "secret" })).toEqual({ state: "too_big", path: "VISION.md" });
  expect(lookOf({ state: "nonsense", path: "x" })).toBeNull();
  expect(lookOf(null)).toBeNull();
});

const fake = (out: string, err = "") => (argv: string[]) => {
  seen.push(argv);
  return { stdout: new Response(out).body, stderr: new Response(err).body, exited: Promise.resolve(0) } as any;
};
const seen: string[][] = [];

test("a repo on another machine is asked there; a task's kept copy by its id; a failure is said, never an old answer", async () => {
  seen.length = 0;
  expect(await visionLook("/r", "vm", { text: true }, fake('{"state":"missing","path":"VISION.md"}'))).toEqual({ state: "missing", path: "VISION.md" });
  expect(seen[0]).toEqual(["herdr-task", "--on", "vm", "vision", "--folder", "/r", "--json", "--text"]);
  await visionLook("/r", null, { task: "SD-1", text: true }, fake('{"state":"used","path":"VISION.md"}'));
  expect(seen[1]).toEqual(["herdr-task", "vision", "SD-1", "--folder", "/r", "--json"]);
  await expect(visionLook("/r", "vm", {}, fake("", "herdr-task: vm can't be reached\n"))).rejects.toThrow("vm can't be reached");
});
