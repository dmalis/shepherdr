// The contract: the typed protocol (protocol/ at the repo's root) read in TypeScript, the same way
// mods/tasks/bin/shepherdr_task/protocol.py reads it in Python. Nothing sends with it yet: Delivery will.
//
// Interface:
//   Contract.load(data = DATA)       the registry, the schemas and the built-in role profiles, from the generated
//                                    module (bin/protocol-gen), so the installed service needs no protocol/ folder.
//   contract.roleProblems(profile)   why a role profile is refused ([] when it is taken): its schema, then the registry.
//   contract.lint()                  what keeps the set small (every act a kind, every opener a closer, every kind a
//                                    reader, outcomes its closer allows, limits the schemas agree with).
//   contract.seen(mark)              what a sender sees of a mark: delivered, not-delivered, not-yet-confirmed or
//                                    withdrawn (kinds.json's seen; Delivered only from taken, layer 9).
//   contract.stallLimit(table, value) G7's limit in minutes for an agent state, a mark or a held cause; null is an
//                                    explicit none.
//   contract.conversations(roles, maySettle)
//                                    an in-memory book of conversations; .take(message, caller) checks one message in
//                                    protocol/README.md's order and answers as a fixture step does. caller, the caller
//                                    check's answer, is required: it is the sender, whatever the message's from says.
// Both languages play every fixture in protocol/fixtures and must give the same answers (test/test_protocol.py).
import {
  Act, AGENT_STATE, AnswerOutcome, Closer, HELD_CAUSE, MARK, SEEN, ConversationState as State, DATA, Delivery, Expect, Kind, Position, Reach, Refusal, ResultOutcome,
  RoleScope, WakeParty, Writes,
} from "../../web/shared/protocol-gen.ts";
import type { AgentState, HeldCause, Mark, ProtocolData, Seen } from "../../web/shared/protocol-gen.ts";
import { allFinite, canonical, follow, schemaErrors, type Obj } from "./schema.ts";

// The registry and messages are JSON the schemas have already checked: read them as plain records.
// deno-lint-ignore no-explicit-any
type Rec = Record<string, any>;
/** A stall table and a value from its own closed set: a union of pairs, so a union of tables can't widen the value. */
type StallPair = ["agent_state", AgentState] | ["mark", Mark] | ["held_cause", HeldCause];
type Expectation = string | { refused: string };
export type Limit = { field: string; limit: number; got: number };

const ADDRESS = /^([a-z][a-z0-9-]*):(?:([A-Za-z0-9._-]+):)?([A-Za-z0-9._/-]+?)(?:#([0-9]+))?$/;
const KIND = /^[a-z][a-z0-9-]{0,39}$/;
const TOPIC = "topic:";
// The outcomes that end work as finished, so its landing comes first (the open-under refusal), as protocol.py's _ENDS
const ENDS: string[] = [ResultOutcome.DONE, ResultOutcome.MERGED, ResultOutcome.CLOSED, ResultOutcome.ABANDONED];
/** A many-part question's parts each have their own id (an answer names a part by it). */
function partsApart(parts: Rec[] | undefined): boolean {
  const ids = (parts ?? []).map((x) => x.id);
  return new Set(ids).size === ids.length;
}

/** One shape for a many-part question's answer (#833): answered, it names every part once by its id, each pick one of
 *  that part's own choices, a part with none answered in words, and no pick for the whole; no answer needed carries no parts; a question with no parts
 *  takes none. protocol.py's _answers_its_parts. */
function answersItsParts(parts: Rec[] | undefined, p: Rec): boolean {
  if (parts === undefined || p.outcome !== AnswerOutcome.ANSWERED) return !("parts" in p);
  if ("pick" in p || !("parts" in p)) return false;
  const asked = new Map(parts.map((x) => [x.id as string, x]));
  const named = (p.parts as Rec[]).map((a) => a.part as string).sort();
  const want = [...asked.keys()].sort();
  if (named.length !== want.length || named.some((n, i) => n !== want[i])) return false;
  return (p.parts as Rec[]).every((a) => {
    const part = asked.get(a.part)!;
    // a part with choices takes one of them; a part with none takes words, never an invented pick
    if (!("options" in part)) return said(a) && !("pick" in a);
    return !("pick" in a) || (part.options as Rec[]).some((o) => o.id === a.pick);
  });
}

function said(a: Rec): boolean {
  return String(a.words ?? "").trim() !== "";
}

/** A question with no choices and no parts is answered only in words, never a pick or blank words invented for it.
 *  protocol.py's _fits. */
function fits(q: Rec, p: Rec): boolean {
  if (p.outcome !== AnswerOutcome.ANSWERED || "options" in q || "parts" in q) return true;
  return !("pick" in p) && said(p);
}

const PRINT = ["act", "kind", "from", "to", "re", "supersedes", "made", "body", "refs", "payload"]; // print-is-the-whole-envelope

/** One address, read: its position, its role's profile, and the task or project it lives in. */
export class Party {
  position: string | null = null;
  profile: Rec | null = null;
  home: string | null = null;

  constructor(readonly address: unknown, profiles: Record<string, Rec>) {
    if (address === Position.DEVELOPER || address === Position.SHEPHERDR) this.position = address;
    else if (typeof address === "string" && address.startsWith(TOPIC)) this.position = Position.TOPIC;
    else {
      const m = typeof address === "string" ? ADDRESS.exec(address) : null;
      this.profile = m ? (profiles[m[1]] ?? null) : null;
      this.position = this.profile ? this.profile.position : null;
      this.home = m ? m[3] : null;
    }
  }

  get scope(): string | null {
    return this.profile ? this.profile.scope : null;
  }
}

/** What the protocol answers for one message, the same shape Python's Answer.as_dict() has. */
export class Answer {
  constructor(readonly expect: Expectation, readonly state: Record<string, string> = {},
    readonly reaches: Record<string, string> = {}, readonly limit: Limit[] | null = null) {}

  get refused(): string | null {
    return typeof this.expect === "object" ? this.expect.refused : null;
  }

  asDict(): Rec {
    const d: Rec = { expect: this.expect, state: this.state, reaches: this.reaches };
    if (this.limit && this.limit.length) d.limit = this.limit;
    return JSON.parse(canonical(d));
  }
}

const refused = (reason: string) => new Answer({ refused: reason });

export class Contract {
  registry: Rec;
  /** Checked only through schemaErrors. */
  schemas: ProtocolData["schemas"];
  /** Every schema by its $id, read as data. */
  schemaDocs = new Map<string, Obj>();
  kinds: Record<string, Rec>;
  acts: Record<string, Rec>;
  builtin: Record<string, Rec> = {};
  /** The states an obligation is still live in: those a resolve may close (kinds.json's acts' moves). */
  live: string[];

  constructor(data: ProtocolData) {
    this.registry = data.kinds as Rec;
    this.schemas = data.schemas;
    for (const s of Object.values(data.schemas)) this.schemaDocs.set((s as Obj).$id as string, s as Obj);
    this.kinds = this.registry.kinds;
    this.acts = this.registry.acts;
    for (const p of Object.values(data.roles) as Rec[]) this.builtin[p.role] = p;
    this.live = this.acts[Act.RESOLVE].moves.from;
  }

  /** G7: minutes before this agent state, mark or held cause shows as stalled; null is an explicit none. */
  stallLimit(...[table, value]: StallPair): number | null {
    return this.registry.stall_limits[table][value];
  }

  /** What a sender sees of this mark: delivered, not delivered, not yet confirmed, or withdrawn (#833, promise 2).
   *  kinds.json's seen table alone decides it. */
  seen(mark: Mark): Seen {
    if (!(MARK as readonly string[]).includes(mark)) throw new RangeError(`not a mark: ${mark}`);
    return this.registry.seen[mark];
  }

  static load(data: ProtocolData = DATA): Contract {
    return new Contract(data);
  }

  roleProblems(profile: Rec, others: Record<string, Rec> = this.builtin): string[] {
    const errs = schemaErrors(this.schemas, "role.schema.json", profile);
    if (errs.length) return errs.map(([p, k]) => `schema: ${p || "(profile)"} ${k}`);
    const out: string[] = [];
    if (profile.role in others && others[profile.role] !== profile) out.push(`the role ${profile.role} exists already`);
    const pos = profile.position;
    for (const k of profile.sends as string[]) {
      if (!(k in this.kinds)) out.push(`sends ${k}: no such kind`);
      else if (!this.kinds[k].from.includes(pos)) out.push(`sends ${k}: only ${this.kinds[k].from.join(", ")} send it`);
    }
    for (const k of profile.receives as string[]) {
      if (!(k in this.kinds)) out.push(`receives ${k}: no such kind`);
      else if (!this.kinds[k].to.includes(pos)) out.push(`receives ${k}: only ${this.kinds[k].to.join(", ")} receive it`);
    }
    for (const s of (profile.subscribes ?? []) as Rec[]) {
      if (!(s.kind in this.kinds)) out.push(`subscribes to ${s.kind}: no such kind`);
    }
    if (profile.writes === Writes.CODE && profile.scope === RoleScope.TASK && Object.values(others).some((o) =>
      o.writes === Writes.CODE && o.scope === RoleScope.TASK && o.role !== profile.role)) {
      out.push("a task has one writer already");
    }
    return out;
  }

  lint(): string[] {
    const out: string[] = [];
    const byCode = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);
    for (const name of Object.keys(this.acts)) {
      const mine = Object.keys(this.kinds).filter((k) => this.kinds[k].act === name).sort(byCode);
      if (!mine.length) out.push(`act ${name} has no kind`);
      const listed = [...(this.schemaDocs.get(`acts/${name}.schema.json`) as Rec).properties.kind.enum].sort(byCode);
      if (canonical(listed) !== canonical(mine)) {
        out.push(`act ${name}: its schema lists ${JSON.stringify(listed)}, kinds.json ${JSON.stringify(mine)}`);
      }
    }
    const receivers = new Set(Object.values(this.builtin).flatMap((p) => p.receives as string[]));
    for (const [name, k] of Object.entries(this.kinds)) {
      if (!(receivers.has(name) || k.to.includes(Position.DEVELOPER) || k.to.includes(Position.TOPIC))) {
        out.push(`kind ${name} has no reader`);
      }
      if (k.from.length === 1 && k.from[0] === Position.STAFF && k.to.includes(Position.DEVELOPER)) {
        out.push(`kind ${name}: staff writes to the developer`);
      }
      if (this.acts[k.act].opens) {
        if (!k.resolve_by?.length) out.push(`opener ${name} has no closer`);
        if (!k.resolved_with?.length) out.push(`opener ${name} has no resolve kind`);
        for (const closer of (k.resolved_with ?? []) as string[]) {
          if (!(closer in this.kinds) || this.kinds[closer].act !== Act.RESOLVE) {
            out.push(`opener ${name} closes with ${closer}, not a resolve kind`);
            continue;
          }
          const allowed = this.outcomesOf(closer);
          for (const o of (k.outcomes ?? []) as string[]) {
            if (!allowed.includes(o)) out.push(`opener ${name}: outcome ${o} is not one ${closer} can carry`);
          }
        }
        for (const o of (k.wakes?.on ?? []) as string[]) {
          if (!(k.outcomes ?? []).includes(o)) out.push(`opener ${name} wakes on ${o}, not one of its outcomes`);
        }
      }
      for (const target of (k.direct_on ?? []) as string[]) {
        if (!(target in this.kinds) || !this.acts[this.kinds[target].act].opens) {
          out.push(`kind ${name} directs ${target}, which opens nothing`);
        }
      }
    }
    for (const closer of Object.keys(this.kinds).filter((k) => this.kinds[k].act === Act.RESOLVE)) {
      if (!Object.values(this.kinds).some((d) => (d.resolved_with ?? []).includes(closer))) {
        out.push(`resolve kind ${closer} closes nothing`);
      }
    }
    for (const [table, values] of [["agent_state", AGENT_STATE], ["mark", MARK], ["held_cause", HELD_CAUSE]] as const) {
      const have = Object.keys(this.registry.stall_limits[table]);
      for (const v of values) {
        if (!have.includes(v)) out.push(`stall_limits.${table} has no limit or explicit none for ${v}`);
      }
      for (const extra of have.filter((h) => !(values as readonly string[]).includes(h)).sort()) {
        out.push(`stall_limits.${table} names ${extra}, not one of the set`);
      }
    }
    for (const [name, a] of Object.entries(this.acts)) {
      const mv = a.moves;
      const bad = a.opens
        ? mv === null || mv.from.length !== 0 || mv.to === null || !("supersedes" in mv)
        : mv !== null && (mv.from.length === 0 || "supersedes" in mv); // an act on a conversation moves from a state
      if (bad) out.push(`act ${name}: opens and its moves disagree`);
    }
    const seen: Rec = this.registry.seen;
    for (const v of MARK) if (!(v in seen)) out.push(`seen has no delivery state for ${v}`);
    for (const [mark, state] of Object.entries(seen)) {
      if (mark !== "about" && !(SEEN as readonly string[]).includes(state)) out.push(`seen.${mark} is ${state}, not one of the set`);
    }
    const limits = this.registry.limits;
    const common = (this.schemaDocs.get("common.schema.json") as Rec).definitions;
    for (const [key, got] of [["title_chars", common.ref.properties.title.maxLength],
      ["option_label_chars", common.option.properties.label.maxLength],
      ["summary_chars", common.ref.properties.summary.maxLength]] as [string, number][]) {
      if (limits[key] !== got) out.push(`limits.${key} is ${limits[key] ?? null}, the schema says ${got}`);
    }
    return out;
  }

  private outcomesOf(resolveKind: string): string[] {
    let node = (this.schemaDocs.get("acts/resolve.schema.json") as Rec).definitions[resolveKind].properties.outcome;
    if ("$ref" in node) node = follow(this.schemaDocs, "acts/resolve.schema.json", node.$ref)[1];
    return node.enum;
  }

  conversations(roles: Rec[] = [], maySettle?: (conversation: string, sender: string) => boolean,
    launchLive?: (conversation: string) => boolean): Conversations {
    return new Conversations(this, roles, maySettle, launchLive);
  }
}

type Conv = { kind: string; message: Rec; state: string; holds: { id: string; from: string }[]; revision: number };

/** One machine's book of messages and conversations, in memory: what Delivery will keep on disk. */
export class Conversations {
  profiles: Record<string, Rec>;
  maySettle: (conversation: string, sender: string) => boolean;
  // The Review ledger's answer to "is a reviewer launch live under this work" (layer 8): the schema can't see a
  // launch, so a finished end waits for it as for anything open under it (open-under). None: never live.
  launchLive: (conversation: string) => boolean;
  messages = new Map<string, { print: string; message: Rec; answer: Answer }>();
  convs = new Map<string, Conv>();
  states = new Map<string, string>();
  projectOf = new Map<string | null, string | null>();

  constructor(readonly c: Contract, roles: Rec[] = [], maySettle?: (conversation: string, sender: string) => boolean,
    launchLive?: (conversation: string) => boolean) {
    this.profiles = { ...c.builtin };
    for (const p of roles) this.profiles[p.role] = p;
    this.maySettle = maySettle ?? (() => true);
    this.launchLive = launchLive ?? (() => false);
  }

  party(address: unknown): Party {
    return new Party(address, this.profiles);
  }

  state(id: string): string | null {
    return this.states.get(id) ?? null;
  }

  private sameTask(a: Party, b: Party): boolean {
    if (a.scope === b.scope) return a.home === b.home;
    const [task, proj] = a.scope === RoleScope.TASK ? [a, b] : [b, a];
    return (this.projectOf.get(task.home) ?? null) === proj.home;
  }

  private is(closer: string, sender: string, opener: Rec): boolean {
    if (closer === Closer.SENDER) return sender === opener.from;
    if (closer === Closer.RECIPIENT) return opener.to.includes(sender);
    const p = this.party(sender);
    if (closer === Closer.ASSISTANT) {
      return p.position === Position.ASSISTANT && (sender === opener.from || opener.to.includes(sender));
    }
    return p.position === closer;
  }

  private under(cid: string): string[] {
    const out: string[] = [];
    for (const [oid, conv] of this.convs) {
      const seen = new Set<string>();
      let up: string | undefined = conv.message.re ?? undefined;
      while (up !== undefined && !seen.has(up)) {
        if (up === cid) {
          out.push(oid);
          break;
        }
        seen.add(up);
        up = this.convs.get(up)?.message.re ?? undefined;
      }
    }
    return out;
  }

  /** Who a hold holds: the recipients of a live conversation with a hold. A hold ends with its task, so a closed
   * task's holds hold no one (protocol.py's _held_homes). */
  private heldHomes(): Set<string | null> {
    const homes = new Set<string | null>();
    for (const conv of this.convs.values()) {
      if (conv.holds.length && this.c.live.includes(conv.state)) for (const a of conv.message.to) homes.add(this.party(a).home);
    }
    return homes;
  }

  /** Check one message, record it when accepted, and answer as a fixture step does. caller is the caller check's
   * answer (#750): from becomes it, whatever the message says. */
  take(message: Rec, caller: string | null): Answer {
    if (!allFinite(message)) return new Answer(Expect.INVALID); // one numeric domain, before any check or print
    const m: Rec = { ...message, from: caller };
    const c = this.c;
    const v = m.v;
    if (Number.isInteger(v) && (v as number) > c.registry.version) return refused(Refusal.UNSUPPORTED_VERSION);
    const kind = m.kind;
    if (typeof kind === "string" && !(kind in c.kinds) && KIND.test(kind)) return refused(Refusal.UNKNOWN_KIND);
    const errs = schemaErrors(c.schemas, "envelope.schema.json", m);
    if (errs.length || c.kinds[kind].act !== m.act) {
      const limit: Limit[] = errs.filter(([, k]) => k === "maxLength") // each once: schemaErrors names it once
        .map(([p, , lim, got]) => ({ field: p, limit: lim!, got: got! })).sort((a, b) =>
        a.field < b.field ? -1 : a.field > b.field ? 1 : a.limit - b.limit || a.got - b.got);
      return new Answer(Expect.INVALID, {}, {}, limit.length ? limit : null);
    }
    if (kind === Kind.QUESTION && !partsApart(m.payload.parts)) return new Answer(Expect.INVALID); // one id per part
    const mid: string = m.id;
    const printed = canonical(Object.fromEntries(PRINT.filter((f) => f in m).map((f) => [f, m[f]])));
    const first = this.messages.get(mid);
    if (first) {
      if (first.print !== printed) return refused(Refusal.SAME_ID_OTHER_PRINT);
      return new Answer(Expect.DUPLICATE, first.answer.state, first.answer.reaches);
    }
    const k = c.kinds[kind];
    const sender = this.party(m.from);
    if (sender.position === null || !k.from.includes(sender.position) ||
      (sender.profile !== null && !sender.profile.sends.includes(kind))) return refused(Refusal.WRONG_SENDER);
    for (const to of m.to as string[]) {
      const r = this.party(to);
      if (r.position === null || !k.to.includes(r.position) ||
        (r.profile !== null && !r.profile.receives.includes(kind))) return refused(Refusal.WRONG_RECIPIENT);
      if (sender.position === Position.STAFF && r.position === Position.DEVELOPER) return refused(Refusal.WRONG_RECIPIENT);
      if (sender.position === Position.STAFF && r.position === Position.STAFF && !this.sameTask(sender, r)) {
        return refused(Refusal.WRONG_RECIPIENT);
      }
    }
    const act: string = m.act;
    const changes: Record<string, string> = {};
    const effects: (() => void)[] = []; // run once every check passed
    const extra: Record<string, string> = {}; // recipients a resolve adds (a covered question's asker)
    const reId: string | undefined = m.re ?? undefined;
    const p: Rec = m.payload ?? {};
    const moves = c.acts[act].moves; // the one transition table
    if (c.acts[act].opens) {
      if (reId !== undefined && !this.convs.has(reId)) return refused(Refusal.UNKNOWN_CONVERSATION);
      const sup: string | undefined = m.supersedes ?? undefined;
      if (sup !== undefined) {
        const old = this.convs.get(sup);
        if (!old) return refused(Refusal.UNKNOWN_CONVERSATION);
        if (old.kind !== kind || old.message.from !== m.from) return refused(Refusal.WRONG_TARGET);
        if (!moves.supersedes.from.includes(old.state)) return refused(Refusal.CLOSED);
        changes[sup] = moves.supersedes.to;
      }
      for (const cid of (p.covers ?? []) as string[]) {
        const q = this.convs.get(cid);
        if (!q) return refused(Refusal.UNKNOWN_CONVERSATION);
        if (q.kind !== Kind.QUESTION) return refused(Refusal.WRONG_TARGET);
        if ("parts" in q.message.payload) return refused(Refusal.WRONG_TARGET); // one pick can't answer each part
        if (!c.live.includes(q.state)) return refused(Refusal.CLOSED); // settled once, never handed up again
      }
      changes[mid] = moves.to;
    } else if (act === Act.INFORM) {
      if (reId !== undefined && !this.messages.has(reId)) return refused(Refusal.UNKNOWN_CONVERSATION);
      const sup: string | undefined = m.supersedes ?? undefined;
      if (sup !== undefined) {
        const old = this.messages.get(sup);
        if (!old) return refused(Refusal.UNKNOWN_CONVERSATION);
        const om = old.message;
        const op: Rec = om.payload ?? {};
        if (om.kind !== kind || om.from !== m.from ||
          ((k.coalesce ?? []) as string[]).some((x) => canonical(op[x] ?? null) !== canonical(p[x] ?? null))) {
          return refused(Refusal.WRONG_TARGET);
        }
        if (this.states.get(sup) === State.SUPERSEDED) return refused(Refusal.CLOSED);
        changes[sup] = State.SUPERSEDED;
      }
    } else {
      const conv = reId === undefined ? undefined : this.convs.get(reId);
      if (!conv || reId === undefined) return refused(Refusal.UNKNOWN_CONVERSATION);
      const ok = c.kinds[conv.kind];
      if (!c.acts[act].on.includes(ok.act)) return refused(Refusal.WRONG_TARGET);
      if (act === Act.ACCEPT && !ok.accept) return refused(Refusal.WRONG_TARGET);
      if (act === Act.DIRECT && !(k.direct_on ?? []).includes(conv.kind)) return refused(Refusal.WRONG_TARGET);
      const opener = conv.message;
      const op: Rec = opener.payload ?? {};
      if (act === Act.RESOLVE) {
        if (!ok.resolved_with.includes(kind) || !ok.outcomes.includes(p.outcome)) return refused(Refusal.WRONG_TARGET);
        if ("pick" in p && "options" in op && !(op.options as Rec[]).map((o) => o.id).includes(p.pick)) {
          return refused(Refusal.WRONG_TARGET);
        }
        // a question with no choices takes words, never an invented pick (protocol.py's take)
        if ((conv.kind === Kind.QUESTION || conv.kind === Kind.HAND_UP) && !fits(op, p)) return refused(Refusal.WRONG_TARGET);
        if (!answersItsParts(op.parts, p)) return refused(Refusal.WRONG_TARGET);
      }
      if (!moves.from.includes(conv.state)) return refused(Refusal.CLOSED);
      const moved: string = moves.to;
      // another project's Assistant directs none of this one's tasks (protocol.py's take)
      if (act === Act.DIRECT && sender.position === Position.ASSISTANT && !opener.to.some((a: string) => this.sameTask(sender, this.party(a)))) {
        return refused(Refusal.NOT_ALLOWED);
      }
      if (act === Act.ACCEPT) {
        if (!opener.to.includes(m.from)) return refused(Refusal.NOT_ALLOWED);
        changes[reId] = moved;
      } else if (act === Act.WITHDRAW) {
        if (!(ok.withdraw_by as string[]).some((x) => this.is(x, m.from, opener))) return refused(Refusal.NOT_ALLOWED);
        changes[reId] = moved;
      } else if (act === Act.RESOLVE) {
        if (!(ok.resolve_by as string[]).some((x) => this.is(x, m.from, opener))) return refused(Refusal.NOT_ALLOWED);
        if (ok.settle_rule && !this.maySettle(reId, m.from)) return refused(Refusal.NOT_ALLOWED);
        if (kind === Kind.ANSWER && "head" in op && "base" in op && (p.head !== op.head || p.base !== op.base)) {
          return refused(Refusal.STALE);
        }
        if (ENDS.includes(p.outcome as string) && (this.under(reId).some((u) => {
          const uc = this.convs.get(u)!;
          return c.live.includes(uc.state);
        }) || this.launchLive(reId))) return refused(Refusal.OPEN_UNDER);
        changes[reId] = moved;
        for (const cid of (op.covers ?? []) as string[]) {
          const q = this.convs.get(cid)!;
          if (moves.from.includes(q.state)) {
            changes[cid] = moved;
            const w = c.kinds[q.kind].wakes;
            const woken = w.party === WakeParty.SENDER && w.on.includes(p.outcome);
            extra[q.message.from] = woken ? Reach.WAKE : Reach.NEXT_TURN;
          }
        }
      } else if (kind === Kind.HOLD) {
        effects.push(() => conv.holds.push({ id: mid, from: m.from }));
      } else if (kind === Kind.RESUME) {
        const hold = conv.holds.find((h) => h.id === p.hold); // by its id, never the latest
        if (!hold) return refused(Refusal.CLOSED);
        if (!(m.from === hold.from || sender.position === Position.DEVELOPER || sender.position === Position.SHEPHERDR)) {
          return refused(Refusal.NOT_ALLOWED);
        }
        effects.push(() => conv.holds.splice(conv.holds.indexOf(hold), 1));
      } else if (kind === Kind.AMEND) {
        if (p.revision !== conv.revision + 1) return refused(Refusal.STALE);
        effects.push(() => (conv.revision = p.revision));
      }
    }
    const reaches = this.reaches(m, k, extra);
    // every check passed: record it
    for (const f of effects) f();
    if (c.acts[act].opens) {
      this.convs.set(mid, { kind, message: m, state: State.OPEN, holds: [], revision: 1 });
      if (kind === Kind.TASK) for (const to of m.to) this.projectOf.set(this.party(to).home, sender.home);
    }
    for (const [cid, st] of Object.entries(changes)) {
      this.states.set(cid, st);
      const conv = this.convs.get(cid);
      if (conv) conv.state = st;
    }
    const answer = new Answer(Expect.ACCEPTED, changes, reaches);
    this.messages.set(mid, { print: printed, message: m, answer });
    return answer;
  }

  /** How the message reaches each recipient (kinds.json's delivery and wakes, the token rules). */
  private reaches(m: Rec, k: Rec, extra: Record<string, string>): Record<string, string> {
    const c = this.c;
    const out: Record<string, string> = {};
    const held = this.heldHomes();
    const staffNamed = (m.to as string[]).some((a) => this.party(a).position === Position.STAFF);
    let woken: string | null = null;
    if (m.act === Act.RESOLVE) {
      const conv = this.convs.get(m.re)!;
      const w = c.kinds[conv.kind].wakes;
      if (w.on.includes(m.payload.outcome)) {
        if (w.party === WakeParty.SENDER) woken = conv.message.from;
        else {
          const parent = conv.message.re == null ? undefined : this.convs.get(conv.message.re);
          woken = parent ? parent.message.from : null;
        }
      }
    }
    const all = [...(m.to as string[]), ...Object.keys(extra).filter((a) => !m.to.includes(a))];
    for (const to of all) {
      const r = this.party(to);
      let how: string;
      if (r.position === Position.DEVELOPER || k.delivery === Delivery.SCREEN) how = Reach.SCREEN;
      else if (m.act === Act.RESOLVE) how = to === woken || extra[to] === Reach.WAKE ? Reach.WAKE : Reach.NEXT_TURN;
      else if (k.delivery === Delivery.NEXT_TURN) how = Reach.NEXT_TURN;
      else if (m.kind === Kind.CHAT && r.position === Position.ASSISTANT && staffNamed) how = Reach.NEXT_TURN;
      else how = Reach.WAKE;
      if (how === Reach.WAKE && held.has(r.home) && m.kind !== Kind.HOLD && m.kind !== Kind.RESUME) how = Reach.HELD;
      out[to] = how;
    }
    return out;
  }
}
