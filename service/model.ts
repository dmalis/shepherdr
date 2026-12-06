// What the web app shows, built with the shared core: the spaces (the service's own list, the shared document's
// "spaces"), their Assistants and unread marks, and every task list (shepherdr-task's files, through READ_CHANGES) with each
// task's status from its live agents. Kept fresh from herdr-core's events, the local task folder's changes, and a slow
// poll for other machines.
import { watch, existsSync } from "node:fs";
import { join } from "node:path";
import { CoreClient } from "./hc/client.ts";
import { type Hub, newsOf } from "./hub.ts";
import { readDue, type Live } from "./live.ts";
import { where } from "./paths.ts";
import { listCut, readTaskLists } from "../core/tasklists.js";
import type { MachineRows } from "./alert-rows.ts";
import { carryOver, IMPORTED } from "./carry-over.ts";
import { CHANNEL, HOME, WORK_HOME } from "./paths.ts";
import { legacySession } from "./channel.ts";
import * as T from "../core/tasks.js";
import { checksWait } from "../core/checks-wait.js";
import { isUrgent } from "../web/shared/urgent.ts";
import { cardOf } from "../web/shared/landing.ts";  // dmalis/shepherdr#882
import { taskFacts } from "./applies.ts";
import { reviewerHeld } from "./reviewer-held.ts";
import { readAsks } from "./person-asks.ts"; // dmalis/shepherdr#756
import type { PersonAsk } from "../web/shared/types.ts";
// dmalis/shepherdr#42: checks' words without the time left (" · about 8 min", " · almost done")
const sansLeft = (w: unknown) => (typeof w === "string" ? w.replace(/ · (about \d+ min|almost done)$/, "") : w);
import { FIND } from "../core/chat-log.js";
import { isHelper, subagentsOf } from "../core/chat-view.js";
// The core is plain JavaScript; its defaults read as narrow types to TypeScript.
const { place, refOf, taskKey, autoPrefix, reportOf, ownReport, secondLine, leftOf, queueReason, queueHeld, landsAfterAnother, machineOf, inSpace, starting, STARTING_MS } = T as any;
import * as S from "../core/spaces.js";
const { sidebarOf, lastAssistantOf, isUnread, inOrder, byMachineOrder, machineOrderOf } = S as any;

import { SHELL, runsCommand, inFront } from "../core/send.js";
const ADDERS = ["person", "assistant", "agent", "schedule", "triage"];
export { runsCommand };

/** dmalis/shepherdr#560: a helper is its task's when a child of one of its agents (SHEP-54), or when it is the agent
 * its recorded startup wait names (trust_ask): a reviewer held before it starts stays on the card after its worker
 * was replaced. `mine`: its agents' terminal ids. */
export function helperOfTask(k: { address: string; parent?: unknown }, mine: Set<string | undefined>, waitsOn?: string | null) {
  return mine.has(String(k.parent).split("/").pop()) || (!!waitsOn && k.address === waitsOn);
}

/** A shell in front of a task's terminal: its agent is gone, whatever status hc kept (#1022: one that died mid-turn
 * keeps "working" for good); a shell that runs a command (fish -ic "claude ...", #780) still holds its agent once it
 * reports a status. dmalis/shepherdr#560: and before, when it is the one its task's startup wait names (`waitsOn`,
 * trust_ask as this hub names it): its launch shell holds it on a prompt from the person's rc files, so place() shows
 * that wait as shepherdr-task list does, not "Agent stopped". Back at a plain shell (`zsh -i`), it is gone. */
export function agentGone(k: { address: string; foreground?: any }, status: string | null, waitsOn?: string | null) {
  const fg = k.foreground;
  if (!SHELL.test(String(fg?.name ?? "").split("/").pop() ?? "") || (status && runsCommand(fg?.argv))) return false;
  return !(!!waitsOn && k.address === waitsOn && runsCommand(fg?.argv));
}

/** dmalis/shepherdr#560: an address a task list's scheduler saved (trust_ask: "t5", its own machine's) as this hub
 * sees it ("dev/t5" for a linked machine's list), so it matches that machine's terminals here. */
export function onMachine(address: unknown, machine?: string | null) {
  if (typeof address !== "string" || !address) return null;
  return machine && !address.includes("/") ? `${machine}/${address}` : address;
}

/** Runs a command on a machine through herdr-core (null: here). Output comes back base64; truncated: herdr-core cut
 *  the output at its cap (8 MiB). */
export async function exec(hub: Hub, argv: string[], on: string | null = null, timeout = 60, input?: string) {
  const r = await hub.call<{ code: number; stdout: string; stderr: string; truncated?: boolean }>("machine.exec",
    { argv, ...(on ? { on } : {}), timeout, ...(input !== undefined ? { input: Buffer.from(input, "utf8").toString("base64") } : {}) }, (timeout + 5) * 1000);
  const text = (b: string) => Buffer.from(b ?? "", "base64").toString("utf8");
  return { code: r.code, stdout: text(r.stdout), stderr: text(r.stderr), ...(r.truncated ? { truncated: true } : {}) };
}

export const sh = (hub: Hub, script: string, args: string[], on: string | null, input?: string) => exec(hub, ["sh", "-c", script, ...args], on, 60, input);

type List = any;
/** a warnings-line entry (Snapshot["warnings"]) */
export type ListWarning = { id: string; kind: "machine"; text: string; list: true };
const missingDoc = (e: unknown) => ["not_found", "document_not_found", "doc_not_found"].includes(String((e as any)?.kind ?? ""));
/** set once the main machine's own ~ space was made (3.2.8): a removed one stays removed */
const TILDE_MADE = "spaces.tilde.made";

export class Model {
  private lists = new Map<string | null, List[]>();   // machine (null: here) -> its task lists
  private machines: string[] = [];                    // connected other machines
  /** fork Needs you 5/6: each other machine's tasks as last read, kept while it can't be read: its rows stay, saying
   *  "Can't check <machine> right now" (web/shared/attention.ts; service/attention.ts keeps their actions) */
  private lastRows = new Map<string, any[]>();
  /** fork "Needs you 6a": connected machines whose task list hasn't been read since they connected (or whose last read
   *  failed): they read as still connecting, so their last rows stay "Can't check" and send nothing until a read lands */
  private unread = new Set<string>();
  private known: { name: string; state: string; why?: string }[] = []; // every other machine, with its state (the sidebar's headers) and herdr-core's why when down
  private timer: ReturnType<typeof setTimeout> | null = null;
  private settleTimer: ReturnType<typeof setTimeout> | null = null;

  /** Told each build: what the screen's snapshot is made from (compat.ts). */
  onBuild: ((b: { spaces: any[]; sections: any[]; rows: any[]; machines: string[]; known: { name: string; state: string; why?: string }[]; automations: any[]; personAsks?: PersonAsk[]; listWarnings?: ListWarning[] }) => void) | null = null;

  /** The service's shared document (the spaces, the person's pins and the sidebar's groups and order). */
  doc: () => Record<string, any> = () => ({});
  /** The shared document to write the carry-over into (service/carry-over.ts), set by main: ready() once it is read
   *  and this machine is the one that keeps it. */
  own: { ready(): boolean; update(change: (value: Record<string, any>) => Record<string, any>): Promise<unknown> } | null = null;

  constructor(private hub: Hub, private live: Live) {}

  /** A shared value: the document's. */
  value(key: string) { return this.doc()[key]; }

  start() {
    this.hub.on((e) => {
      if (e.type === "reset") void this.refresh();
      else if (newsOf(e)) this.soon();
    });
    const tasks = where().tasks;
    if (existsSync(tasks)) watch(tasks, () => this.soon(() => this.readLists(null)));
    // every 10 s while a page is open, else every 2 minutes (alerts); a page opening reads at once (#1325)
    setInterval(() => { if (readDue(this.live.anyone(), this.readAt)) void this.refresh(); }, 10_000);
    this.live.onFirstPage(() => void this.refresh());
    void this.refresh();
  }

  /** Builds again shortly (many events come at once); `first` reads something before. */
  private soon(first?: () => Promise<void> | void) {
    if (first) void Promise.resolve(first()).then(() => this.soon());
    this.timer ??= setTimeout(() => { this.timer = null; this.build(); }, 150);
  }

  spaces: any[] = [];
  /** every task as last built (its folder, worktree and machine among them) */
  rows: any[] = [];
  /** each task's whole prompt, by its key (rows keep only its start): its page's first message (SHEP-330) */
  prompts = new Map<string, string>();
  /** Each space folder's git: { name (the repo), linked (a worktree), repo }, null:
   *  not a repo. Read once, then again each minute. */
  private git = new Map<string, { info: { name: string; linked: boolean; repo: string; branch?: string | null } | null; at: number }>();
  private async readGit(spaces: any[]) {
    const due = spaces.filter((s) => s.folder && Date.now() - (this.git.get(`${s.machine ?? ""}|${s.folder}`)?.at ?? 0) > 60_000);
    await Promise.all(due.slice(0, 12).map(async (s) => {
      const key = `${s.machine ?? ""}|${s.folder}`;
      this.git.set(key, { info: this.git.get(key)?.info ?? null, at: Date.now() });
      // its repo and its branch (reads only: nothing under .git is written)
      const r = await exec(this.hub, ["sh", "-c", 'cd "$1" 2>/dev/null && git rev-parse --show-toplevel --path-format=absolute --git-common-dir 2>/dev/null && { git symbolic-ref --short -q HEAD 2>/dev/null || echo; }', "git", s.folder], s.machine ?? null, 20).catch(() => null);
      const [top, repo, head] = (r?.stdout ?? "").split("\n").map((l) => l.trim());
      const name = repo ? (repo.endsWith("/.git") ? repo.slice(0, -5) : repo.replace(/\.git$/, "")).split("/").pop()! : "";
      this.git.set(key, { info: top && repo ? { name, linked: repo !== `${top}/.git`, repo, branch: head || null } : null, at: Date.now() });
    }));
    if (due.length) this.soon();
  }
  gitOf(s: any) { return this.git.get(`${s.machine ?? ""}|${s.folder}`)?.info ?? null; }
  /** A space as last built (its id, name, machine, folder), or undefined. */
  spaceById(id: string) { return this.spaces.find((s) => s.id === id); }

  /** Whether the person has other machines (connected or not): the main machine then has its own ~ space too. */
  hasOthers() { return this.known.length > 0; }

  /** The connected other machines. */
  machineNames() { return this.machines; }

  /** Builds again soon (something the snapshot shows changed outside: an ask). */
  rebuild() { this.soon(); }

  /** A space just made (New space): the snapshot built with it now, not at the next event. Whether it showed. */
  async waitSpace(id: string) {
    this.build();
    return this.spaces.some((s) => s.id === id);
  }

  /** A task's list read again now, after the person acted on it (SHEP-450): another machine's lists are otherwise read
   *  only every 10 s, so its card kept its buttons for up to that long after the server said yes. This machine's are
   *  watched (fs.watch) and need no help. */
  async reread(machine: string | null) {
    if (!machine) return;
    await this.readLists(machine);
    this.build();
  }

  private readAt = 0;
  async refresh() {
    this.readAt = Date.now();
    try {
      const r = await this.hub.call<{ machines: any[] }>("machine.list", {});
      const was = new Set(this.machines);
      this.machines = r.machines.filter((m) => m.state === "connected").map((m) => m.name);
      for (const m of this.machines) if (!was.has(m)) this.unread.add(m);
      for (const m of [...this.unread]) if (!this.machines.includes(m)) this.unread.delete(m);
      // every machine the window's sidebar lists, connected or not (a temporary one aside): an offline one reads "Offline"
      this.known = r.machines.filter((m) => !m.temporary).map((m) => ({ name: m.name, state: String(m.state ?? ""), ...(typeof m.why === "string" && m.why ? { why: m.why } : {}) }));
    } catch {}
    await Promise.all([this.carry(), this.readLists(null), ...this.machines.map((m) => this.readLists(m))]);
    this.build();
  }

  // Read the old session directly if its copy has not arrived. A failed read must remain retryable.
  legacySpaces: ((machine: string | null) => Promise<any>) | null = null;
  private async oldSpaces(machine: string | null): Promise<any> {
    if (this.legacySpaces) return this.legacySpaces(machine);
    const session = legacySession(CHANNEL.root, process.env);
    if (!session) return null;
    const state = process.env.XDG_STATE_HOME || join(HOME, ".local", "state");
    if (!existsSync(join(state, "herdr-core", session, "core.json"))) return null;
    const client = await CoreClient.endpoint({ binary: process.env.SHEPHERDR_HC || "hc", ...(session !== "default" ? { session } : {}) });
    try {
      try { return (await client.call<{ value: any }>("doc.get", { name: "herdr-app", ...(machine ? { on: machine } : {}) }, 8000)).value ?? null; }
      catch (e) { if (missingDoc(e)) return null; throw e; }
    } finally { client.close(); }
  }

  legacyHistory: ((machine: string | null) => Promise<Record<string, { path: string; kind: string }>>) | null = null;
  private async oldHistory(machine: string | null) {
    if (this.legacyHistory) return this.legacyHistory(machine);
    const session = legacySession(CHANNEL.root, process.env);
    if (!session) return {};
    const state = process.env.XDG_STATE_HOME || join(HOME, ".local", "state");
    if (!existsSync(join(state, "herdr-core", session, "core.json"))) return {};
    const client = await CoreClient.endpoint({ binary: process.env.SHEPHERDR_HC || "hc", ...(session !== "default" ? { session } : {}) });
    try {
      if (machine) {
        const { machines } = await client.call<{ machines: any[] }>("machine.list", {}, 8000);
        const prior = machines.find((m) => m.name === machine);
        if (prior && prior.state !== "connected") throw new Error("The old session's machine is offline");
      }
      const { terminals } = await client.call<{ terminals: any[] }>("terminal.list", {}, 8000);
      const found: Record<string, { path: string; kind: string }> = {};
      for (const t of terminals) {
        const labels = t.labels ?? {}, address = String(t.address ?? "");
        const on = address.includes("/") ? address.split("/")[0] : null;
        if (on !== machine || labels["shepherdr.role"] !== "coordinator" || !labels["shepherdr.coordinator.space"]) continue;
        let resume: any = {};
        try { resume = JSON.parse(labels["shepherdr.resume"] || "{}"); } catch {}
        let path = resume.log, kind = resume.kind;
        if (!path && t.state === "live") {
          const detail: any = await client.call("terminal.get", { terminal: address }, 8000);
          const fg = detail.foreground ?? detail.terminal?.foreground;
          const name = String(fg?.name ?? "").replace("-code", "");
          if ((name === "claude" || name === "codex") && fg?.pid) {
            kind = name;
            path = (await sh(this.hub, FIND, ["chat", kind, String(fg.pid)], machine)).stdout.trim().split("\n").pop();
          }
        }
        if (typeof path === "string" && path.startsWith("/") && (kind === "claude" || kind === "codex")) {
          const space = String(labels["shepherdr.coordinator.space"]);
          found[machine ? `${machine}/${space}` : space] = { path, kind };
        }
      }
      return found;
    } finally { client.close(); }
  }

  private carrying = false;
  /** The Herdr window's spaces, carried over once per machine (service/carry-over.ts): each machine not in the marker
   *  yet has its "herdr-app" document read (this computer's, and every connected machine's: one that is offline now is
   *  done when it first connects), its spaces go into the own list, and it is never read again. */
  private async carry() {
    if (this.carrying || !this.own?.ready()) return;
    const done: unknown = this.doc()[IMPORTED];
    const machines = [null, ...this.machines];
    const todo = machines.filter((m) => !(Array.isArray(done) && done.includes(m ?? "")));
    const historyDone = this.doc()["chat.history.imported"];
    const historyTodo = machines.filter((m) => !(Array.isArray(historyDone) && historyDone.includes(m ?? "")));
    // Everything: the root space, one agent in the home folder on the serving machine. Once this computer's spaces
    // are carried over and none of them is the home folder, it is made (its agent starts with its first message).
    const own: any[] = Array.isArray(this.doc().spaces) ? this.doc().spaces : [];
    if (Array.isArray(done) && done.includes("") && !S.everythingOf(own, WORK_HOME)) {
      this.carrying = true;
      try {
        await this.own.update((v) => {
          const list: any[] = Array.isArray(v.spaces) ? (v.spaces as any[]) : [];
          return S.everythingOf(list, WORK_HOME) ? v : { ...v, spaces: [{ id: "home", name: "Home", folder: WORK_HOME, machine: null, at: Date.now() }, ...list] };
        });
      } catch {} finally { this.carrying = false; }
    }
    // The main machine's own home space (~, 3.2.8): beside Everything in its folder, made once there are other machines
    // (one machine keeps Everything alone), with no agent until its first message. Made once: Remove keeps it gone.
    if (S.everythingOf(own, WORK_HOME) && this.known.length && !this.doc()[TILDE_MADE]) {
      this.carrying = true;
      try {
        await this.own.update((v) => {
          const list: any[] = Array.isArray(v.spaces) ? (v.spaces as any[]) : [];
          if (v[TILDE_MADE] || !S.everythingOf(list, WORK_HOME)) return v;
          // right after Everything: the first row under this computer
          const at = list.indexOf(S.everythingOf(list, WORK_HOME)) + 1;
          const spaces = S.tildeOf(list, WORK_HOME) ? list : [...list.slice(0, at), { id: S.TILDE, name: "", folder: WORK_HOME, machine: null, at: Date.now() }, ...list.slice(at)];
          return { ...v, spaces, [TILDE_MADE]: true };
        });
      } catch {} finally { this.carrying = false; }
    }
    if (!todo.length && !historyTodo.length) return;
    this.carrying = true;
    try {
      const docs = new Map<string | null, any>();
      const histories = new Map<string | null, Record<string, { path: string; kind: string }>>();
      await Promise.all([
        ...todo.map(async (m) => {
          try {
            let current: any = null;
            try { current = (await this.hub.call<{ value: any }>("doc.get", { name: "herdr-app", ...(m ? { on: m } : {}) }, 8000)).value ?? null; }
            catch (e) { if (!missingDoc(e)) throw e; }
            let old = current;
            if (current == null || Object.keys(current).length === 0) {
              try { old = await this.oldSpaces(m); }
              catch (e) { if ((e as any)?.kind === "machine_unknown") old = null; else throw e; }
            }
            docs.set(m, old ?? {});
          } catch { /* unavailable or uncertain: retry without marking spaces imported */ }
        }),
        ...historyTodo.map(async (m) => {
          try { histories.set(m, await this.oldHistory(m)); }
          catch { /* a missing history never holds back the spaces; retry it separately */ }
        }),
      ]);
      if (docs.size || histories.size) await this.own.update((v) => {
        const r = carryOver(v.spaces, v[IMPORTED], docs);
        const history = { ...(v["chat.history"] ?? {}) };
        const marked = new Set<string>(Array.isArray(v["chat.history.imported"]) ? v["chat.history.imported"] : []);
        for (const [m, old] of histories) {
          if (marked.has(m ?? "")) continue;
          for (const [key, value] of Object.entries(old)) if (!history[key]) history[key] = value;
          marked.add(m ?? "");
        }
        return { ...v, ...(r ? { spaces: r.spaces, [IMPORTED]: r.imported } : {}), "chat.history": history, "chat.history.imported": [...marked] };
      });
    } catch {} finally { this.carrying = false; }
  }

  /** each machine's list files as last read (core/tasklists.js readTaskLists): the next read sends only what changed */
  private files = new Map<string | null, Map<string, any>>();
  /** dmalis/shepherdr#820: each machine's lists its last read couldn't read whole (readTaskLists' cut): the warnings line */
  private cut = new Map<string | null, { name: string | null; folder: string | null; why: string }[]>();
  /** layer 7: each machine's alert rows as its last read found them (a machine away keeps its last ones) */
  private alertRows = new Map<string | null, MachineRows>();
  /** every machine's alert rows (service/alert-rows.ts) */
  needRows(): MachineRows[] { return [...this.alertRows.values()]; }
  /** each machine's read now running, and whether another was asked for meanwhile: reads never overlap (#1468: on a
   *  slow link they piled up, each sending every list whole) */
  private reading = new Map<string | null, { done: Promise<void>; again: boolean }>();
  private readLists(m: string | null): Promise<void> {
    const now = this.reading.get(m);
    // one is running: one more after it (what changed meanwhile), however many ask
    if (now) { now.again = true; return now.done; }
    const run = { done: Promise.resolve(), again: false };
    run.done = (async () => {
      try {
        do { run.again = false; await this.readOnce(m); } while (run.again);
      } finally { this.reading.delete(m); }
    })();
    this.reading.set(m, run);
    return run.done;
  }
  private async readOnce(m: string | null): Promise<void> {
    try {
      const got = await readTaskLists((script: string, args: string[], input: string) => sh(this.hub, script, args, m, input), this.files.get(m));
      if (!got) { if (m) this.unread.add(m); return; }
      this.files.set(m, got.files);
      this.cut.set(m, got.cut);
      this.alertRows.set(m, { machine: m, needs: got.needs ?? [], overflow: got.overflow ?? null });
      this.lists.set(m, got.lists.map((d: any) => ({ ...d, machine: m, prefix: d.prefix || autoPrefix(d.folder), tasks: Array.isArray(d.tasks) ? d.tasks : [] })));
      if (m) this.unread.delete(m);
    } catch { if (m) this.unread.add(m); }
  }

  /** A task's agents now: live terminals labelled with its key, on the folder's machine, not shells. */
  private agentsOf(list: List, task: any) {
    const key = `${list.slug}#${task.id}`;
    const out: { address: string; status: string | null; role: string; turn: number; since: number; held?: boolean }[] = [];
    for (const k of this.hub.terminals.values()) {
      if (k.state !== "live" || k.labels?.["shepherdr.task"] !== key || machineOf(k.address) !== (list.machine ?? null)) continue;
      const st = typeof k.status === "object" ? k.status?.state ?? null : null;
      const gone = agentGone(k as any, st, null);
      if (gone && agentGone(k as any, st, task.trust_ask)) continue;
      // its worker's own helper (SHEP-54: its reviewer, an hc child): never one of its agents (helpersOf)
      if (isHelper(k)) continue;
      // turn: its finished turns, for a Ready task back at work (core busyAgain()); since: when its status last
      // changed (hc's status_ms), for the grace before a quiet agent needs the person (core GRACE_MS, SHEP-133)
      out.push({ address: k.address, status: st, role: k.labels?.["shepherdr.role"] ?? "worker", turn: Number((k as any).turn) || 0, since: Number((k as any).status_ms) || 0,
        // #560: kept only for its startup wait (agentGone): its shell holds it on a prompt, never a chat target
        ...(gone ? { held: true } : {}) });
    }
    return out;
  }

  /** Its worker's own helper agents now (SHEP-54): core place() counts one at work as the task at work. */
  private helpersOf(list: List, task: any, live: { address: string }[]) {
    const key = `${list.slug}#${task.id}`, mine = new Set(live.map((a) => a.address.split("/").pop()));
    // on the folder's machine, a child of one of its agents (or the one its startup wait names, helperOfTask)
    return [...this.hub.terminals.values()].filter((k: any) => k.state === "live" && k.labels?.["shepherdr.task"] === key && isHelper(k)
      && machineOf(k.address) === (list.machine ?? null) && helperOfTask(k, mine, task.trust_ask))
      .map((k: any) => ({ address: k.address, status: typeof k.status === "object" ? k.status?.state ?? null : null }));
  }

  private build() {
    const terminals = [...this.hub.terminals.values()];
    const pinList = this.value("tasks.pinned");
    const pins = new Set<string>(Array.isArray(pinList) ? pinList : []);
    const lists = [null, ...this.machines].flatMap((m) => this.lists.get(m) ?? []);

    let settles = Infinity;
    const prompts = new Map<string, string>();
    const read = lists.flatMap((list) => list.tasks.map((task: any) => {
      if (task.prompt) prompts.set(taskKey(list, task), String(task.prompt));
      // its startup wait's agent as this hub names it (onMachine), for all three of these
      const asked = task.trust_ask ? { ...task, trust_ask: onMachine(task.trust_ask, list.machine) } : task;
      // held: a worker its shell holds on the startup prompt that wait names: place() shows the wait, but it is no
      // agent anywhere else (no chat target, no worker, its reply refused by shepherdr-task until it begins)
      const seen = this.agentsOf(list, asked), live = seen.filter((a) => !a.held);
      const helpers = this.helpersOf(list, asked, seen);
      const p = place(list, asked, { live: seen, helpers });
      if (p.settles) settles = Math.min(settles, p.settles);
      // the % its agent's terminal reports itself (OSC 7501's progress, core ownReport), beside shepherdr-task status --done
      const own = live.map((a) => ownReport(this.hub.terminals.get(a.address))).find(Boolean) ?? null;
      const w = reportOf(task, p.section, own);
      const mine = live.filter((a) => a.role !== "reviewer" && a.role !== "helper");
      const worker = mine.find((a) => a.status === "blocked")?.address ?? mine[0]?.address ?? null;
      const last = task.agents?.[task.agents.length - 1];
      return {
        key: taskKey(list, task), ref: refOf(list, task), title: task.title, section: p.section, needs: p.needs,
        sub: secondLine(p, w, p.section === "queued" ? queueReason(list, task) : null), left: leftOf(p, w), pct: w?.done ?? null,
        // what its agent last said (core reportOf): working, and frozen while it
        // needs the person
        said: w?.text ? { text: w.text, done: w.done ?? null, left: w.left ?? null, paused: !!w.paused } : null,
        machine: list.machine, folder: list.folder, slug: list.slug, id: task.id, list: list.name, kind: list.kind ?? null,
        // the space whose Assistant started it (shepherdr-task keeps it): it is counted and listed there
        space: task.space ? (list.machine ? `${list.machine}/${task.space}` : task.space) : null,
        worker, archived: !!task.archived, pinned: pins.has(taskKey(list, task)),
        // dmalis/shepherdr#119: marked urgent by the person, by shepherdr-task's own rule (web/shared/urgent.ts)
        urgent: isUrgent(task),
        // 3.2: the facts the app works a status out from (service/next.ts enrich), as shepherdr-task keeps them
        // x.startup_wait: the agent its startup wait names, as this hub names it (#560): a Send waits while it has no status
        x: { startup_wait: asked.trust_ask ?? null, mode: task.mode ?? null, merged: !!task.merged, quiet: task.quiet ?? null, told: task.told ?? null, automation: task.automation ?? null, stopped_by: task.stopped_by ?? null, stopped_why: task.stopped_why ?? null, stopped_at: task.stopped_at ?? null,
          // dmalis/shepherdr#756: what a paused task keeps for its resume (ghnews.resting), said on its row
          stopped_kept: task.stopped_by === "you" ? [...(task.heads_up ? ["its base moved"] : []), ...(task.pr?.news || task.attention ? ["news on its pull request"] : [])] : null,
          merge_failed: task.merge_failed ?? null, attention_at: task.attention_at ?? null, after: task.after ?? null,
          // layer 3d: who added it (shepherdr_task/launch_gate.py's closed set), for a row not started yet
          added_by: ADDERS.includes(task.added_by) ? task.added_by : null,
          // dmalis/shepherdr#706: why a queued task can't start by itself (core queueHeld), for its row
          queue_held: queueHeld(task),
          // Tasks grouped by who's up: Ready, in its landing line behind another task (core landsAfterAnother)
          land_after: landsAfterAnother(task) ? true : null,
          // dmalis/shepherdr#576: an older record's earlier merge queue entry, never acted on (shepherdr_task/queue_owed.py)
          queue_unsure: task.queue_unsure ? true : null,
          // dmalis/shepherdr#730: why its merge waits for its base branch (shepherdr_task/main_breaks.py), and a withdrawal
          // from GitHub's merge queue GitHub refused
          base_wait: (task.auto_merge || task.merge_queued || task.unqueue_failed) && !task.merged ? task.base_wait ?? null : null,
          unqueue_failed: task.unqueue_failed ? true : null,
          // and a merge the hold let through (the person's own Accept), once it merged
          red_merge: task.merged ? task.red_merge ?? null : null,
          // fork "Needs you 6a": its inferred wait as shepherdr-task keeps it (service/wait-record.ts)
          wait: task.wait ?? null, keeps_waits: list.wait_records === 1,
          // dmalis/shepherdr#592: its worker's typed ask (service/typed-ask.ts)
          ask: task.ask ?? null,
          // #883's follow-up: its landing decision, the wait it was saved on and how it lands (service/landing-ask.ts)
          landed: task.landing_decision ? { wait: task.landing_decision.wait ?? null, answer: task.landing_decision.answer ?? null } : null,
          // another folder's or machine's tasks it still waits for, by title (dmalis/shepherdr#54: its Start dialog says so)
          after_ext: Array.isArray(task.after_ext) ? task.after_ext.filter((e: any) => e && e.state !== "done" && e.state !== "gone").map((e: any) => ({ title: String(e.title ?? e.ref ?? "") })) : null,
          closed_unmerged: !!task.closed_unmerged,
          // nothing to merge: what its card says and why it waits (dmalis/shepherdr#29)
          nothing_to_merge: !!task.nothing_to_merge, left_files: task.left_files ?? null, closed_alone: task.closed_alone ?? null, waits_why: task.waits_why ?? null,
          // dmalis/shepherdr#616: the pair (head, base) a vision hold is for, as its card shows it and its Accept sends it
          vision_held: task.vision_held && typeof task.vision_held === "object" ? { head: task.vision_held.head ?? null, base: task.vision_held.base ?? null } : null,
          // dmalis/shepherdr#882: the one approval record a Ready card shows and its Accept sends (shepherdr_task/landing.py card)
          landing_card: cardOf(task.landing_card),
          // dmalis/shepherdr#48: commits on its branch after its merge (shepherdr_task/after_merge.py), and Working with no
          // agent of its own busy (its live state): a still mark, never the turning ring
          after_merge: task.after_merge ?? null,
          // dmalis/shepherdr#581: the vision it kept from its start (its path and state only, never its text)
          vision: task.vision && typeof task.vision === "object" ? { state: task.vision.state ?? null, path: task.vision.path ?? null, at: task.vision.at ?? null,
            // dmalis/shepherdr#643: who set its path then (take writes none for Herdr's default)
            by: typeof task.vision.by === "string" ? task.vision.by : null } : null,
          // still unless an agent or helper of its own says it's working: an unknown state is still, and only an agent
          // being launched (or one just handed a problem) turns it before it reports
          idle: p.section === "working" && !(live.length ? Date.now() - (task.handed_at ?? 0) < STARTING_MS || (starting(task) && live.some((a) => !a.status)) : starting(task))
            && !live.some((a) => a.status === "working" || a.status === "blocked") && !helpers.some((a) => a.status === "working" || a.status === "blocked")
            ? (live.length ? "idle" : "none") : null,
          // what a Ready task waits on while its checks run, as its row says (dmalis/shepherdr#42)
          // its row's words are its checks' (read a moment apart: a minute's turn may change the time left, never the rest)
          checks_wait: ((cw) => (cw && p.section === "working" && sansLeft(p.why) === sansLeft(cw.line) ? cw : null))(checksWait(task)),
          pick: { agent: task.agent, model: task.model, effort: task.effort, speed: task.speed, perm: task.perm, compact: task.compact },
          // dmalis/shepherdr#602: what explains its settings (What applies here), only what that view shows
          settings: taskFacts(task, refOf(list, task)) },
        scheduled_for: task.state === "scheduled" ? task.scheduled_for ?? null : null,
        started: task.started ?? null, ready_at: task.ready_at ?? null, done_at: task.done_at ?? null,
        summary: task.summary ?? null, details: task.details ?? null, unproven: task.unproven ?? null, pr: task.pr ?? task.pr_seen ?? null, prompt: String(task.prompt ?? "").slice(0, 500), why: p.why ?? null,
        worktree: task.worktree ?? list.folder, base: task.base ?? null, start: task.start ?? null, branch: task.branch ?? null,
        // its own temp folder on its machine, its terminal's TMPDIR (dmalis/shepherdr#216)
        tmp: typeof task.tmp === "string" ? task.tmp : null,
        lastLog: !worker && last?.log ? { path: last.log, kind: last.agent ?? "claude" } : null,
        // its worker's own helper agents (SHEP-54), for the task's detail
        subagents: worker ? subagentsOf(terminals as any[], worker) : [],
        // what finds its artifacts (core/task-artifacts.js): its proof, its agents' terminals while they ran, their logs
        proof: task.proof?.id ?? null,
        reviewerNotice: task.brief_reviewer_fallback?.notice ?? null,
        // dmalis/shepherdr#1149: which review rounds continued their reviewer's session, as shepherdr-task's review_continue.py
        // worded each when it recorded the round (nothing worked out again here)
        reviewContinued: ((ws) => (ws.length ? ws.join(". ") : null))((Array.isArray(task.reviews) ? task.reviews : [])
          .filter((x: any) => typeof x?.continued_words === "string" && x.continued_words)
          .map((x: any) => `Round ${x.round ?? "?"} ${x.continued_words}`)),
        // dmalis/shepherdr#741: its reviewers that wait for the person while it works or waits (info: its card)
        reviewerHeld: reviewerHeld(task),
        // its last recorded review round (shepherdr-task reviews: report and pass passed, changes asked for changes), for the
        // glance feed's Ready items (SHEP-447)
        // dmalis/shepherdr#4: a round recorded from its reviewer's own log whose verdict is must fix asked for changes;
        // dmalis/shepherdr#730: one with a reviewer skipped on the person's word didn't pass, nor does an older round
        // while a newer round of several reviewers is still open (one may wait for the person), or after a newer hand-in
        // without review
        review: ((r) => (r?.result === "changes" || r?.verdict === "must_fix" ? "changes" : r?.waived ? null
          : task.review_round?.state === "open" && (task.review_round.at ?? 0) > (r?.at ?? 0) ? null
          : (task.review_without?.at ?? 0) > (r?.at ?? 0) ? null
          // dmalis/shepherdr#775: a report passed only on its recorded verdict (review_slots.reviewers, the one reader)
          : r?.result === "pass" || (r?.result === "report" && r?.verdict === "clear") ? "passed" : null))((Array.isArray(task.reviews) ? task.reviews : []).filter((x: any) => ["report", "pass", "changes"].includes(x?.result)).pop()),
        agents: (Array.isArray(task.agents) ? task.agents : []).map((a: any) => ({ address: a.address ?? null, at: a.at ?? 0, ended: a.ended ?? null })),
        logs: (Array.isArray(task.agents) ? task.agents : []).map((a: any) => a.log).filter((x: unknown) => typeof x === "string"),
      };
    }));
    // fork Needs you 5/6: a machine that can't be read now keeps its last rows; one no longer listed is forgotten
    for (const m of this.machines) this.lastRows.set(m, read.filter((r) => r.machine === m));
    for (const m of [...this.lastRows.keys()]) if (!this.known.some((k) => k.name === m)) this.lastRows.delete(m);
    const away = this.known.filter((k) => k.state !== "connected" && !this.machines.includes(k.name)).flatMap((k) => this.lastRows.get(k.name) ?? []);
    const rows = away.length ? [...read, ...away] : read;
    this.rows = rows;
    this.prompts = prompts;
    // a task in its grace before Needs you (core GRACE_MS): built again the moment it ends, not up to 10 s later
    if (this.settleTimer) clearTimeout(this.settleTimer);
    this.settleTimer = settles < Infinity ? setTimeout(() => { this.settleTimer = null; this.soon(); }, Math.max(0, settles - Date.now()) + 50) : null;

    const bar = sidebarOf(this.value("spaces-chat"));
    // the spaces: the service's own list (shared "spaces"), each machine's in the order the person dragged them into
    // (core/spaces.js inOrder), and the machines in the order the person dragged them into (SHEP-153)
    const own = (Array.isArray(this.doc().spaces) ? this.doc().spaces : []).map((x: any) => ({ id: x.machine ? `${x.machine}/${x.id}` : x.id, machine: x.machine ?? null, name: x.name ?? "", folder: x.folder ?? "" }));
    const spaces = byMachineOrder(inOrder(own, this.value("spaces-chat")?.order), machineOrderOf(this.value("spaces-chat"))).map((s: any, at: number) => {
      // the one its chat reads: live, else the latest that ended (a message to it starts it again: actions.ts)
      const k = lastAssistantOf(s, terminals as any[]);
      // a space's tasks (SHEP-325, the window's rule: core inSpace): the ones it started and the ones working in its folder
      const here = rows.filter((r) => !r.archived && inSpace(s, r));
      return {
        ...s, at, icon: bar.icons[s.id] ?? null,
        // when its Assistant last changed state (its terminal's status time)
        changedAt: Number((k as any)?.status_ms) || 0,
        section: bar.sections.find((x: any) => (x.spaces ?? []).includes(s.id))?.id ?? null,
        assistant: k?.address ?? null, turn: (k as any)?.turn ?? 0, assistantStatus: k && (k.state !== "live" || (k as any)?.status?.state === "error" || inFront(k) === "shell") ? "stopped" : (k as any)?.status?.state ?? null,
        git: this.gitOf(s),
        unread: isUnread(k),
        // #965: since when its messages wait behind unsent words in its box (shepherdr_task/news.py held_marks), while live
        held: k?.state === "live" ? Number((k as any)?.labels?.["shepherdr.held"]) || 0 : 0,
        red: here.filter((r) => r.section === "needs").length + ((k as any)?.status?.state === "blocked" ? 1 : 0),
        green: here.filter((r) => r.section === "ready").length,
      };
    });
    this.spaces = spaces;
    void this.readGit(spaces);
    // each list's schedules (shepherdr-task auto), with the folder and machine they belong to
    const automations = lists.flatMap((l: any) => (Array.isArray(l.automations) ? l.automations : []).map((a: any) => ({ ...a, folder: l.folder, machine: l.machine ?? null, list: l.name })));
    const known = this.unread.size ? this.known.map((k) => (k.state === "connected" && this.unread.has(k.name) ? { ...k, state: "connecting" } : k)) : this.known;
    // dmalis/shepherdr#756: the Assistants' own open questions (service/person-asks.ts)
    const personAsks = readAsks(lists);
    // dmalis/shepherdr#820: a list that couldn't be read whole is named on the warnings line, never just missing
    const listWarnings: ListWarning[] = [null, ...this.machines].flatMap((m) => (this.cut.get(m) ?? []).map((c) => ({
      id: `lists:${m ?? ""}:${c.name ?? ""}:${c.why}`, kind: "machine" as const, text: `${m ? `${m}: ` : ""}${listCut(c)}`, list: true as const })));
    this.onBuild?.({ spaces, sections: bar.sections, rows, machines: this.machines, known, automations, personAsks, listWarnings });
  }
}
