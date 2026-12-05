import { expect, test } from "bun:test";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { MARKER, look, watchInstall, work, working } from "./restart-when-free.ts";

// Service restarts itself: after an install the service ends by itself once nothing is under way, and its unit starts
// the new code. These go through what main.ts uses: the installer's word in the data folder, work(), look().

function rig(busy: () => string | null = () => null) {
  const data = mkdtempSync(join(tmpdir(), "restart-when-free-"));
  const exits: number[] = [];
  return { data, exits, w: { data, busy, exit: () => { exits.push(Date.now()); } }, done: () => rmSync(data, { recursive: true, force: true }) };
}
const word = (data: string) => writeFileSync(join(data, MARKER), "1\n");

test("with no install's word the service stays", () => {
  const r = rig();
  try {
    expect(look(r.w)).toBe("none");
    expect(r.exits).toEqual([]);
  } finally { r.done(); }
});

test("a new install's word ends the service when nothing is under way, and is spent", () => {
  const r = rig();
  try {
    word(r.data);
    expect(look(r.w)).toBe("exit");
    expect(r.exits.length).toBe(1);
    expect(existsSync(join(r.data, MARKER))).toBe(false);
  } finally { r.done(); }
});

test("never while a send is on its way: it ends right after the send is done", async () => {
  const r = rig();
  try {
    let finish!: (v: string) => void;
    const send = work(() => new Promise<string>((res) => { finish = res; }));
    word(r.data);
    expect(working()).toBe(1);
    expect(look(r.w)).toBe("wait");
    expect(r.exits).toEqual([]);
    expect(existsSync(join(r.data, MARKER))).toBe(true);
    finish("went in");
    expect(await send).toBe("went in");
    expect(working()).toBe(0);
    expect(look(r.w)).toBe("exit");
    expect(r.exits.length).toBe(1);
  } finally { r.done(); }
});

test("a failed piece of work still counts as done", async () => {
  const r = rig();
  try {
    await expect(work(async () => { throw new Error("refused"); })).rejects.toThrow("refused");
    word(r.data);
    expect(look(r.w)).toBe("exit");
  } finally { r.done(); }
});

test("a voice call, a task tick or a mark being saved holds it too", () => {
  let why: string | null = "a voice call is on";
  const r = rig(() => why);
  try {
    word(r.data);
    expect(look(r.w)).toBe("wait");
    why = null;
    expect(look(r.w)).toBe("exit");
  } finally { r.done(); }
});

test("a word left for the code before this start is spent at start, and the looks find a new one", async () => {
  const r = rig();
  const said: string[] = [];
  try {
    word(r.data);
    const stop = watchInstall({ ...r.w, every: 20, log: (m) => said.push(m) });
    try {
      expect(existsSync(join(r.data, MARKER))).toBe(false);
      await Bun.sleep(80);
      expect(r.exits).toEqual([]);
      word(r.data);
      for (let i = 0; i < 50 && !r.exits.length; i++) await Bun.sleep(20);
      expect(r.exits.length).toBe(1);
      expect(said.join(" ")).toContain("Starting again on the new install");
    } finally { stop(); }
  } finally { r.done(); }
});

test("the page's writes, a call's actions and the held sends go through work() (main.ts, actions.ts)", () => {
  const main = readFileSync(join(import.meta.dir, "main.ts"), "utf8");
  expect(main).toContain('req.method === "GET" || req.method === "HEAD" ? route() : work(route)');
  expect(main).toContain("watchInstall({ data: DATA");
  // a call's send and actions don't come as a page's write: counted where the call makes them
  expect(main).toContain("await work(() => act(hub, { type: \"send\", chat: key, text, human: true }, compat))");
  expect(main).toContain("const r = await work(() => doAction(body));");
  // act() and doAction() are reached only from those, the page's writes, and the held line's own passes
  const actions = readFileSync(join(import.meta.dir, "actions.ts"), "utf8");
  expect(actions).toContain("await work(() => sendFromChat(");
  expect(actions).toContain("await work(() => hub.send(f.addr, f.text))");
  expect(actions).toContain("await work(() => act(w.hub, w.b, w.compat))");
});
