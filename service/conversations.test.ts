// Layer 12b (docs/specs/layers/12-the-page.md): the service reads each machine's conversation store (shepherdr-task
// messages, outbox.page_read: messages_of with the change log's cursor) and gives the page its conversations, each mark
// with what its sender sees of it, its cause and since when. The expected values are written by hand from the store's
// shape (outbox.py messages_of).
import { expect, test } from "bun:test";
import { ConversationReads, pageConversations, type StoreConversation, type StoreRead } from "./conversations.ts";

const T = 1_796_290_000_000;
const tasks = [{ id: "SHOP-7", name: "Fix login" }, { id: "mini:GARD-2", name: "Water the beds" }];
const held = (cause: string) => ({ state: "held", since: T, cause, seen: "not-yet-confirmed" });
const question = (id: string, space: string, ref: string, marks: Record<string, { state: string; since: number; seen: string; cause?: string }>): StoreConversation => ({
  id, kind: "question", state: "open", space,
  messages: [{ id, kind: "question", from: `worker:${ref}`, to: ["assistant:" + space], re: `task:${ref}`,
    body: "Keep it?", payload: { need: "decision", title: "Keep the session library?" }, at: T, marks }],
});

test("a store's conversations reach the page: its space's chat, the task it is about, every mark with its seen, cause and since", () => {
  const got = pageConversations([question("q1", "shop", "SHOP-7", { "assistant:shop": held("working") })], null, tasks);
  expect(got).toEqual([{
    id: "q1", space: "p:shop", state: "open", task: "SHOP-7", about: "Fix login",
    messages: [{ id: "q1", at: T, kind: "question", from: "worker:SHOP-7", to: ["assistant:shop"], re: "task:SHOP-7", body: "Keep it?",
      payload: { need: "decision", title: "Keep the session library?" },
      marks: { "assistant:shop": { state: "held", seen: "not-yet-confirmed", since: T, cause: "working" } } }],
  }]);
  // another machine's: its space and its task named with the machine, as the page names them
  const there = pageConversations([question("q2", "garden", "GARD-2", { "assistant:garden": held("starting") })], "mini", tasks);
  expect(there[0]).toMatchObject({ space: "p:mini:garden", task: "mini:GARD-2", about: "Water the beds" });
});

test("11a: every hold reason survives to the page, a newer one too", () => {
  for (const cause of ["working", "prompt-open", "developer-typing", "starting", "unreachable", "not-fetched", "no-agent", "not-safe", "too-old", "a-newer-cause"]) {
    const [c] = pageConversations([question("q", "shop", "SHOP-7", { "assistant:shop": held(cause) })], null, tasks);
    expect(c!.messages[0]!.marks["assistant:shop"]!.cause).toBe(cause);
  }
});

test("a mark outside the contract is never shown as something: its conversation is left out and counted", () => {
  const r = new ConversationReads(async () => ({ seq: 1, conversations: [
    question("bad", "shop", "SHOP-7", { "assistant:shop": { state: "read", since: T, seen: "read" } }),
    question("ok", "shop", "SHOP-7", { "assistant:shop": held("working") }),
  ], left_out: 2, left_out_by_space: { shop: 1, garden: 1 } }), () => {});
  return r.read([null]).then(() => {
    expect(r.page(tasks).map((c) => c.id)).toEqual(["ok"]);
    // 12d: each chat its own count (#634): the store's, and the one outside the contract in its space
    expect(r.leftOut()).toEqual({ "p:shop": 2, "p:garden": 1 });
  });
});

test("each machine is read from its cursor: nothing moved, nothing changes; a move is read whole; a failed read keeps the last", async () => {
  const asked: [string | null, number][] = [];
  let answer: Record<string, StoreRead | null> = { here: { seq: 4, conversations: [question("q1", "shop", "SHOP-7", { "assistant:shop": held("working") })], left_out: 0 },
    mini: { seq: 9, conversations: [question("q2", "garden", "GARD-2", { "assistant:garden": held("starting") })], left_out: 0 } };
  let changes = 0;
  const r = new ConversationReads(async (m, after) => { asked.push([m, after]); return answer[m ?? "here"] ?? null; }, () => changes++);
  await r.read([null, "mini"]);
  expect(asked).toEqual([[null, 0], ["mini", 0]]);
  expect(changes).toBe(1);
  expect(r.page(tasks).map((c) => c.id)).toEqual(["q1", "q2"]);
  answer = { here: { seq: 4, same: true }, mini: null };
  await r.read([null, "mini"]);
  expect(asked.slice(2)).toEqual([[null, 4], ["mini", 9]]);
  expect(changes).toBe(1);
  expect(r.page(tasks).map((c) => c.id)).toEqual(["q1", "q2"]);   // mini out of reach: its last conversations stay
  answer = { here: { seq: 5, conversations: [], left_out: 0 }, mini: null };
  await r.read([null, "mini"]);
  expect(changes).toBe(2);
  expect(r.page(tasks).map((c) => c.id)).toEqual(["q2"]);
  // a machine no longer linked is dropped
  await r.read([null]);
  expect(r.page(tasks)).toEqual([]);
});

test("a hand-up that covers several tasks' questions shows in each of those tasks' chats (the review's blocker)", () => {
  const handUp: StoreConversation = { id: "h1", kind: "hand-up", state: "closed", space: "shop", messages: [
    { id: "h1", kind: "hand-up", from: "assistant:shop", to: ["developer"], at: T, payload: { need: "decision", title: "Rename the flag?", covers: ["q7", "q8"] },
      marks: { developer: { state: "taken", since: T, seen: "delivered" } } },
    { id: "a1", kind: "answer", from: "developer", to: ["worker:SHOP-7", "worker:SHOP-8"], re: "h1", at: T + 1, payload: { outcome: "answered", pick: "keep" },
      marks: { "worker:SHOP-7": held("working"), "worker:SHOP-8": held("working") } },
  ] };
  const got = pageConversations([question("q7", "shop", "SHOP-7", { "assistant:shop": held("working") }), question("q8", "shop", "SHOP-8", { "assistant:shop": held("working") }), handUp],
    null, [...tasks, { id: "SHOP-8", name: "Dark mode" }]);
  expect(got.find((c) => c.id === "h1")).toMatchObject({ task: "SHOP-7", tasks: ["SHOP-7", "SHOP-8"] });
  // its answer's recipients name the tasks too, when no question of theirs was read
  const alone = pageConversations([handUp], null, [...tasks, { id: "SHOP-8", name: "Dark mode" }]);
  expect(alone[0]).toMatchObject({ tasks: ["SHOP-7", "SHOP-8"] });
});
