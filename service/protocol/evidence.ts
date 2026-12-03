// Delivery's evidence rule: when one recipient's mark may turn taken, and when a message with no evidence may be
// typed again on its own (docs/specs/communication.md, "The marks" and G3; layer 9, #833, #598, #657).
// mods/tasks/bin/shepherdr_task/evidence.py is the same rule in Python; both play protocol/cases/evidence.json alike.
//
// Interface: judge(mark, now) -> { taken, by, retype, why }, the fields as evidence.py's docstring says. Pure: the
// send gate (part 9c) reads the log and herdr-core's answer, asks this, and moves the mark through the outbox.
import { Evidence, Unconfirmed } from "../../web/shared/protocol-gen.ts";

export type TryLog = { session: string; file: string; size: number };
export type MarkTries = { bare: boolean; tries: { log: TryLog | null; started: boolean }[] };
export type Now = {
  log: (TryLog & { from: number; whole: boolean; holds: boolean }) | null;
  rested: boolean;
  cited: boolean;
};
export type Verdict = { taken: boolean; by: Evidence | null; retype: boolean; why: Unconfirmed | null };

const verdict = (v: Partial<Verdict>): Verdict => ({ taken: false, by: null, retype: false, why: null, ...v });

export function judge(mark: MarkTries, now: Now): Verdict {
  const { tries } = mark;
  const log = now.log;
  if (tries.some((t) => t.started)) return verdict({ taken: true, by: Evidence.TURN_STARTED });
  if (log && log.holds) return verdict({ taken: true, by: Evidence.IN_LOG });
  if (now.cited) return verdict({ taken: true, by: Evidence.CITED });
  if (!tries.length) return verdict({ retype: true }); // nothing was typed yet
  if (mark.bare) return verdict({ why: Unconfirmed.BARE_TEXT }); // no id in its text: its absence proves nothing
  if (!log || tries.some((t) => !t.log)) return verdict({ why: Unconfirmed.NO_LOG });
  const logs = tries.map((t) => t.log!);
  if (logs.some((l) => l.session !== log.session || l.file !== log.file)) return verdict({ why: Unconfirmed.LOG_REPLACED });
  if (logs.some((l) => log.size < l.size)) return verdict({ why: Unconfirmed.LOG_SHRUNK });
  // every try keeps its place: the read must begin at or before the earliest
  if (!log.whole || log.from > Math.min(...logs.map((l) => l.size))) return verdict({ why: Unconfirmed.PART_READ });
  if (!now.rested) return verdict({ why: Unconfirmed.NOT_RESTED });
  return verdict({ retype: true });
}
