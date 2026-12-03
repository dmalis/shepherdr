// Layer 12b (docs/specs/layers/12-the-page.md): the service's read of the conversation store, behind the Conversations
// and marks switch. Each machine's store is read through its own shepherdr-task (`messages --json`, outbox.page_read:
// messages_of with the change log's cursor; communication.md G1, "through the task-command bridge", read only), from the
// cursor its last read gave, so a read while nothing moved sends nothing. The page gets each conversation in its space's
// chat with every mark as Delivery gives it (its state, what its sender sees of it, since when, its cause): it works
// none out (web/shared/marks.ts reads them). The service never writes the store.
//
// Interface:
//   pageConversations(store's, machine, tasks)  one machine's conversations as the page gets them
//   new ConversationReads(run, changed)         read(machines): each one's from its cursor (a machine out of reach keeps
//                                               its last; one no longer linked is dropped); page(tasks); leftOut()
import type { PageConversation, PageMark, PageMessage } from "../web/shared/marks.ts";
import { MARK, SEEN, type Kind, type ConversationState } from "../web/shared/protocol-gen.ts";

type StoreMark = { state: string; since: number; cause?: string; seen: string };
type StoreMessage = { id: string; kind: string; from: string; to: string[]; re?: string; body?: string; payload?: Record<string, unknown>; at: number; marks: Record<string, StoreMark> };
export type StoreConversation = { id: string; kind: string; state: string | null; space?: string; messages: StoreMessage[] };
/** outbox.page_read's answer: the cursor, and the conversations unless nothing moved since the one asked from */
export type StoreRead = { seq: number; same?: true; conversations?: StoreConversation[]; left_out?: number; left_out_by_space?: Record<string, number> };

/** how often a machine is asked whether its store moved, while a page is open and the switch is on */
export const CONVERSATIONS_EVERY = 3000;

const TASK_PARTY = /^(?:worker|reviewer|helper):([^#]+)/;
/** the tasks a conversation is about, its own first: its opener's `task:<ref>`, every task-scoped party of its
 *  messages, and the tasks of the questions a hand-up covers (byMessage: each message's own task, this machine's) */
function refsOf(c: StoreConversation, byMessage: Map<string, string>): string[] {
  const out = new Set<string>();
  const first = c.messages[0];
  if (first?.re?.startsWith("task:")) out.add(first.re.slice(5));
  for (const m of c.messages) {
    for (const a of [m.from, ...m.to]) {
      const t = TASK_PARTY.exec(a);
      if (t) out.add(t[1]!);
    }
    const covers = (m.payload as { covers?: unknown } | undefined)?.covers;
    for (const q of Array.isArray(covers) ? covers : []) if (byMessage.has(String(q))) out.add(byMessage.get(String(q))!);
  }
  return [...out];
}

const known = (m: StoreMark) => (MARK as readonly string[]).includes(m.state) && (SEEN as readonly string[]).includes(m.seen);

function pageMessage(m: StoreMessage): PageMessage {
  const marks: Record<string, PageMark> = {};
  for (const [to, k] of Object.entries(m.marks))
    marks[to] = { state: k.state as PageMark["state"], seen: k.seen as PageMark["seen"], since: k.since, ...(k.cause ? { cause: k.cause } : {}) };
  return {
    id: m.id, at: m.at, kind: m.kind as Kind, from: m.from, to: [...m.to],
    ...(m.re ? { re: m.re } : {}), ...(m.body ? { body: m.body } : {}), ...(m.payload ? { payload: m.payload } : {}), marks,
  };
}

/** one machine's conversations as the page gets them; one with a mark outside the contract is left out (never shown
 *  as something it isn't), and counted by ConversationReads */
export function pageConversations(got: StoreConversation[], machine: string | null, tasks: { id: string; name: string }[]): PageConversation[] {
  const out: PageConversation[] = [];
  const byMessage = new Map<string, string>();
  for (const c of got) {
    const ref = refsOf(c, new Map())[0];
    if (ref) for (const m of c.messages) byMessage.set(m.id, ref);
  }
  for (const c of got) {
    if (!c.messages.length || !c.space || c.messages.some((m) => !Object.values(m.marks).every(known))) continue;
    const mine = refsOf(c, byMessage).flatMap((ref) => tasks.filter((t) => t.id === (machine ? `${machine}:${ref}` : ref)));
    out.push({
      id: c.id, space: `p:${machine ? `${machine}:` : ""}${c.space}`, state: (c.state ?? "open") as ConversationState,
      ...(mine[0] ? { task: mine[0].id, about: mine[0].name } : {}), ...(mine.length > 1 ? { tasks: mine.map((t) => t.id) } : {}),
      messages: c.messages.map(pageMessage),
    });
  }
  return out;
}

export class ConversationReads {
  private got = new Map<string | null, { seq: number; list: StoreConversation[]; leftOut: Record<string, number> }>();
  constructor(private run: (machine: string | null, after: number) => Promise<StoreRead | null>, private changed: () => void) {}

  async read(machines: (string | null)[]): Promise<void> {
    let moved = false;
    for (const m of [...this.got.keys()]) if (!machines.includes(m)) { this.got.delete(m); moved = true; }
    await Promise.all(machines.map(async (m) => {
      const had = this.got.get(m);
      const r = await this.run(m, had?.seq ?? 0).catch(() => null);
      if (!r || (r.same && had)) return;
      this.got.set(m, { seq: r.seq, list: r.conversations ?? [], leftOut: r.left_out_by_space ?? {} });
      moved = true;
    }));
    if (moved) this.changed();
  }

  page(tasks: { id: string; name: string }[]): PageConversation[] {
    return [...this.got].flatMap(([m, g]) => pageConversations(g.list, m, tasks));
  }

  /** how many conversations aren't shown, by the chat they belong to (`p:[<machine>:]<space>`; 12d, #634: a chat
   *  says only its own): past each read's limit, or with a mark outside the contract */
  leftOut(): Record<string, number> {
    const out: Record<string, number> = {};
    const add = (m: string | null, space: string | undefined, n: number) => {
      if (!space || n <= 0) return;
      const k = `p:${m ? `${m}:` : ""}${space}`;
      out[k] = (out[k] ?? 0) + n;
    };
    for (const [m, g] of this.got) {
      for (const [space, n] of Object.entries(g.leftOut)) add(m, space, n);
      const shown = new Set(pageConversations(g.list, m, []).map((c) => c.id));
      for (const c of g.list) if (!shown.has(c.id)) add(m, c.space, 1);
    }
    return out;
  }
}
