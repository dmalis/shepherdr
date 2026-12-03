// The service's one log (logs.ts, layer 4b): JSON Lines in the format test/fixtures/log-line.json names (shepherdr-task's
// is held to it too), the task and the cause on each line, secrets redacted, kept under a size bound by rotation.
import { afterEach, beforeEach, expect, test } from "bun:test";
import { chmodSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import FORMAT from "../test/fixtures/log-line.json";
import { openLog } from "./logs.ts";

let dir = "";
beforeEach(() => { dir = mkdtempSync(join(tmpdir(), "shep-logs-")); });
afterEach(() => rmSync(dir, { recursive: true, force: true }));
const read = (name = "service.jsonl") => readFileSync(join(dir, name), "utf8").trimEnd().split("\n").map((l) => JSON.parse(l));
const quiet = (over: object = {}) => openLog({ proc: "service", folder: dir, ...over });

test("a line is the one format, with the task and the cause", () => {
  const log = quiet();
  log.info("task started", { task: "SHOP-2", cause: "its schedule", automation: "nightly" });
  log.warn("slow");
  log.error("couldn't read it", { cause: new TypeError("not a list") });
  const [a, b, c] = read();
  expect(Object.keys(a).slice(0, FORMAT.keys.length)).toEqual(FORMAT.keys);
  expect([a.proc, a.pid, a.task, a.cause, a.msg, a.automation]).toEqual(["service", process.pid, "SHOP-2", "its schedule", "task started", "nightly"]);
  expect(a.at).toMatch(new RegExp(FORMAT.at));
  expect([a.level, b.level, c.level]).toEqual(FORMAT.levels);
  expect([b.task, b.cause]).toEqual([null, null]);
  expect(c.cause).toBe("TypeError: not a list");
});

test("a child logger carries its context, and no field overwrites the format", () => {
  quiet().child({ task: "SHOP-2", chat: "a1" }).info("x".repeat(50000), { proc: "not me", at: 1, level: "no" });
  const [line] = read();
  expect([line.task, line.chat, line.proc, line.level]).toEqual(["SHOP-2", "a1", "service", "info"]);
  expect(line.at).toMatch(new RegExp(FORMAT.at));
  expect(line.msg.length).toBeLessThan(10000);
});

test("secrets are redacted, in a field by its name and in any text by its shape", () => {
  const log = quiet();
  for (const [said] of FORMAT.redacted_text) log.error(said!, { cause: new Error(said), detail: said });
  log.info("fields", structuredClone(FORMAT.redacted_fields.in));
  const lines = read();
  FORMAT.redacted_text.forEach(([, kept], i) => expect([lines[i].msg, lines[i].cause, lines[i].detail]).toEqual([kept, `Error: ${kept}`, kept]));
  const { at, level, proc, pid, task, cause, msg, ...fields } = lines.at(-1);
  expect(fields).toEqual(FORMAT.redacted_fields.out);
});

test("the log file is its owner's alone", () => {
  const was = process.umask(0);
  try {
    const mode = () => statSync(join(dir, "service.jsonl")).mode & 0o777;
    quiet().info("new");
    expect(mode()).toBe(0o600);
    chmodSync(join(dir, "service.jsonl"), 0o644);
    quiet().info("an older file");
    expect(mode()).toBe(0o600);
  } finally { process.umask(was); }
});

test("the log is bounded and the newest lines are kept", () => {
  const log = quiet({ maxBytes: 1000, keep: 2 });
  for (let n = 0; n < 200; n++) log.info(`line ${n}`);
  expect(readdirSync(dir).sort()).toEqual(["service.jsonl", "service.jsonl.1", "service.jsonl.2"]);
  for (const f of readdirSync(dir)) expect(statSync(join(dir, f)).size).toBeLessThanOrEqual(1000);
  expect(read().at(-1).msg).toBe("line 199");
  expect(Number(read("service.jsonl.1").at(-1).msg.split(" ")[1]) + 1).toBe(Number(read()[0].msg.split(" ")[1]));
});

test("the supervisor's copy is the same line", () => {
  const said: string[] = [];
  quiet({ echo: (t: string) => said.push(t) }).info("here");
  expect(said.join("")).toBe(readFileSync(join(dir, "service.jsonl"), "utf8"));
});

test("logging never stops the work it records", () => {
  writeFileSync(join(dir, "a-file"), "");
  const round: any = { n: 1n };
  round.self = round;
  const log = openLog({ proc: "service", folder: join(dir, "a-file", "logs"), echo: () => { throw new Error("closed"); } });
  expect(() => log.error("nowhere to go", { odd: round })).not.toThrow();
  expect(() => quiet().error("odd", { odd: round })).not.toThrow();
});
