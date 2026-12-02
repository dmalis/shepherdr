// The snapshot builder (layer 3b, docs/specs/layers/3b-split-and-ports.md, 4): the model's snapshot, then one stage per
// module in the order main.ts lists them (STAGES), each given the snapshot so far and the build it is made from.
import type { Snapshot } from "../web/shared/types.ts";
export type Stage<B> = (snap: Snapshot, b: B) => Snapshot;
export const buildSnapshot = <B>(base: Snapshot, stages: readonly Stage<B>[], b: B): Snapshot => stages.reduce((snap, stage) => stage(snap, b), base);
