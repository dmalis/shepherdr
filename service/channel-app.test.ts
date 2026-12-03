// dmalis/shepherdr#848 (docs/specs/channels.md, "The app says which one you're in"): Insiders' tab and installed app
// are named "Shepherdr Insiders", and a space whose project runs on another channel says which.
import { afterAll, describe, expect, test } from "bun:test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { webFile } from "./static.ts";
import { projectChannel, elsewhereLabel, outsideWork, coreProblem, assistantRefused, legacySession } from "./channel.ts";

const root = mkdtempSync(join(tmpdir(), "shep-chapp-"));
afterAll(() => rmSync(root, { recursive: true, force: true }));
writeFileSync(join(root, "index.html"), '<!doctype html><title>Shepherdr</title><meta name="apple-mobile-web-app-title" content="Shepherdr" />');
writeFileSync(join(root, "manifest-dark.webmanifest"), JSON.stringify({ name: "Shepherdr", short_name: "Shepherdr", id: "./" }));

describe("the app's name", () => {
  test("Stable's page and manifest are sent as built", async () => {
    expect(await webFile(root, "/", null).text()).toContain("<title>Shepherdr</title>");
    expect(JSON.parse(await webFile(root, "/manifest-dark.webmanifest", null).text()).name).toBe("Shepherdr");
  });
  test("Insiders' tab, home-screen title and installed app say Shepherdr Insiders", async () => {
    const page = await webFile(root, "/some/route", null, "Shepherdr Insiders").text();
    expect(page).toContain("<title>Shepherdr Insiders</title>");
    expect(page).toContain('name="apple-mobile-web-app-title" content="Shepherdr Insiders"');
    const m = JSON.parse(await webFile(root, "/manifest-dark.webmanifest", null, "Shepherdr Insiders").text());
    expect([m.name, m.short_name, m.id]).toEqual(["Shepherdr Insiders", "Shepherdr Insiders", "./"]);
  });
});

describe("a project's channel", () => {
  const git = (cwd: string, ...a: string[]) => Bun.spawnSync(["git", "-C", cwd, ...a]);
  // Insiders' home folder is the test folder (paths.ts WORK_HOME), the notes project's
  const notes = join(root, "development", "shepherdr-test"), shop = join(root, "shop"), plain = join(root, "plain");
  for (const d of [notes, shop, plain]) mkdirSync(d, { recursive: true });
  git(notes, "init", "-q"); git(shop, "init", "-q");
  git(notes, "config", "--local", "shepherdr.channel", "insiders");
  git(notes, "commit", "-q", "--allow-empty", "-m", "x");

  test("its repo's shepherdr.channel, else Stable's", async () => {
    expect(await projectChannel(notes)).toBe("insiders");
    expect(await projectChannel(shop)).toBe("stable");
    expect(await projectChannel(plain)).toBe("stable");
  });
  test("only the repo's own setting counts: a global one marks no project", async () => {
    const g = join(root, "gitconfig");
    writeFileSync(g, "[shepherdr]\n\tchannel = insiders\n");
    const was = process.env.GIT_CONFIG_GLOBAL;
    process.env.GIT_CONFIG_GLOBAL = g;
    try {
      expect(await projectChannel(shop)).toBe("stable");
      expect(await projectChannel(notes)).toBe("insiders");
    } finally {
      if (was === undefined) delete process.env.GIT_CONFIG_GLOBAL; else process.env.GIT_CONFIG_GLOBAL = was;
    }
  });
  test("Insiders labels everything outside its test folder as Stable's, ~ included", async () => {
    expect(await elsewhereLabel("insiders", notes, root, notes)).toBeUndefined();
    expect(await elsewhereLabel("insiders", join(notes, "docs"), root, notes)).toBeUndefined();
    expect(await elsewhereLabel("insiders", shop, root, notes)).toBe("Stable");
    expect(await elsewhereLabel("insiders", root, root, notes)).toBe("Stable");
  });
  test("Insiders' New space refuses a folder outside its test folder, in words, before making it", async () => {
    const words = "Shepherdr Insiders works only in ~/development/shepherdr-test.";
    for (const out of [root, shop, plain, join(root, "development"), notes + "-old", join(root, "gone")])
      expect(await outsideWork("Insiders", out, notes, root)).toBe(words);
    expect(await outsideWork("Insiders", notes, notes, root)).toBeUndefined();
    expect(await outsideWork("Insiders", join(notes, "not-made-yet"), notes, root)).toBeUndefined();
    const wt = join(root, "wt");   // a task's worktree, under the root: its repo's
    git(notes, "worktree", "add", "-q", wt);
    expect(await outsideWork("Insiders", wt, notes, root)).toBeUndefined();
    const made = readFileSync(join(import.meta.dir, "spaces.ts"), "utf8");
    expect(made.indexOf("outsideWork(")).toBeGreaterThan(0);
    expect(made.indexOf("outsideWork(")).toBeLessThan(made.indexOf('"mkdir"'));
  });
  test("a project the developer's move took to Insiders is Insiders' own; a line set by hand alone isn't", async () => {
    const moved = join(root, "moved");
    mkdirSync(moved, { recursive: true });
    git(moved, "init", "-q");
    git(moved, "config", "--local", "shepherdr.channel", "insiders");
    const words = "Shepherdr Insiders works only in ~/development/shepherdr-test.";
    expect(await outsideWork("Insiders", moved, notes, root)).toBe(words);
    writeFileSync(join(moved, ".git", "shepherdr-move.last.json"), JSON.stringify({ from: "stable", to: "insiders" }));
    expect(await outsideWork("Insiders", moved, notes, root)).toBeUndefined();
    expect(await elsewhereLabel("insiders", moved, root, notes)).toBeUndefined();
    expect(await elsewhereLabel("stable", moved, root)).toBe("Insiders");
    git(moved, "config", "--local", "--unset", "shepherdr.channel");   // moved back: Stable's again
    expect(await elsewhereLabel("insiders", moved, root, notes)).toBe("Stable");
  });
  test("Stable labels the Insiders project, never its own or ~", async () => {
    expect(await elsewhereLabel("stable", notes, root)).toBe("Insiders");
    expect(await elsewhereLabel("stable", shop, root)).toBeUndefined();
    expect(await elsewhereLabel("stable", root, root)).toBeUndefined();
  });
});

describe("Insiders' own core (hub.ts asks before it connects)", () => {
  const top = mkdtempSync(join(tmpdir(), "shep-core-"));
  afterAll(() => rmSync(top, { recursive: true, force: true }));
  const croot = join(top, "root"), env = { XDG_STATE_HOME: join(top, "state"), XDG_CONFIG_HOME: join(top, "config") };
  const coreJson = (id: string) => {
    mkdirSync(join(top, "state", "herdr-core", "shepherdr-insiders"), { recursive: true });
    writeFileSync(join(top, "state", "herdr-core", "shepherdr-insiders", "core.json"), JSON.stringify({ id }));
  };
  test("a core never started, one whose id isn't the recorded one, and a pinned socket are refused", () => {
    expect(coreProblem(croot, "shepherdr-insiders", env, top)).toContain("never started");
    mkdirSync(join(croot, "state"), { recursive: true });
    writeFileSync(join(croot, "state", "core.json"), JSON.stringify({ id: "core-1" }));
    coreJson("core-1");
    expect(coreProblem(croot, "shepherdr-insiders", env, top)).toBeUndefined();
    coreJson("core-2");
    expect(coreProblem(croot, "shepherdr-insiders", env, top)).toContain("a different core answers there");
    coreJson("core-1");
    mkdirSync(join(top, "config", "herdr-core"), { recursive: true });
    // the key bare or quoted (TOML's same key), with Insiders' own ids matching: refused all the same
    for (const pin of ['socket = "/run/one.sock"', '"socket" = "/run/stable.sock"', "'socket' = '/run/stable.sock'"]) {
      writeFileSync(join(top, "config", "herdr-core", "config.toml"), `# herdr-core\n${pin}\n[x]\n`);
      expect(coreProblem(croot, "shepherdr-insiders", env, top)).toContain("pins every session's socket");
    }
    // a socket key in a table is no pin
    writeFileSync(join(top, "config", "herdr-core", "config.toml"), '[x]\nsocket = "/run/one.sock"\n');
    expect(coreProblem(croot, "shepherdr-insiders", env, top)).toBeUndefined();
  });
  test("the hub never opens a refused core, and opens one that passes", async () => {
    // Hub.connect() itself, in a process of its own under a scratch root; the fake hc leaves a flag when started
    const at = join(top, "hub");
    mkdirSync(join(at, "root"), { recursive: true });
    writeFileSync(join(at, "root", "channel.json"), JSON.stringify({ channel: "insiders" }));
    writeFileSync(join(at, "hc"), '#!/bin/sh\ntouch "$HUB_FLAG"\nexit 1\n', { mode: 0o755 });
    const opened = async (setup: () => void) => {
      const flag = join(at, `flag-${Math.random().toString(36).slice(2)}`);
      setup();
      const script = `import { Hub } from ${JSON.stringify(join(import.meta.dir, "hub.ts"))};
        void new Hub().core(); await Bun.sleep(400); process.exit(0);`;
      const p = Bun.spawn(["bun", "-e", script], {
        env: { PATH: process.env.PATH, HOME: process.env.HOME, SHEPHERDR_ROOT: join(at, "root"), SHEPHERDR_SESSION: "shepherdr-insiders",
               SHEPHERDR_HC: join(at, "hc"), HUB_FLAG: flag, XDG_STATE_HOME: join(at, "state"), XDG_CONFIG_HOME: join(at, "config") },
        stdout: "ignore", stderr: "pipe" });
      const err = await new Response(p.stderr).text();
      await p.exited;
      return { opened: existsSync(flag), err };
    };
    const ids = (cid: string) => {
      mkdirSync(join(at, "root", "state"), { recursive: true });
      writeFileSync(join(at, "root", "state", "core.json"), JSON.stringify({ id: cid }));
      mkdirSync(join(at, "state", "herdr-core", "shepherdr-insiders"), { recursive: true });
      writeFileSync(join(at, "state", "herdr-core", "shepherdr-insiders", "core.json"), JSON.stringify({ id: cid }));
    };
    let r = await opened(() => {});
    expect(r.opened).toBe(false);
    expect(r.err).toContain("never started: run");
    r = await opened(() => {
      ids("core-1");
      mkdirSync(join(at, "config", "herdr-core"), { recursive: true });
      writeFileSync(join(at, "config", "herdr-core", "config.toml"), '"socket" = "/run/stable.sock"\n');
    });
    expect(r.opened).toBe(false);
    expect(r.err).toContain("pins every session's socket");
    r = await opened(() => writeFileSync(join(at, "config", "herdr-core", "config.toml"), ""));
    expect(r.opened).toBe(true);
  }, 20_000);
  test("the channel's health says whether the core passed", () => {
    const main = readFileSync(join(import.meta.dir, "main.ts"), "utf8");
    expect(main).toMatch(/"\/api\/channel"\) return json\(\{[^\n]*core: hub\.up[^\n]*jobs: jobs\.on && hub\.up/);
  });
});

describe("a fresh Insiders starts on its own", () => {
  test("it carries no other core's spaces or chat history; Stable carries its old session's as before", () => {
    expect(legacySession("/r/insiders", { SHEPHERDR_FROM_SESSION: "default" })).toBeNull();
    expect(legacySession(null, {})).toBe("default");
    expect(legacySession(null, { SHEPHERDR_FROM_SESSION: "old" })).toBe("old");
  });
  test("an Assistant starts only in its test folder, and on no other machine", async () => {
    const top = mkdtempSync(join(tmpdir(), "shep-asst-"));
    try {
      const work = join(top, "development", "shepherdr-test");
      mkdirSync(work, { recursive: true });
      const ins = { name: "insiders", label: "Insiders", root: join(top, "root") };
      expect(await assistantRefused(ins, { folder: work, machine: null }, work, top)).toBeUndefined();
      expect(await assistantRefused(ins, { folder: top, machine: null }, work, top)).toBe("Shepherdr Insiders works only in ~/development/shepherdr-test.");
      expect(await assistantRefused(ins, { folder: work, machine: "vm1" }, work, top)).toContain("no other machines");
      expect(await assistantRefused({ label: "Stable", root: null }, { folder: top, machine: "vm1" }, top, top)).toBeUndefined();
      const actions = readFileSync(join(import.meta.dir, "actions.ts"), "utf8");
      const fresh = actions.slice(actions.indexOf("async function startFresh("));
      expect(fresh.indexOf("assistantRefused(")).toBeGreaterThan(0);
      expect(fresh.indexOf("assistantRefused(")).toBeLessThan(fresh.indexOf('hc(["run"'));
    } finally { rmSync(top, { recursive: true, force: true }); }
  });
});
