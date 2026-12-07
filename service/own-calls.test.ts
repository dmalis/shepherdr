// Assistant keeps its own calls: the service passes each chat ask Needs made the Assistant's own on to shepherdr-task's
// own-call, once per ask; and the words that make an ask one of those calls (web/shared/plain-ask.ts askAbout).
import { describe, expect, test } from "bun:test";
import { OwnCalls } from "./own-calls.ts";
import { askAbout } from "../web/shared/plain-ask.ts";
import { attentionOf } from "../web/shared/attention.ts";
import { plainAskOf } from "../web/shared/plain-ask.ts";
import type { Snapshot } from "../web/shared/types.ts";

const T0 = 1_000_000_000;
const snapOf = (words: string, decides: "assistant" | "person" = "assistant", turn = 7) => {
  const s = {
    host: "mac", machines: [{ machine: "mac", name: "mac", here: true, status: "on" }], tasks: [], needs: [], last: { "shop/assistant": turn },
    places: [{ id: "shop", name: "shop", chat: "shop/assistant", machine: null, shepherdr: "running", asks: plainAskOf({ who: "agent", text: words, at: T0 }, turn) }],
    config: { all: { decides }, spaces: {}, repos: [], secrets: [], plugins: [] },
  } as unknown as Snapshot;
  return { ...s, attention: attentionOf(s, T0 + 1) };
};

describe("the note to the Assistant", () => {
  test("an own call goes to shepherdr-task once per ask, with its space, key, subject and words", () => {
    const sent: string[][] = [];
    const calls = new OwnCalls((a) => sent.push(a));
    const s = snapOf("Do you want me to restart the deploy task?");
    calls.stamp(s);
    calls.stamp(s);
    expect(sent).toEqual([["own-call", "--space", "shop", "--key", "chat:shop:7", "--about", "restart", "Do you want me to restart the deploy task?"]]);
    // the same chat asking again in a later turn is a new ask
    calls.stamp(snapOf("Do you want me to restart the deploy task?", "assistant", 8));
    expect(sent.map((a) => a[4])).toEqual(["chat:shop:7", "chat:shop:8"]);
  });

  test("an ask that stays the developer's sends nothing", () => {
    const sent: string[][] = [];
    const calls = new OwnCalls((a) => sent.push(a));
    calls.stamp(snapOf("Do you want me to restart the deploy task?", "person"));
    calls.stamp(snapOf("Which name do you prefer for the page?"));
    expect(sent).toEqual([]);
  });
});

describe("what an ask is about", () => {
  test.each([
    ["Can you Mark as done the uninstall fix?", "landing"],
    ["Should I merge it now?", "landing"],
    ["Want me to restart Deploy check and rollback?", "restart"],
    ["Shall I resume the two stopped tasks?", "restart"],
    ["Should I retry the checks?", "retry"],
    ["Run the reviewer again?", "retry"],
    ["Should I run the optional device check?", "optional-check"],
    ["Which name do you prefer?", undefined],
    ["Do you want the dark or the light header?", undefined],
    // #1173 (item 9): only the person applies a preset, so an ask about one is never the Assistant's own call
    ["The Prototype preset suggests Live product once a task merges: switch this space to it?", undefined],
    ["Apply the Live product preset now that it lands on main?", undefined],
    ["Should I merge it now, under the Prototype preset's rules?", "landing"],
    ["Should I merge the prototype UI now?", "landing"],
  ] as const)("%s → %s", (words, about) => {
    expect(askAbout(words)).toBe(about);
  });
});

describe("a preset's switch is the person's (#1173)", () => {
  test.each([
    ["Live product is the recommended preset. Now that it is ready to merge, should I switch to it?", undefined],
    ["The Prototype preset says to suggest Live product once a task merges.\n\nWant me to switch this space to it?", undefined],
    ["Should I merge the prototype UI now?", "landing"],
    ["The Prototype preset is on here. Should I merge it now?", "landing"],
  ] as const)("%s → %s", (text, about) => {
    expect(plainAskOf({ who: "agent", text }, 3)?.about).toBe(about);
  });
});
