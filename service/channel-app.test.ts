// dmalis/shepherdr#848 (fork/specs/channels.md, "The app says which one you're in"): Insiders' tab and installed app
// are named "Shepherdr Insiders", and a space whose project runs on another channel says which.
import { afterAll, describe, expect, test } from "bun:test";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { webFile } from "./static.ts";
import { projectChannel, elsewhereLabel } from "./channel.ts";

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
  const notes = join(root, "notes"), shop = join(root, "shop"), plain = join(root, "plain");
  for (const d of [notes, shop, plain]) mkdirSync(d);
  git(notes, "init", "-q"); git(shop, "init", "-q");
  git(notes, "config", "--local", "shepherdr.channel", "insiders");

  test("its repo's shepherdr.channel, else Stable's", async () => {
    expect(await projectChannel(notes)).toBe("insiders");
    expect(await projectChannel(shop)).toBe("stable");
    expect(await projectChannel(plain)).toBe("stable");
  });
  test("Insiders labels Stable's projects, never its own or the home folder", async () => {
    expect(await elsewhereLabel("insiders", notes, root)).toBeUndefined();
    expect(await elsewhereLabel("insiders", shop, root)).toBe("Stable");
    expect(await elsewhereLabel("insiders", root, root)).toBeUndefined();
  });
  test("Stable labels the Insiders project", async () => {
    expect(await elsewhereLabel("stable", notes, root)).toBe("Insiders");
    expect(await elsewhereLabel("stable", shop, root)).toBeUndefined();
  });
});
