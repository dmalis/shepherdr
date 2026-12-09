// dmalis/shepherdr#848 phase 2 (docs/specs/channels.md, "Phase 2, part 1"): Moving Stable up's two gates as Settings ›
// About shows them on Stable with Insiders beside it: the value the install step reads (Everywhere's when valid, else the
// declared default) and where it comes from; shown only where Insiders is installed.
import { afterAll, expect, test } from "bun:test";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { stableCardOn, stableMoves } from "./channel.ts";
import { channelHere } from "./paths.ts";

const home = mkdtempSync(join(tmpdir(), "shep-moves-"));
afterAll(() => rmSync(home, { recursive: true, force: true }));

test("no setting: 48 healthy hours and the end-to-end run, both the default", () => {
  expect(stableMoves({})).toEqual({ hours: 48, hoursFrom: "Default", e2e: true, e2eFrom: "Default", card: true, cardFrom: "Default" });
  expect(stableMoves(null)).toEqual({ hours: 48, hoursFrom: "Default", e2e: true, e2eFrom: "Default", card: true, cardFrom: "Default" });
});

test("the developer's lowered values show as set Everywhere; an invalid one is the default, as the install step reads it", () => {
  expect(stableMoves({ everywhere: { channels: { promote_hours: 8, promote_e2e: false, promote_card: false } } }))
    .toEqual({ hours: 8, hoursFrom: "From Everywhere", e2e: false, e2eFrom: "From Everywhere", card: false, cardFrom: "From Everywhere" });
  expect(stableMoves({ everywhere: { channels: { promote_hours: -1, promote_e2e: "no" } } }))
    .toEqual({ hours: 48, hoursFrom: "Default", e2e: true, e2eFrom: "Default", card: true, cardFrom: "Default" });
  expect(stableMoves({ everywhere: { channels: { promote_hours: 2.5 } } }).hours).toBe(48);
});

test("the rows show only where Insiders is installed beside Stable: its root's marker", () => {
  expect(channelHere("insiders", home)).toBe(false);
  const root = join(home, ".local", "share", "shepherdr-insiders");
  mkdirSync(root, { recursive: true });
  writeFileSync(join(root, "channel.json"), JSON.stringify({ channel: "insiders" }));
  expect(channelHere("insiders", home)).toBe(true);
  writeFileSync(join(root, "channel.json"), "{not json");
  expect(channelHere("insiders", home)).toBe(false);
  expect(channelHere("nightly", home)).toBe(false);
});

test("Approve Stable from a card is on unless Everywhere says off; anything else is the declared default (on)", () => {
  expect(stableCardOn(null)).toBe(true);
  expect(stableCardOn({ everywhere: { channels: { promote_card: false } } })).toBe(false);
  expect(stableCardOn({ everywhere: { channels: { promote_card: "no" } } })).toBe(true);
});
