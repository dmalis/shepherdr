// Layer 7's reader (docs/specs/layers/7-alerts-then-the-outbox.md, part 1): each machine's alerts as durable Needs rows
// (shepherdr_task/need_rows.py, the machine's .need-rows.json, read with its task lists: core/tasklists.js readTaskLists),
// shown beside today's shepherdr.alert labels. Always on: the reader ships before the writer, so rows written while the
// alert-rows switch was on still show, and clear, after it is turned off.
//
// Each open row becomes a stand-in terminal carrying it as its own shepherdr.alert label: the real terminal that raised
// it (its role, task and state; an ended one shows as ended, a display rule only), or, for a row with no terminal (a
// timer, the scheduler's guards), the machine itself. So push.ts agentAlerts reads a row exactly as it reads a label,
// and the bell, push, the toasts, the glance and a task's row show it unchanged. A row's id names its machine
// ("<machine>/<id>") when it is another's. The service never writes a row: only that machine's shepherdr-task does.

import { Need } from "../web/shared/protocol-gen.ts";
import { HELD_COMMAND_MAX } from "../web/shared/held-command.ts";

/** a row as need_rows.py keeps it */
export type NeedRow = {
  id: string; source: string; why: string; body?: string; since?: number; at?: number; count?: number;
  task?: string; tasks?: string[]; terminal?: string; role?: string; about?: boolean; waits?: string[]; restart?: string[];
  ops?: boolean; memory?: boolean; outcome?: { how: string; at: number; note?: string };
  /** layer 11b: a source prompt row's command, held by the guard for the developer; 11c: the session and folder it
   *  was run in, and whether its row kept it cut */
  command?: string; session?: string; folder?: string; cut?: boolean;
  space?: string;
};
export type Overflow = { count: number; since?: number; why?: string };
export type MachineRows = { machine: string | null; needs: NeedRow[]; overflow?: Overflow | null };

let source: () => MachineRows[] = () => [];
/** where the rows come from: the model's last read of each machine (main.ts) */
export function readRowsFrom(fn: () => MachineRows[]) { source = fn; }
export const machineRows = () => source();

const SCHEDULER = "shepherdr-automations";   // shepherdr_task/scheduler.py SCHEDULER
const LABELS_KEPT = ["shepherdr.role", "shepherdr.task", "shepherdr.coordinator.space"];

/** the label alert a row shows as (push.ts labelledAlerts reads it) */
export function rowAlert(machine: string | null, r: NeedRow) {
  const ops = r.ops === true;
  return {
    id: machine ? `${machine}/${r.id}` : r.id, at: Number(r.at) || 0, title: String(r.why ?? ""), body: String(r.body ?? ""),
    ...(r.task ? { task: r.task } : {}), ...(r.about ? { about: true } : {}), ...(Array.isArray(r.tasks) && r.tasks.length ? { tasks: r.tasks } : {}),
    ...(Array.isArray(r.waits) && r.waits.length ? { waits: r.waits } : {}), ...(Array.isArray(r.restart) && r.restart.length ? { restart: r.restart } : {}),
    // every row stands until its source clears it (as shepherdr.machine-alerts' do; layer 7 part 2: an agent's too, so
    // the bell never drops one still open by its 7 days): the bell says Resolved then
    ...(ops ? { ops: true } : {}), stands: true,
    // layer 11b: a command the guard held for the developer (source prompt): row 1, theirs alone, with its command
    // 11c: whole (its row's bound), with where it runs, so Copy command never pastes a part or into another session
    ...(r.source === Need.PROMPT ? { prompt: true, ...heldOf(r) } : {}),
    // its Assistant's space, kept on the row (review round 1), so its card stays after a restart
    ...(r.source === Need.PROMPT && r.space ? { place: machine && !String(r.space).includes("/") ? `${machine}/${r.space}` : String(r.space) } : {}),
  };
}

/** layer 11c: a held command as its card needs it: whole up to its row's bound, else marked cut (never a part
 *  offered as whole), with the session and folder it was run in (web/shared/held-command.ts heldCopy) */
function heldOf(r: NeedRow) {
  const command = r.command ? String(r.command) : "";
  const cut = r.cut === true || command.length > HELD_COMMAND_MAX;
  return { ...(command ? { command: command.slice(0, HELD_COMMAND_MAX) } : {}), ...(cut ? { cut: true } : {}),
    ...(typeof r.session === "string" && r.session ? { session: r.session } : {}),
    ...(typeof r.folder === "string" && r.folder ? { folder: r.folder } : {}) };
}

/** the stand-in terminals the open rows show as, beside the hub's own (terminals: address -> terminal) */
export function rowTerminals(terminals: Map<string, any>, rows: MachineRows[] = machineRows()): any[] {
  const out: any[] = [];
  for (const m of rows) {
    const at = m.machine ? `${m.machine}/` : "";
    for (const r of m.needs ?? []) {
      if (!r || typeof r.id !== "string" || r.outcome || !r.why) continue;
      // a row with no terminal (a timer, the scheduler's guards) is the machine's own: shown from its scheduler's
      // terminal, as its label was
      const address = at + (r.terminal || SCHEDULER);
      const k = terminals.get(address);
      const labels: Record<string, string> = {};
      for (const key of LABELS_KEPT) if (k?.labels?.[key]) labels[key] = k.labels[key];
      if (!labels["shepherdr.role"] && r.role) labels["shepherdr.role"] = r.role;
      labels["shepherdr.alert"] = JSON.stringify(rowAlert(m.machine, r));
      // its terminal ended (or is gone): shown as ended, still listed (no row leaves but by its clear)
      out.push({ ...(k ?? {}), address, labels, state: r.terminal ? k?.state ?? "gone" : undefined });
    }
    const o = m.overflow;
    if (o && Number(o.count) > 0) {
      const n = Number(o.count);
      out.push({ address: at + SCHEDULER, state: undefined, labels: { "shepherdr.alert": JSON.stringify({
        id: `${at}needs-overflow`, at: Number(o.since) || 0, title: `${n} older alert${n === 1 ? "" : "s"} set aside`,
        body: String(o.why ?? "Too many alerts were open here: the oldest were set aside."), about: true, ops: true }) } });
    }
  }
  return out;
}
