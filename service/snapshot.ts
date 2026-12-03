// The snapshot builder (layer 3b, docs/specs/layers/3b-split-and-ports.md, 4): the model's snapshot, then one stage per
// module in the order main.ts lists them (STAGES), each given the snapshot so far and the build it is made from.
import type { Snapshot } from "../web/shared/types.ts";
export type Stage<B> = (snap: Snapshot, b: B) => Snapshot;
export const buildSnapshot = <B>(base: Snapshot, stages: readonly Stage<B>[], b: B): Snapshot => stages.reduce((snap, stage) => stage(snap, b), base);

// dmalis/shepherdr#756: the Assistants' own open questions, each a Needs you card, joined before the alerts are counted
export const withAsks = (snap: Snapshot, b: { personAsks?: Snapshot["personAsks"] }): Snapshot => (b.personAsks?.length ? { ...snap, personAsks: b.personAsks } : snap);
/** The stages in the order that keeps the rules: Triage's cards and the open questions reach Needs you before the alerts
 *  are counted; the stall view goes on after them so it never counts or pushes; Feedback last. main.ts hands in its own. */
type Parts<B> = { next: Stage<B>; conversations?: Stage<B>; triage: Stage<B>; alerts: Stage<B>; stalls: { apply: (snap: Snapshot, rows: any[]) => Snapshot }; feedback: Stage<B> };
/** layer 12b: the conversations (service/conversations.ts) right after withNext; they count nowhere */
export const stagesOf = <B extends { rows: any[]; personAsks?: Snapshot["personAsks"] }>(p: Parts<B>): Stage<B>[] =>
  [p.next, ...(p.conversations ? [p.conversations] : []), p.triage, withAsks, p.alerts, (snap, b) => p.stalls.apply(snap, b.rows), p.feedback];
