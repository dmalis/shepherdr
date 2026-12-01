// dmalis/shepherdr#730, slice 4: the settings file is copied once, as it was, before the grouped task settings; no key
// is rewritten (old values stay read: test/test_daily_note.py, settings-are-law.test.ts).
import { expect, test } from "bun:test";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { BEFORE, keepBefore } from "./settings-before.ts";

test("#730: the settings file as it was is kept once, and never touched again", () => {
  const dir = mkdtempSync(join(tmpdir(), "before-"));
  const file = join(dir, "settings.json");
  expect(keepBefore(file)).toBeNull();   // no file yet: nothing to keep
  const old = JSON.stringify({ everywhere: { tasks: { merge: "auto", assistant_rounds: 1 } } });
  writeFileSync(file, old);
  expect(keepBefore(file)).toBe(file + BEFORE);
  writeFileSync(file, JSON.stringify({ everywhere: { tasks: { merge: "checks" } } }));
  expect(keepBefore(file)).toBeNull();   // the next start: the first copy stays as it was
  expect(readFileSync(file + BEFORE, "utf8")).toBe(old);
});

test("#730: the service keeps it at its start, never under test", () => {
  const main = readFileSync(join(import.meta.dir, "main.ts"), "utf8");
  expect(main).toContain("if (!process.env.SHEPHERDR_TASK_STORE && !process.env.SHEPHERDR_NO_MIGRATE) keepBefore();");
});
