// dmalis/shepherdr#848 (fork/specs/channels.md, "The app says which one you're in"): Insiders' tab and installed app
// are named "Shepherdr Insiders", and a space whose project runs on another channel says which.
import { afterAll, describe, expect, test } from "bun:test";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { webFile } from "./static.ts";
import { projectChannel, elsewhereLabel, outsideWork } from "./channel.ts";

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
  test("Stable labels the Insiders project, never its own or ~", async () => {
    expect(await elsewhereLabel("stable", notes, root)).toBe("Insiders");
    expect(await elsewhereLabel("stable", shop, root)).toBeUndefined();
    expect(await elsewhereLabel("stable", root, root)).toBeUndefined();
  });
});
