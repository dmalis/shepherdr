// What the 3.2 app shows on top of the model: Everything and which spaces are home or archived, each task's facts
// (web/shared/view.ts works its status out from them by plain rules: no model in that path), the settings window's
// values for everything and each space, the picker's lists read from each agent's own catalog, the plans' use and
// the warnings line. And the app's own actions on them. The service only says what is so; behaviour stays words the
// agents read (shepherdr-task turns Settings into lines of a brief).
import type { Automation, SchedulePause, Catalog, CatalogAgent, Config, LevelConfig, Place, Snapshot, Task, AgentPick } from "../web/shared/types.ts";
import { HOME, WORK_HOME } from "./paths.ts";
import { moreWarnings } from "../web/shared/machine-facts.ts";
import { settingsWarnings } from "./settings-keeper.ts";
import { oldNamesLeft } from "./old-names.ts";
import { saveWarnings } from "./saves.ts";
import { everythingOf, sameFolder } from "../core/spaces.js";
import { draftOf, readSettings, repoLayer, REPO_SECTIONS, writeSettings } from "./settings.ts";
import type { Expect } from "./settings-safe.ts";
import { repoKey, repoOf } from "../core/host.js";
import { MUST_FIX, ROUNDS } from "../core/settings.js";
import { compactOf } from "../core/agents.js";
import { ASK_AFTER_DEFAULT, askAfterOf, isAskAfter } from "../web/shared/ask-after.ts";
import { DECIDES, DECIDES_DEFAULT, decidesOf } from "../web/shared/decides.ts";
import { VISION_DEFAULT, visionPathProblem } from "../web/shared/vision.ts";
import { ASK_FIRST_KEY, BAN_DEFAULT, BAN_KEY, banOf, cardOf, ITEMS_MAX, itemsOf, NOT_GREEN_DEFAULT, NOT_GREEN_KEY, notGreenOf } from "../web/shared/landing.ts";  // fork #730
import { VISION_CHANGES, VISION_CHANGES_DEFAULT, visionChangesOf, visionPairOf } from "../web/shared/vision-changes.ts";
import { MAIN_BREAKS, MAIN_BREAKS_DEFAULT, MAIN_BREAKS_KEY, baseWaitOf, mainBreaksOf, redMergeOf } from "../web/shared/main-breaks.ts";
import { LIMIT_DEFAULT, LIMIT_KEY, limitOf, LAND_UP_TO_DATE_DEFAULT, LAND_UP_TO_DATE_KEY, landUpToDateOf, REVIEW_CONTINUE_DEFAULT, REVIEW_CONTINUE_KEY, reviewContinueOf, RECOVER_DEFAULT, RECOVER_KEY, recoverOf, BASE_KEY, BUILD_TO_LAST_DEFAULT, BUILD_TO_LAST_KEY, buildToLastOf, DAILY_NOTE_DEFAULT, DAILY_NOTE_KEY, dailyNoteOf, isReviewers, REVIEWERS_KEY, START_TEXTS, TEXT_MAX, WORKTREES_KEY } from "../web/shared/task-groups.ts";  // fork #730 slice 4
import { waitOf } from "./wait-record.ts";
import { typedAskOf } from "./typed-ask.ts";
import { landedOf } from "./landing-ask.ts";
import { setTriage, triageConfig } from "./triage-keys.ts";
import { CODEX_TRUST_KEY, codexTrustOf, setCodexTrust } from "./codex-trust.ts";  // fork #784
import { chatsStartWithoutOf, setChatsStartWithout } from "./chats-start-without.ts";  // fork #1147
import { CHATS_KEY, COMMAND_OUTPUT_DEFAULT, COMMAND_OUTPUT_KEY, commandOutputOf, entriesIn, entriesOf, STARTS_WITHOUT_DEFAULT, STARTS_WITHOUT_KEY } from "../web/shared/starts-without.ts";  // fork #1147
import { MAY_INSTALL_KEY, mayInstallOf, setMayInstall } from "./may-install.ts";  // layer 11f
import { layersFor, repoOwnAt, repoOwnSpace, spaceApplies, spacesOn, spreadChange } from "./applies.ts";
import { repoApplies, type Layers } from "../web/shared/applies.ts";
import * as SC from "../core/settings.js";
import { sourcesOf, type Read as EffectiveRead } from "./effective.ts";  // layer 3c, behind rebuild.effective_settings
import { PRESET_DEFAULT, PRESET_GATES, presetLayer, presetOf, presetValues } from "../web/shared/settings-schema.ts";  // layer 17a
const PRESET_KEY = "preset";

/** core rebuild layer 12's switch (docs/specs/layers/12-the-page.md): the page plugin web/plugins/conversations and the
 *  socket's revisioned patches (live.ts) */
export const LAYER_12 = "conversations";
/** the plugins: Tasks, Artifacts, Search and Alerts are always on; the rest each have a switch */
/** offByDefault: off until switched on in Settings › Plugins (kept in everywhere.plugins_on). demo: only the demo
 *  (web/demo) shows it, a prototype: always off here, and not in Settings › Plugins, so it can't be switched on.
 *  hidden: a layer's switch its switch-on step turns on (everywhere.plugins_on), not listed in Settings › Plugins.
 *  Every switch read from plugins_on is declared here, so the snapshot's `off` and a plugin toggle both know it
 *  (test_repo.LayerSwitches): a toggle keeps in plugins_on only what this list declares */
export const PLUGINS: { id: string; name: string; always?: boolean; offByDefault?: boolean; demo?: boolean; hidden?: boolean; about?: string }[] = [
  { id: "tasks", name: "Tasks", always: true }, { id: "artifacts", name: "Artifacts", always: true }, { id: "terminal", name: "Terminal" },
  { id: "screens", name: "Screens" }, { id: "voice", name: "Voice" }, { id: "schedules", name: "Schedules" }, { id: "reactions", name: "Reactions" },
  { id: "recaps", name: "Recaps" }, { id: "mcp-apps", name: "MCP Apps" },
  { id: "search", name: "Search", always: true }, { id: "alerts", name: "Alerts", always: true },
  { id: "files", name: "Files", offByDefault: true },
  { id: "diff", name: "Diff viewer", offByDefault: true },
  { id: "feedback", name: "Feedback" },
  { id: "triage", name: "Triage" },
  // dmalis/shepherdr#488: the quiet stall view, on by default (quiet only: never counted, never pushed)
  // dmalis/shepherdr#597: its overdue list's built-in display limits (service/stalls.ts LIMITS), said under its switch (about)
  { id: "stalls", name: "Stalls", about: "Lists what holds work up. A stop shows at once; a waiting task, reviewer, held message or blocked schedule run after 5 minutes; a wait on another project’s task after 20. A working task shows after 20 minutes with nothing happening, or once it runs past its own estimate by as much again (at least 20 minutes). A space lists up to 50 waits of each kind, fewer if a machine’s list would pass 128 KB, and counts the overdue rest: shepherdr-task overdue lists every one. Quiet or late working tasks aren’t capped. Only the list: retries and alerts keep their own times." },
  // dmalis/shepherdr#581: a project's vision file, read once as a task starts and given to its agents (shepherdr-task vision.py)
  { id: "vision", name: "Project vision", about: "Gives your agents the project’s vision file, when it has one." },
  // dmalis/shepherdr#756: the Assistant's own questions as cards under Needs you (service/person-asks.ts); off, it asks
  // with its question tool (shepherdr-task alert --ask refuses a new one); one already asked stays a card until answered or
  // withdrawn, so its page part (web/plugins/open-asks) is not switched
  { id: "person-asks", name: "Question cards", about: "Your Assistant asks you on a card under Needs you and keeps working meanwhile. Off, it asks with its own question tool, which holds its turn until you answer; a question it already asked on a card stays there until you answer it." },
  // layer 3d (docs/specs/layers/3d-start-intent.md): off until its Insiders proof, then removed with its off path
  { id: "start-intent", name: "Start and Add for later", offByDefault: true, about: "A task added for later says so on its row, with who added it, and nothing starts it until a start." },
  // core rebuild layer 7 (docs/specs/layers/7-alerts-then-the-outbox.md): the writers' switch; the reader is always on
  // core rebuild layer 9c (docs/specs/layers/9-safe-delivery-and-settlement.md): the send gate on the agent's word
  { id: "safe-delivery", name: "Safe delivery", offByDefault: true, about: "A message to an agent that is still starting or waits on its own prompt is held and goes in once it can take it, never typed into the prompt. Off, messages go as before." },
  { id: "alert-rows", name: "Alerts kept as records", offByDefault: true, about: "Keeps each alert as a record on its machine, so two alerts at once both stay and an alert from a timer needs no agent. Off, alerts work as before; ones kept while it was on still show until they’re cleared." },
  // core rebuild layer 7, part 2: the outbox's writer switch (a worker's question to its Assistant recorded as a message
  // with its delivery marks); its reader, wait-for, is always on
  // core rebuild layer 12 (docs/specs/layers/12-the-page.md): the page over revisioned patches (a page back after a drop
  // resumes from its revision), and the conversations' quiet lines, pinned answered cards and message marks, read from
  // Delivery's record. Off until its Insiders proof; its last pull request deletes the off path and the switch.
  { id: LAYER_12, name: "Conversations and marks", offByDefault: true, about: "A page that lost its link catches up from where it was instead of loading everything again. It also shows each conversation kept in the message store as one quiet line with its delivery marks (a clock until it goes out, with why and for whom; one check once it went in, not yet confirmed; two once its recipient has it; its own mark when it couldn’t be delivered), and your answered question pinned until its asker has it. Your own chat messages to Assistants and tasks, on any machine, are kept there before they go, with the same marks under each, also when one starts its agent; one waiting to send says why, and one that went in is never sent twice, even after a restart. Your answers on question cards get theirs in a later update. Off, a page loads everything again after a drop, and none of these show." },
  // core rebuild layer 11 (docs/specs/layers/11-guards-and-prompts.md): the guard's one decision, read by each agent's
  // guard folder at its next start (shepherdr_task/guard.py); off, the guard's own rules decide alone
  { id: "guard-intent", name: "Guard reads what a command means", offByDefault: true, about: "Agents' guard judges what a command does, not its exact words. It keeps agents from typing into a trust, permission or sign-in prompt, or an agent's own menu, on Shepherdr's own session (not yet the Herdr app's). It no longer takes an Assistant's word that you asked for a command that would stop, restart, update or reconfigure the live Shepherdr (a kill by process number and a copy over the live install included): the command waits under Needs you, for you to run yourself or leave. Applies to agents started after you switch it. Off, the guard works as before." },
  // core rebuild layer 10 (docs/specs/layers/10-authority-fan-out-and-wakeups.md): who may settle a need, read from the
  // switches at that moment. Its id is what authority.py, settings-safe.ts BOUNDARY and needs.ts SETTLEMENT read (Everywhere's
  // plugins_on); listed here so the snapshot's `off` carries it to the readers (the tray, voice) and it can be switched
  { id: "settlement", name: "Settlement", offByDefault: true, about: "Only who may decide a question can answer it, read from your switches at that moment, and Needs you, voice and the phone list only what is yours. Off, answers and Needs you work as before." },
  // core rebuild layers 5 and 5b (docs/specs/layers/5-the-task-store.md, 5b-the-owner.md): read by shepherdr-task only
  // (store.py ARCHIVE_SWITCH, owner.py SWITCH); declared so a Settings toggle no longer drops them from plugins_on
  // core rebuild layer 5 (docs/specs/layers/5-the-task-store.md, "the archive"), opened by #1140: on by default, off here
  // keeps every archived Done task in its list (the rollback folds the archive back before an older version runs)
  { id: "task-archive", name: "Task archive", about: "Moves a Done task you archived, a day after, out of its list into the archive file beside it, so a list that grows stays small and fast. You still see, find and change every one. Off, they stay in the list." },
  { id: "task-owner", name: "Task owner", offByDefault: true, hidden: true },
  { id: "outbox", name: "Messages kept as records", offByDefault: true, about: "Keeps each question a task asks its Assistant as a record with its delivery state, so its worker sees whether it reached the Assistant, or why not yet. Off, questions are told as before; ones kept while it was on still show their state." },
];

function file(): any { try { return readSettings(); } catch { return {}; } }

/** The plugins switched off (Settings › Plugins): left out of the page, their buttons, menu items and settings gone. */
export function offPlugins(): string[] {
  const e = file()?.everywhere, off = Array.isArray(e?.plugins_off) ? e.plugins_off : [], on = Array.isArray(e?.plugins_on) ? e.plugins_on : [];
  return PLUGINS.filter((p) => !p.always && (p.demo || off.includes(p.id) || (p.offByDefault && !on.includes(p.id)))).map((p) => p.id);
}
export const pluginOn = (id: string) => !offPlugins().includes(id);

/* ---------- Settings › Shortcuts: the person's own keys, kept for every device ---------- */

const CMD_ID = /^[a-z][a-z0-9-]*\.[a-z0-9.-]+$/;
const keyList = (v: unknown): string[] | null =>
  Array.isArray(v) && v.length <= 4 && v.every((k) => typeof k === "string" && k.length > 0 && k.length <= 40) ? (v as string[]) : null;

/** everywhere.shortcuts ({"tasks.open": ["G T"]}, [] for none) and everywhere.shortcut_letters_off */
export function shortcutsOf(f: any): { keys: Record<string, string[]>; letters: boolean } {
  const raw = f?.everywhere?.shortcuts;
  const keys: Record<string, string[]> = {};
  if (raw && typeof raw === "object" && !Array.isArray(raw)) for (const [id, v] of Object.entries(raw)) { const l = keyList(v); if (CMD_ID.test(id) && l) keys[id] = l; }
  return { keys, letters: f?.everywhere?.shortcut_letters_off !== true };
}

/** "shortcut.<id>": its keys (null: back to its default); "shortcuts.reset": every one back; "shortcuts.letters" */
function setShortcut(next: any, key: string, value: unknown) {
  const e = (next.everywhere ??= {});
  if (key === "shortcuts.letters") { if (value === false) e.shortcut_letters_off = true; else delete e.shortcut_letters_off; return; }
  if (key === "shortcuts.reset") { delete e.shortcuts; return; }
  const id = key.slice("shortcut.".length);
  if (!CMD_ID.test(id) || ["__proto__", "constructor", "prototype"].some((w) => id.includes(w))) throw new Error("That isn't a command.");
  const own = { ...(e.shortcuts && typeof e.shortcuts === "object" ? e.shortcuts : {}) };
  if (value === null) delete own[id];
  else { const l = keyList(value); if (!l) throw new Error("Those aren't keys."); own[id] = l; }
  if (Object.keys(own).length) e.shortcuts = own; else delete e.shortcuts;
}

/* ---------- settings: everything's, and a space's own on top ---------- */

const ROLE = { Chats: "coordinator", Tasks: "worker", Reviews: "reviewer" } as const;
// dmalis/shepherdr#882: decides (Your Assistant decides at ready) is the default (settings.py MERGE_DEFAULT)
const MERGE: Record<string, LevelConfig["merge"]> = { decides: "decides", ask: "done", checks: "checks", auto: "now" };
const MERGE_BACK: Record<LevelConfig["merge"], string> = { decides: "decides", done: "ask", checks: "checks", now: "auto" };
// Both reviewers: the two CLIs Shepherdr runs, each reviewing every task in parallel
const BOTH = ["claude", "codex"];
// fork #219: compact, the size its CLI compacts at, only where one is set (none: the CLI's own)
const pickOf = (v: any): AgentPick | null => (v && typeof v === "object" && typeof v.agent === "string" ? { agent: v.agent, model: v.model ?? null, effort: v.effort ?? null, fast: v.fast === "ultrafast" ? "ultrafast" : !!v.fast, perm: v.perm ?? null,
  ...(compactOf(v.compact) ? { compact: compactOf(v.compact) } : {}) } : null);

const PICK_FIELDS = ["agent", "model", "effort", "fast", "perm", "compact"];
/** an agent entry's fields its row never shows (an older launch command, argv): a Reset keeps them (layer 3c) */
const unshown = (p: unknown): Record<string, unknown> => (p && typeof p === "object" && !Array.isArray(p)
  ? Object.fromEntries(Object.entries(p).filter(([f]) => !PICK_FIELDS.includes(f) && f !== "agents")) : {});

/** What an unset role runs: the first installed agent's own defaults; reviews, the other agent where there is one. */
export type Defaults = { Chats: AgentPick; Tasks: AgentPick; Reviews: AgentPick };

/** fieldwise: a role's pick merged field by field over base's, as shepherdr-task's settings_for merges a file's layers
 *  (dmalis/shepherdr#640: a repo, or the older machine layer, may set only a model or an effort) */
function levelOf(layer: any, base: LevelConfig, fieldwise = false): { lv: LevelConfig; own: string[] } {
  // layer 17a: a level's preset fills what the level doesn't set, just below its own values (effective_settings
  // with_presets): its values go on first, and byPreset says which rows it filled, for their source line
  const preset = presetOf(layer);
  if (preset) {
    const filled = levelOf(presetLayer(preset, false), base, fieldwise);   // its gates: withGates, below every level
    base = { ...filled.lv, byPreset: { ...base.byPreset, ...Object.fromEntries(filled.own.map((id) => [id, preset])) } };
  }
  const own: string[] = [];
  const agents = { ...base.agents };
  for (const [name, key] of Object.entries(ROLE) as [keyof typeof ROLE, string][]) {
    const raw = layer?.[key];
    const set = fieldwise && raw && typeof raw === "object" && !Array.isArray(raw)
      ? Object.fromEntries(Object.entries(raw).filter(([k, v]) => PICK_FIELDS.includes(k) && v !== null && v !== undefined)) : null;
    const p = set ? (Object.keys(set).length ? pickOf({ ...base.agents[name], ...set }) : null) : pickOf(raw);
    if (p) { agents[name] = p; own.push(`agents.${name}`); }
  }
  const t = layer?.tasks ?? {};
  const has = (k: string) => t[k] !== undefined && t[k] !== null;
  if (has("review_rounds")) own.push("review");
  if (has("merge")) own.push("merge");
  if (has("proof")) own.push("proof");
  if (has("must_fix")) own.push("must_fix");
  // fork Needs you 6b: Ask me after (tasks.ask_after, minutes; 0: right away)
  if (has("ask_after")) own.push("ask_after");
  const decides = decidesOf(t.decides);  // fork #551
  if (decides) own.push("decides");
  // fork #581: a path, or false: off for this project
  const vision = t.vision === false || (typeof t.vision === "string" && /^(off|false|none)$/i.test(t.vision.trim())) ? false
    : typeof t.vision === "string" && !visionPathProblem(t.vision) ? t.vision.trim() : null;
  if (vision !== null) own.push("vision");
  // fork #730: what lands when review isn't fully green, and the person's Ask me first phrases ([] here: none, over a
  // level below)
  const notGreen = notGreenOf(t[NOT_GREEN_KEY]);
  if (notGreen) own.push(NOT_GREEN_KEY);
  const askFirst = Array.isArray(t[ASK_FIRST_KEY]) ? itemsOf(t[ASK_FIRST_KEY]) : null;
  if (askFirst) own.push(ASK_FIRST_KEY);
  const banRisk = banOf(t[BAN_KEY]);  // fork #730: Ban risk
  if (banRisk) own.push(BAN_KEY);
  const visionChanges = visionChangesOf(t.vision_changes);  // fork #616
  if (visionChanges) own.push("vision_changes");
  const mainBreaks = mainBreaksOf(t[MAIN_BREAKS_KEY]);  // fork #730: When main breaks
  if (mainBreaks) own.push(MAIN_BREAKS_KEY);
  // fork Needs you 3/6: Space alerts, kept as "alerts": "muted" | "on" in a space's own settings
  const alerts = layer?.alerts === "muted" ? "Muted" : layer?.alerts === "on" ? "On" : null;
  if (alerts) own.push("alerts");
  // several reviewers (reviewer.agents, a list of CLIs: shepherdr-task's settings.reviewer_picks); [] is "one", set here
  const several = Array.isArray(layer?.reviewer?.agents) ? layer.reviewer.agents : null;
  if (several) own.push("reviewBoth");
  // fork #730 slice 4: Starting's rows and the Daily note
  const text = (k: string) => (typeof t[k] === "string" ? t[k] : null);
  for (const k of [...START_TEXTS, BASE_KEY]) if (text(k) !== null && text(k)!.trim()) own.push(k);
  const worktrees = typeof t.worktrees === "boolean" ? t.worktrees : null;
  if (worktrees !== null) own.push(WORKTREES_KEY);
  const dailyNote = dailyNoteOf(t[DAILY_NOTE_KEY]);
  if (dailyNote !== null) own.push(DAILY_NOTE_KEY);
  const buildToLast = buildToLastOf(t[BUILD_TO_LAST_KEY]);  // fork #794
  if (buildToLast !== null) own.push(BUILD_TO_LAST_KEY);
  const recoverStopped = recoverOf(t[RECOVER_KEY]);  // fork #1118
  if (recoverStopped !== null) own.push(RECOVER_KEY);
  const startsWithout = Array.isArray(t[STARTS_WITHOUT_KEY]) ? entriesIn(t[STARTS_WITHOUT_KEY]) : null;  // fork #1147
  if (startsWithout) own.push(STARTS_WITHOUT_KEY);
  const commandOutput = commandOutputOf(t[COMMAND_OUTPUT_KEY]);
  if (commandOutput !== null) own.push(COMMAND_OUTPUT_KEY);
  const reviewContinue = reviewContinueOf(t[REVIEW_CONTINUE_KEY]);  // fork #1149
  if (reviewContinue !== null) own.push(REVIEW_CONTINUE_KEY);
  const landUpToDate = landUpToDateOf(t[LAND_UP_TO_DATE_KEY]);  // fork #1154
  if (landUpToDate !== null) own.push(LAND_UP_TO_DATE_KEY);
  const limitCarryOn = limitOf(t[LIMIT_KEY]);  // fork #1148
  if (limitCarryOn !== null) own.push(LIMIT_KEY);
  const textOf = (k: string, was?: string) => (text(k)?.trim() ? text(k)! : was ?? "");
  if (preset) own.push("preset");
  const byPreset = Object.fromEntries(Object.entries(base.byPreset ?? {}).filter(([id]) => !own.includes(id)));
  // layer 17: an approval gate set by hand here or below, as withGates reads one (any value, not null)
  const gatesSet = [...new Set([...(base.gatesSet ?? []), ...PRESET_GATES.filter((k) => has(k.slice(6)))])];
  return {
    own,
    lv: {
      agents,
      review: has("review_rounds") ? Number(t.review_rounds) > 0 : base.review,
      merge: has("merge") ? MERGE[t.merge] ?? base.merge : base.merge,
      ...(has("merge") && MERGE[t.merge] ? { mergeSet: true } : {}),
      proof: has("proof") ? !!t.proof : base.proof,
      // fork #11: Review rounds and Must fix
      rounds: has("review_rounds") ? Number(t.review_rounds) || 0 : base.rounds,
      mustFix: has("must_fix") && MUST_FIX.some(([v]: any) => v === t.must_fix) ? t.must_fix : base.mustFix,
      alerts: alerts ?? base.alerts ?? "On",
      askAfter: has("ask_after") ? askAfterOf(t.ask_after) : base.askAfter ?? ASK_AFTER_DEFAULT,
      decides: decides ?? base.decides ?? DECIDES_DEFAULT,
      vision: vision ?? base.vision ?? VISION_DEFAULT,
      reviewNotGreen: notGreen ?? base.reviewNotGreen ?? NOT_GREEN_DEFAULT,
      askFirstFor: askFirst ?? base.askFirstFor ?? [],
      banRisk: banRisk ?? base.banRisk ?? BAN_DEFAULT,
      // set by hand at this level (Everything shows Reset for it, its default value too)
      ...(banRisk ? { banRiskSet: true } : {}),
      visionChanges: visionChanges ?? base.visionChanges ?? VISION_CHANGES_DEFAULT,
      // fork #616: set by hand at this level (Everything shows Reset for it, its default value too)
      ...(visionChanges ? { visionChangesSet: true } : {}),
      mainBreaks: mainBreaks ?? base.mainBreaks ?? MAIN_BREAKS_DEFAULT,
      ...(mainBreaks ? { mainBreaksSet: true } : {}),
      reviewBoth: several ? BOTH.every((a) => several.includes(a)) : base.reviewBoth,
      setup: textOf("setup", base.setup),
      startNotes: textOf("start_notes", base.startNotes),
      finishNotes: textOf("finish_notes", base.finishNotes),
      worktrees: worktrees ?? base.worktrees ?? true,
      base: textOf(BASE_KEY, base.base).trim(),
      dailyNote: dailyNote ?? base.dailyNote ?? DAILY_NOTE_DEFAULT,
      buildToLast: buildToLast ?? base.buildToLast ?? BUILD_TO_LAST_DEFAULT,
      recoverStopped: recoverStopped ?? base.recoverStopped ?? RECOVER_DEFAULT,
      startsWithout: startsWithout ?? base.startsWithout ?? STARTS_WITHOUT_DEFAULT,
      commandOutput: commandOutput ?? base.commandOutput ?? COMMAND_OUTPUT_DEFAULT,
      reviewContinue: reviewContinue ?? base.reviewContinue ?? REVIEW_CONTINUE_DEFAULT,
      landUpToDate: landUpToDate ?? base.landUpToDate ?? LAND_UP_TO_DATE_DEFAULT,
      limitCarryOn: limitCarryOn ?? base.limitCarryOn ?? LIMIT_DEFAULT,
      preset: preset ?? base.preset ?? PRESET_DEFAULT,
      ...(gatesSet.length ? { gatesSet } : {}),
      ...(Object.keys(byPreset).length ? { byPreset } : {}),
    },
  };
}

/** layer 17a, review round 1: the approval gates of the most specific preset (`preset`) fill each gate no level in
 *  `explicit` sets, below every explicit value (effective_settings.with_presets) */
function withGates(lv: LevelConfig, preset: string | null, explicit: any[]): LevelConfig {
  if (!preset) return lv;
  const set = (k: string) => explicit.some((l) => l?.tasks?.[k.slice(6)] !== undefined && l?.tasks?.[k.slice(6)] !== null);
  const open = PRESET_GATES.filter((k) => !set(k) && k in presetValues(preset));
  if (!open.length) return lv;
  const t = Object.fromEntries(open.map((k) => [k.slice(6), presetValues(preset)[k]]));
  const { lv: out, own } = levelOf({ tasks: t }, lv);
  for (const f of ["mergeSet", "banRiskSet", "visionChangesSet", "mainBreaksSet"] as const) if (!(lv as any)[f]) delete (out as any)[f];
  const { gatesSet: _filled, ...kept } = out;   // a preset's gate is no value set by hand
  return { ...kept, ...(lv.gatesSet ? { gatesSet: lv.gatesSet } : {}), byPreset: { ...lv.byPreset, ...Object.fromEntries(own.map((id) => [id, preset])) } };
}

/** SHEP-335: a repo (or plain folder) tasks work in, on its machine: its key in settings.json "repos" (core/host.js
 *  repoKey), the spaces sitting on it and how many tasks work there. */
export type RepoInfo = { key: string; folder: string; machine: string | null; name: string; spaces: string[]; tasks: number; plain?: boolean };
const only = (layer: any, keep: (k: string) => boolean) => Object.fromEntries(Object.entries(layer && typeof layer === "object" ? layer : {}).filter(([k]) => keep(k)));
/** A repo's own task settings: its "repos" entry, else (a file not moved yet) the task settings of a space on it. */
export function repoOwn(f: any, r: { key: string; spaces: string[] }): any {
  if (f.repos?.[r.key]) return only(f.repos[r.key], (k) => REPO_SECTIONS.includes(k));
  const sp = r.spaces.map((id) => f.spaces?.[id]).find((l) => l && REPO_SECTIONS.some((k) => k in l));
  return only(sp, (k) => REPO_SECTIONS.includes(k));
}

/** The folder a space's tasks are kept by: its repo's main checkout (from its git's common folder), else its own. */
const repoFolder = (sp: { folder?: string; git?: { repo?: string } | null }) => {
  const repo = sp.git?.repo ?? "";
  return repo.endsWith("/.git") ? repo.slice(0, -5) : sp.folder ?? "";
};
/** A space's repo key (settings.json "repos"), or null when it has no folder. machine: the space's, null here. */
export const spaceRepo = (sp: { folder?: string; machine?: string | null; git?: { repo?: string } | null } | null | undefined) =>
  sp?.folder ? repoKey(sp.machine ?? null, repoFolder(sp)) : null;

/** The repos and folders tasks work in or a space sits on, per machine (spaces: Shepherdr's, their machine null here; tasks:
 *  the snapshot's, `on` their machine by name; host: this machine's name). A space in a repo's subfolder or worktree is
 *  on the repo's main checkout, as shepherdr-task keys a folder's tasks. Most tasks first. */
export function reposOf(spaces: { id: string; folder?: string; machine?: string | null; git?: { repo?: string } | null; archived?: boolean }[],
  tasks: { on?: string; taskFolder?: string; work?: { repo?: boolean } }[], host: string | null): RepoInfo[] {
  const out = new Map<string, RepoInfo>();
  const at = (machine: string | null, folder: string) => {
    const key = repoKey(machine, folder);
    let r = out.get(key);
    if (!r) out.set(key, (r = { key, folder, machine, name: folder.split("/").filter(Boolean).pop() ?? "/", spaces: [], tasks: 0 }));
    return r;
  };
  for (const sp of spaces) if (sp.folder) at(sp.machine ?? null, repoFolder(sp)).spaces.push(sp.id);
  for (const t of tasks) if (t.taskFolder) {
    const r = at(!t.on || t.on === host ? null : t.on, t.taskFolder);
    r.tasks++;
    // dmalis/shepherdr#602: its task list says it is a folder without git (store.py loc kind)
    if (t.work?.repo === false) r.plain = true;
  }
  return [...out.values()].sort((a, b) => b.tasks - a.tasks || a.folder.localeCompare(b.folder));
}

/** dmalis/shepherdr#640: a repo's level for the editor, through What applies here's layers in shepherdr-task's order
 *  (settings.py settings_for): Everywhere's (all), then the older machine layer's task sections, then the repo's own.
 *  own: only what the repo itself sets (its Reset). */
export function repoLevel(l: Layers, all: LevelConfig): LevelConfig & { own: string[]; older?: string[] } {
  const older = levelOf(only(l.legacy, (k) => REPO_SECTIONS.includes(k)), all, true);
  const mine = levelOf(l.project, older.lv, true);
  const own = mine.own;
  const lv = withGates(mine.lv, presetOf(l.project), [l.everywhere, l.legacy, l.project]);
  // what the older layer sets: an editor row the repo doesn't set itself says so instead of Same as Everything, and a
  // Reset there goes back to it, not to Everything's
  return { ...lv, own, ...(older.own.length ? { older: older.own } : {}) };
}

/** effective: layer 3c's Python read (service/effective.ts), given only while Everywhere's rebuild.effective_settings is
 *  on: each level's sources (from), Reset (own) and older rows come from it instead of levelOf. */
/** layer 11b: what each machine's guard did with the switch guard-intent at its last agent start, in words for its
 *  Settings row: where it failed and why, then which haven't taken it yet; none when every machine has */
export function guardTaken(on: boolean, machines: { name: string; guard?: { want?: boolean; on?: boolean; failed?: string } }[]): string | undefined {
  const failed = machines.filter((m) => m.guard?.failed).map((m) => `${m.name} (${m.guard!.failed})`);
  const behind = machines.filter((m) => !m.guard?.failed && (m.guard ? !!m.guard.on !== on : on)).map((m) => m.name);
  return [...(failed.length ? [`Couldn't apply on ${failed.join(", ")}.`] : []),
    ...(behind.length ? [`Not taken yet on ${behind.join(", ")}: it applies at the next agent start there.`] : [])].join(" ") || undefined;
}

export function configOf(input: { defaults: Defaults; spaces: string[]; secrets: { name: string; space: string | null }[]; plans: Config["plans"]; addMachine?: string; desktops?: string[]; repos?: RepoInfo[]; effective?: EffectiveRead; guards?: Parameters<typeof guardTaken>[1] }): Config {
  const f = file();
  const start: LevelConfig = { agents: input.defaults, review: false, reviewBoth: false, merge: "checks", proof: false, rounds: 0, mustFix: "major" };   // #603: Prototype's, Shepherdr's defaults
  const all = withGates(levelOf(f.everywhere, start).lv, presetOf(f.everywhere), [f.everywhere]);
  const spaces: Config["spaces"] = {};
  // a space keeps only what is about itself (its Assistant: Chats); its tasks' settings are its repo's
  for (const id of input.spaces) {
    const layer = f.spaces?.[id];
    if (!layer) continue;
    const { lv, own } = levelOf(only(layer, (k) => !REPO_SECTIONS.includes(k)), all);
    if (own.length) spaces[id] = { ...lv, own };
  }
  const known = [...(input.repos ?? [])];
  for (const key of Object.keys(f.repos ?? {})) if (!known.some((r) => r.key === key)) {
    const { machine, folder } = repoOf(key);
    known.push({ key, folder, machine, name: folder.split("/").filter(Boolean).pop() ?? "/", spaces: [], tasks: 0 });
  }
  const repos: Config["repos"] = known.map(({ plain, ...r }) => {
    // dmalis/shepherdr#602: an older file's space settings as shepherdr-task picks them (repo_own), for the editor and
    // What applies here alike; #640: the same layers for both, so the editor's value is the row's
    const l = layersFor(f, r.machine, repoOwnAt(f, r.key, r.folder, r.machine, null, REPO_SECTIONS));
    return { ...r, ...repoLevel(l, all), applies: repoApplies(l, { plain }) };
  });
  const off = offPlugins();
  const eff = input.effective;
  if (eff?.answer) {
    const a = eff.answer;
    Object.assign(all, { from: sourcesOf(a.all, "everywhere").from });
    for (const [id, lv] of Object.entries(spaces)) {
      const s = sourcesOf(a.spaces?.[id], "space");
      Object.assign(lv, { from: s.from, own: s.own });
    }
    for (const r of repos) {
      const s = sourcesOf(a.repos?.[r.key], "project");
      Object.assign(r, { from: s.from, own: s.own });
      if (s.older.length) r.older = s.older; else delete r.older;
    }
  }
  return {
    all, spaces, repos,
    ...(eff ? { settingsRead: { ...(eff.loading ? { loading: true as const } : {}), ...(eff.stale ? { stale: eff.stale } : {}) } } : {}),
    secrets: input.secrets.map((s) => ({ name: s.name, scope: s.space ?? "all" })),
    plugins: PLUGINS.filter((p) => !p.demo && !p.hidden).map((p) => ((taken) => ({ id: p.id, name: p.name, on: !off.includes(p.id), ...(p.always ? { always: true } : {}), ...(p.about ? { about: p.about } : {}), ...(taken ? { taken } : {}) }))(
      p.id === "guard-intent" && input.guards ? guardTaken(!off.includes(p.id), input.guards) : undefined)),
    plans: input.plans,
    shortcuts: shortcutsOf(f),
    // Settings › Triage (fork #235): its keys, Everywhere's and each of this machine's repos'
    ...(off.includes("triage") ? {} : { triage: triageConfig(f, repos) }),
    codexPerm: (SC as any).codexPermOf(f),
    codexTrust: codexTrustOf(f),  // fork #784: Settings › Agents › Trust task folders
    chatsStartWithout: chatsStartWithoutOf(f),  // fork #1147: Settings › Agents › Chats start without
    mayInstall: mayInstallOf(f),  // layer 11f: Settings › Agents › Shepherdr may install and restart itself
    ...(input.addMachine ? { addMachine: input.addMachine } : {}),
    ...(input.desktops?.length ? { desktops: input.desktops } : {}),
  };
}

/** One setting changed from the settings window: for everything ("all"), a repo ("repo:<its key>", SHEP-335) or a space;
 *  null puts a row back to Everything's value (Reset). A task's setting asked of a space (a voice call) goes to the repo
 *  it sits on (scope.repo); on a repo, `scope` is a space sitting on it, if any (what a file not moved yet carries).
 *  expect: a setting request's Set (#928's follow-up), a task setting's write bound to the value its card was asked
 *  over, checked by the writer in the same locked step (settings-safe.ts Expect); any other key refuses it.
 *  Returns what the page needs back: a preset's Apply, its Undo (the values it cleared, as they were). */
export function setConfig(place: string, key: string, value: unknown, scope?: { id: string; name: string; machine: string | null; folder?: string | null; repo?: string | null } | null, expect: Expect | null = null): { undo?: Record<string, unknown> } | void {
  // read strictly: a file that can't be read now refuses the change, never a write of {} and one setting over all of it
  const next = draftOf(readSettings());
  if (expect && (/^(plugin|shortcut|shortcuts|analytics|triage)\./.test(key) || key === "codexPerm" || key === CODEX_TRUST_KEY || key === MAY_INSTALL_KEY)) {
    throw new Error("That setting can't be set from a card.");
  }
  if (key.startsWith("plugin.")) {
    const id = key.slice(7);
    if (!PLUGINS.some((p) => p.id === id && !p.always)) throw new Error("That plugin is always on.");
    if (PLUGINS.some((p) => p.id === id && p.demo)) throw new Error("That plugin is a prototype: only the demo shows it.");
    if (PLUGINS.some((p) => p.id === id && p.hidden)) throw new Error("That switch is turned on by its layer's switch-on step, not here.");
    const e = (next.everywhere ??= {});
    const off = new Set<string>(Array.isArray(e.plugins_off) ? e.plugins_off : []), on = new Set<string>(Array.isArray(e.plugins_on) ? e.plugins_on : []);
    if (value) { off.delete(id); on.add(id); } else { off.add(id); on.delete(id); }
    const optIn = (x: string) => PLUGINS.some((p) => p.id === x && p.offByDefault);
    for (const x of [...on]) if (!optIn(x)) on.delete(x);
    if (off.size) e.plugins_off = [...off]; else delete e.plugins_off;
    if (on.size) e.plugins_on = [...on]; else delete e.plugins_on;
    return writeSettings(next, { allow: ["everywhere/plugins_off", "everywhere/plugins_on"] });
  }
  if (key.startsWith("shortcut.") || key === "shortcuts.reset" || key === "shortcuts.letters") {
    setShortcut(next, key, value);
    return writeSettings(next, { allow: ["everywhere/shortcuts", "everywhere/shortcut_letters_off"] });
  }
  if (key === "codexPerm") {
    // SHEP-565: Settings › Agents › Codex permission, for every machine; Auto (Shepherdr's default) unsets it
    if (place !== "all") throw new Error("The Codex permission is set for every space at once.");
    const id = value === null ? "auto" : String(value);
    if (!(SC as any).CODEX_PERMS.some(([x]: string[]) => x === id)) throw new Error("Not one of its choices.");
    const e = (next.everywhere ??= {});
    const a = { ...(e.agents ?? {}) };
    if (id === "auto") delete a.codex_perm; else a.codex_perm = id;
    if (Object.keys(a).length) e.agents = a; else delete e.agents;
    return writeSettings(next);
  }
  if (key === "analytics.on" || key === "analytics.noted") {
    // Settings › Personal analytics (SHEP-453): its switch, and its first-time note seen; for every machine
    const e = (next.everywhere ??= {});
    if (key === "analytics.on") { if (value === false) e.analytics_off = true; else delete e.analytics_off; }
    else e.analytics_noted = true;
    return writeSettings(next, { allow: ["everywhere/analytics_off", "everywhere/analytics_noted"] });
  }
  // fork #784: Settings › Agents › Trust task folders, Everywhere's or a space's (service/codex-trust.ts)
  if (key === CODEX_TRUST_KEY) return writeSettings(next, { allow: setCodexTrust(next, place, value, scope) });
  // fork #1147: Settings › Agents › Chats start without, Everywhere's or a space's (service/chats-start-without.ts)
  if (key === CHATS_KEY) return writeSettings(next, { allow: setChatsStartWithout(next, place, value, scope) });
  // layer 11f: Settings › Agents › Shepherdr may install and restart itself, a space's own (service/may-install.ts)
  if (key === MAY_INSTALL_KEY) return writeSettings(next, { allow: setMayInstall(next, place, value, scope) });
  if (key.startsWith("triage.")) {
    // Settings › Triage (fork #235): checked as shepherdr-task checks them (service/triage-keys.ts); the level's schedule
    // follows in main.ts once saved
    if (!pluginOn("triage")) throw new Error("Triage is switched off in Settings › Plugins.");
    if (["__proto__", "constructor", "prototype"].includes(place.slice(5))) throw new Error("That repo isn't here any more.");
    setTriage(next, place, key, value, scope?.id ?? null);
    // the one place it changed (a repo's settings move from the space they sat on: settings.ts repoLayer)
    return writeSettings(next, { allow: place === "all" ? ["everywhere/triage"] : [`repos/${place.slice(5)}`, ...(scope?.id ? [`spaces/${scope.id}`] : [])] });
  }
  const all = place === "all";
  const repoPlace = place.startsWith("repo:") ? place.slice(5) : null;
  const forTasks = /^agents\.(Tasks|Reviews)$/.test(key) || ["review", "reviewBoth", "merge", "proof", "review_rounds", "must_fix", "ask_after", "vision", "vision_changes", "decides", NOT_GREEN_KEY, ASK_FIRST_KEY, BAN_KEY,
    REVIEWERS_KEY, ...START_TEXTS, BASE_KEY, WORKTREES_KEY, DAILY_NOTE_KEY, BUILD_TO_LAST_KEY, RECOVER_KEY, STARTS_WITHOUT_KEY, COMMAND_OUTPUT_KEY, REVIEW_CONTINUE_KEY, LAND_UP_TO_DATE_KEY, LIMIT_KEY, MAIN_BREAKS_KEY].includes(key) || key === PRESET_KEY;
  const repo = repoPlace ?? (forTasks && !all ? scope?.repo ?? null : null);
  if (repo !== null && !/^(\/|[\w.-]+:\/)/.test(repo)) throw new Error("That repo isn't here any more.");
  if (repoPlace && !forTasks) throw new Error("That is set per space.");
  if (!all && !repoPlace && !scope) throw new Error("That space isn't here any more.");
  if (!all && !repoPlace && forTasks && !repo) throw new Error("This space isn't in a repo or folder tasks can use.");
  if (!all && ["__proto__", "constructor", "prototype"].includes(place)) throw new Error("That space isn't here any more.");
  // dmalis/shepherdr#602: a repo's own change moves an older file's space settings from the space its page showed
  // (repoOwnSpace, shepherdr-task's repo_own), not just any space on it
  const at = repoPlace?.match(/^([\w.-]+):(\/.*)$/);
  const created = !!repoPlace && !next.repos?.[repoPlace];
  const from = created ? repoOwnSpace(next, at ? at[2]! : repoPlace!, at ? at[1]! : null, null) ?? null : scope?.id ?? null;
  // ... and when the spaces there keep different task settings, a repo entry would change what the others' tasks get:
  // the change goes into each of them instead (spreadChange), nothing else changed
  const there = created ? spacesOn(next, at ? at[2]! : repoPlace!, at ? at[1]! : null) : [];
  const own = (id: string) => JSON.stringify(Object.fromEntries(REPO_SECTIONS.map((k) => [k, next.spaces?.[id]?.[k] ?? null])));
  const split = there.length > 1 && there.some((id) => own(id) !== own(there[0]!));
  const before = split ? structuredClone(Object.fromEntries(REPO_SECTIONS.filter((k) => k in (next.spaces?.[from!] ?? {})).map((k) => [k, next.spaces[from!][k]]))) : null;
  const layer = all ? (next.everywhere ??= {}) : repo ? repoLayer(next, repo, from) : ((next.spaces ??= {})[place] ??= {});
  if (!all && !repo) {
    if (scope!.folder) layer.folder = scope!.folder;
    layer.name = scope!.name;
    if (scope!.machine) layer.machine = scope!.machine;
  }
  const task = (field: string, v: unknown) => {
    const t = { ...(layer.tasks ?? {}) };
    if (v === null) delete t[field]; else t[field] = v;
    if (Object.keys(t).length) layer.tasks = t; else delete layer.tasks;
  };
  const m = /^agents\.(Chats|Tasks|Reviews)$/.exec(key);
  let back: { undo?: Record<string, unknown> } | void = undefined;
  if (m) {
    const p = value === null ? null : pickOf(value);
    if (value !== null && (!p || !/^[\w.-]{1,40}$/.test(p.agent) || [p.model, p.effort, p.perm].some((x) => x != null && !/^[\w.\[\]:/ -]{1,80}$/.test(String(x))))) throw new Error("Not an agent.");
    if (value !== null && (value as any).compact != null && !compactOf((value as any).compact)) throw new Error("Compact at takes a size of 100k tokens or more.");
    const role = ROLE[m[1] as keyof typeof ROLE];
    // the reviewers' list (reviewBoth) stays when the pick changes
    const several = role === "reviewer" && Array.isArray(layer.reviewer?.agents) ? { agents: layer.reviewer.agents } : null;
    // fork #219: Default on a repo or a space is the CLI's own (0), not the size Everywhere sets (shepherdr-task merges a
    // pick's fields over Everywhere's)
    const pick = p && (place === "all" || p.compact ? p : { ...p, compact: 0 });
    // layer 3c, review round 2: Reset clears only the fields the row shows; an older launch command (argv) the row
    // never shows stays, so a Reset can't delete saved work
    const hidden = value === null ? unshown(layer[role]) : {};
    const kept = { ...hidden, ...several };
    if (pick) layer[role] = { ...pick, ...several }; else if (Object.keys(kept).length) layer[role] = kept; else delete layer[role];
  } else if (key === "reviewBoth") {
    // on: Claude Code and Codex both review (reviewer.agents); off: one ([] says so over a level below); null: inherit
    const rv = { ...(layer.reviewer ?? {}) };
    if (value === null) delete rv.agents; else rv.agents = value ? [...BOTH] : [];
    if (Object.keys(rv).length) layer.reviewer = rv; else delete layer.reviewer;
  } else if (key === REVIEWERS_KEY) {
    // fork #730 slice 4, Reviewers: One, Two side by side or Off, in the two keys Review and Review by both always wrote
    // (tasks.review_rounds, reviewer.agents); null: both back to the level above. Off keeps the reviewers' list.
    if (value !== null && !isReviewers(value)) throw new Error("Not one of its choices.");
    const rv = { ...(layer.reviewer ?? {}) };
    if (value === null) { task("review_rounds", null); delete rv.agents; }
    else {
      const was = Number(layer.tasks?.review_rounds ?? next.everywhere?.tasks?.review_rounds) || 0;
      task("review_rounds", value === "off" ? 0 : Math.max(1, was));
      // one on Everything is its default (no list); one on a repo says so over Everything's two
      if (value === "two") rv.agents = [...BOTH];
      else if (value === "one") { if (all) delete rv.agents; else rv.agents = []; }
    }
    if (Object.keys(rv).length) layer.reviewer = rv; else delete layer.reviewer;
  } else if ((START_TEXTS as readonly string[]).includes(key)) {
    // fork #730 slice 4, Starting: as the window's boxes keep them (service/settings.ts NOTES); empty: the level above's
    if (value !== null && typeof value !== "string") throw new Error("Not a text.");
    const v = typeof value === "string" && value.trim() ? value.slice(0, TEXT_MAX) : null;
    task(key, v);
  } else if (key === BASE_KEY) {
    // a repo's own: new tasks branch from it (checked there first: main.ts); empty: the folder's branch
    if (all) throw new Error("A base branch is set per repo.");
    if (value !== null && typeof value !== "string") throw new Error("Not a branch.");
    const v = typeof value === "string" ? value.trim() : "";
    if (v && !(SC as any).branchShape(v)) throw new Error((SC as any).BASE.missing(v));
    task(BASE_KEY, v || null);
  } else if (key === WORKTREES_KEY || key === DAILY_NOTE_KEY || key === BUILD_TO_LAST_KEY || key === RECOVER_KEY || key === REVIEW_CONTINUE_KEY || key === LAND_UP_TO_DATE_KEY || key === LIMIT_KEY) {
    if (value !== null && typeof value !== "boolean") throw new Error("Not one of its choices.");
    task(key, value);
  } else if (key === "review") {
    // on: a second agent reviews (the rounds set before, else one); off: none
    const was = Number(layer.tasks?.review_rounds ?? next.everywhere?.tasks?.review_rounds) || 0;
    task("review_rounds", value === null ? null : value ? Math.max(1, was) : 0);
  } else if (key === "merge") {
    if (value !== null && !(String(value) in MERGE_BACK)) throw new Error("Not one of its choices.");
    task("merge", value === null ? null : MERGE_BACK[value as LevelConfig["merge"]]);
  } else if (key === "proof") task("proof", value === null ? null : !!value);
  else if (key === "review_rounds" || key === "must_fix") {
    // fork #11: one of the row's own choices (core/settings.js ROUNDS, MUST_FIX), as the settings file keeps it
    if (value !== null && !(key === "must_fix" ? MUST_FIX : ROUNDS).some(([v]: any) => v === value)) throw new Error("Not one of its choices.");
    task(key, value);
  } else if (key === "ask_after") {
    // fork Needs you 6b: one of the row's own choices (web/shared/ask-after.ts), minutes; null: as Everything's
    if (value !== null && !isAskAfter(value)) throw new Error("Not one of its choices.");
    task("ask_after", value);
  } else if (key === PRESET_KEY) {
    // layer 17a: Apply ({id, apply: true}) sets this scope's preset and clears its own values for the preset's keys, so
    // the preset's show (the Assistant's answer: within one scope an explicit value wins, and Apply clears it); Undo
    // ({undo}) puts back what Apply cleared; null: Reset, back to the level below's
    const v = value as { id?: unknown; apply?: unknown; undo?: unknown } | null;
    if (v !== null && (typeof v !== "object" || Array.isArray(v))) throw new Error("Not one of its choices.");
    // review round 1: an older file whose spaces on this repo keep different task settings is written space by space
    // (spreadChange): a preset's Apply there couldn't be undone as one, so it waits for the repo's own settings
    if (split) throw new Error("The spaces on this repo keep different task settings, so a preset can't be applied to it as one. Set one of its task settings here first.");
    if (v?.undo && typeof v.undo === "object") {
      // only the keys a preset names, and the preset itself: an Undo can put back nothing else; and only while the
      // scope is still as Apply left it (its preset, each cleared key unset), so it never overwrites a newer change
      const { applied, ...was } = v.undo as Record<string, unknown>;
      const may = new Set(["preset", ...Object.keys(presetValues(presetOf(layer))).filter((k) => !PRESET_GATES.includes(k)).map((k) => k.slice(6))]);
      if (Object.keys(was).some((f) => !may.has(f))) throw new Error("Not one of its choices.");
      const t = layer.tasks ?? {};
      if (presetOf(layer) !== applied || Object.keys(was).some((f) => f !== "preset" && t[f] !== undefined && t[f] !== null)) {
        throw new Error("These settings changed after the preset was applied, so nothing was put back.");
      }
      for (const f of Object.keys(was)) task(f, was[f] ?? null);
    } else if (v === null) task("preset", null);
    else {
      const id = typeof v.id === "string" && presetOf({ tasks: { preset: v.id } });
      if (!id) throw new Error("Not one of its choices.");
      const t = layer.tasks ?? {};
      const undo: Record<string, unknown> = { applied: id, preset: t.preset ?? null };
      // an approval gate set here stays: any explicit value wins over a preset (review round 1)
      for (const k of Object.keys(presetValues(id)).filter((k) => !PRESET_GATES.includes(k))) {
        const f = k.slice(6);
        if (t[f] !== undefined) { undo[f] = t[f]; task(f, null); }
      }
      task("preset", id);
      back = { undo };
    }
  } else if (key === "decides") {
    // fork #551: Who decides, "person" or "assistant" as shepherdr-task reads it (who_decides.py); null: as Everything's
    if (value !== null && !DECIDES.some(([v]) => v === value)) throw new Error("Not one of its choices.");
    task("decides", value);
  } else if (key === "vision") {
    // fork #581: the project's vision file, a path inside the project as shepherdr-task checks it (vision.py); null: as
    // Everything's (Everything's own null: VISION.md)
    if (!pluginOn("vision")) throw new Error("Project vision is switched off in Settings › Plugins.");
    // false: off for this project, a repo's own value only (Everything's off is the plugin's switch)
    if (value === false && !repo) throw new Error("Turn Project vision off for everything in Settings › Plugins.");
    if (value !== null && value !== false && typeof value !== "string") throw new Error("Not a path.");
    const p = typeof value === "string" ? visionPathProblem(value) : null;
    if (p) throw new Error(p);
    task("vision", typeof value === "string" ? value.trim() : value);
  } else if (key === NOT_GREEN_KEY) {
    // fork #730: When review isn't fully green, "decides", "ask" or "merge" as shepherdr-task reads it (landing.py);
    // null: as Everything's (Everything's own null: Shepherdr decides)
    if (value !== null && !notGreenOf(value)) throw new Error("Not one of its choices.");
    task(NOT_GREEN_KEY, value);
  } else if (key === ASK_FIRST_KEY) {
    // fork #730: Ask me first for, a list of short phrases (a string is split at commas and lines); null: as
    // Everything's; [] here: none, over Everything's
    if (value !== null && typeof value !== "string" && !Array.isArray(value)) throw new Error("Not a list of phrases.");
    if (Array.isArray(value) && value.length > ITEMS_MAX) throw new Error(`At most ${ITEMS_MAX} of them.`);
    task(ASK_FIRST_KEY, value === null ? null : itemsOf(value));
  } else if (key === STARTS_WITHOUT_KEY) {
    // fork #1147: Task agents start without, a list of entries (a string is split at commas and lines); null: as
    // Everything's; [] here: nothing, over Everything's. A wrong entry says which.
    if (value !== null && typeof value !== "string" && !Array.isArray(value)) throw new Error("Not a list of entries.");
    task(STARTS_WITHOUT_KEY, value === null ? null : entriesOf(value));
  } else if (key === COMMAND_OUTPUT_KEY) {
    // fork #1147: Command output in context, one of its declared choices (0: Claude Code's own); null: as Everything's
    if (value !== null && commandOutputOf(value) === null) throw new Error("Not one of its choices.");
    task(COMMAND_OUTPUT_KEY, value);
  } else if (key === BAN_KEY) {
    // fork #730: Ban risk, "ask" or "decides" as shepherdr-task reads it (landing.py ban_risk); null: as Everything's
    // (Everything's own null: Ask me)
    if (value !== null && !banOf(value)) throw new Error("Not one of its choices.");
    task(BAN_KEY, value);
  } else if (key === "vision_changes") {
    // fork #616: Changes to the vision file, "accept" or "merge" as shepherdr-task reads it (vision_hold.py); null: as
    // Everything's (Everything's own null: Wait for my Accept)
    if (!pluginOn("vision")) throw new Error("Project vision is switched off in Settings › Plugins.");
    if (value !== null && !VISION_CHANGES.some(([v]) => v === value)) throw new Error("Not one of its choices.");
    task("vision_changes", value);
  } else if (key === MAIN_BREAKS_KEY) {
    // fork #730: When main breaks, "hold" or "off" as shepherdr-task reads it (main_breaks.py); null: as Everything's
    // (Everything's own null: Hold merges)
    if (value !== null && !MAIN_BREAKS.some(([v]) => v === value)) throw new Error("Not one of its choices.");
    task(MAIN_BREAKS_KEY, value);
  } else if (key === "alerts" && !repo) {
    // fork Needs you 3/6: Space alerts, On or Muted (null: as Everything's)
    if (value !== null && value !== "On" && value !== "Muted") throw new Error("Not one of its choices.");
    if (value === null) delete layer.alerts; else layer.alerts = value === "Muted" ? "muted" : "on";
  } else throw new Error("That setting can't be changed here.");
  if (split) {
    // dmalis/shepherdr#602: into each space on the folder, the first one's moved settings put back; no repo entry
    const after = structuredClone(next.repos[repoPlace!]);
    delete next.repos[repoPlace!];
    if (!Object.keys(next.repos).length) delete next.repos;
    Object.assign(next.spaces[from!], before);
    const wrote = spreadChange(next, there, before, after, REPO_SECTIONS, unshown);
    writeSettings(next, { allow: wrote.map((id) => `spaces/${id}`), expect });
    return back;
  }
  // the one place this change is in (settings-safe.ts wiped): that entry may go with its last row, nothing else
  const entry = all ? `everywhere/${m ? ROLE[m[1] as keyof typeof ROLE] : key === "alerts" ? "alerts" : "tasks"}`
    : repo ? `repos/${repo}` : `spaces/${place}`;
  // Reviewers writes Everything's reviewer list beside its rounds
  const also = all && key === REVIEWERS_KEY ? ["everywhere/reviewer"] : [];
  writeSettings(next, { allow: [entry, ...also, ...(repo && from ? [`spaces/${from}`] : [])], expect });
  return back;
}

/* ---------- the picker's lists ---------- */

export const BYPASS_ABOUT = "Never asks; its questions still come as cards. Claude Code still checks risky deletes, unless " +
  "CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS=1 is set where Shepherdr starts its agents: then that check is off too, " +
  "and Shepherdr's guard doesn't stop deletes. A guard against them (a hook of your own) is yours to add.";
const PERM_ABOUT: Record<string, Record<string, string>> = {
  claude: { manual: "Asks before edits and commands", default: "Asks before edits and commands", acceptEdits: "Edits files without asking", plan: "Plans first and changes nothing", auto: "Decides by itself what is safe to run",
    // dmalis/shepherdr#847: what it means now that it starts without Shepherdr's permission hook (launch.py ask_hooks)
    bypassPermissions: BYPASS_ABOUT },
  codex: { "read-only": "Reads, and asks before anything else", auto: "Can edit the workspace. Uses Shepherdr’s setting to ask when it needs more access.", approve: "Its own review allows safe steps, asks you about risky ones", full: "Runs outside the sandbox without asking. Matches danger-full-access with approvals off." },
};
const PERM_LABEL: Record<string, string> = { manual: "Default", bypassPermissions: "Bypass" };

/** A machine's agents and their models, from what each agent's own settings and catalog say there (`choices`: per CLI
 *  { kind, name, models, speeds, perms, permDefault }); `known`: the other agents herdr-core can run there. */
export function catalogOf(machine: string, choices: any[], installed: Record<string, boolean>, known: { key: string; name: string; installed?: boolean }[] = []): Catalog {
  const agents: CatalogAgent[] = choices.map((c) => {
    // a model's own service tiers
    const speeds = (m: any) => ["regular", ...(m.fast ? ["fast"] : []), ...(m.ultrafast ? ["ultrafast"] : [])];
    const efforts = [...new Set<string>((c.models ?? []).flatMap((m: any) => m.efforts ?? []))];
    return {
      id: c.kind, name: c.name, installed: installed[c.kind] !== false,
      ...(installed[c.kind] === false ? { why: "Not installed" } : {}),
      models: (c.models ?? []).map((m: any) => ({ id: m.id, name: m.label ?? m.name ?? m.id, speeds: speeds(m), ...(m.aliases ? { aliases: m.aliases } : {}), ...(m.efforts ? { efforts: m.efforts } : {}), ...(m.defaultEffort ? { defaultEffort: m.defaultEffort } : {}), ...(m.window ? { window: m.window } : {}) })),
      efforts,
      perms: (c.perms ?? []).map((p: any) => ({ id: p.id, label: PERM_LABEL[p.id] ?? p.label, about: PERM_ABOUT[c.kind]?.[p.id] ?? "" })),
      permDefault: c.permDefault,
      defaultModel: c.defaultModel ?? c.models?.[0]?.id,
    };
  });
  // the agents herdr-core can run that Shepherdr can't hold a chat with yet: listed, greyed, with why
  for (const k of known) if (!agents.some((a) => a.id === k.key)) agents.push({ id: k.key, name: k.name, installed: false, why: k.installed === false ? "Not installed" : "No chat yet", models: [], efforts: [], perms: [] });
  return { machine, agents };
}

/* ---------- the plans' use, and the warnings line ---------- */

const PLAN_NAMES: Record<string, string> = { claude: "Claude", codex: "Codex", elevenlabs: "ElevenLabs" };

export function plansOf(snap: Snapshot): Config["plans"] {
  const out: Config["plans"] = [];
  const m = snap.machines.find((x) => x.here) ?? snap.machines[0];
  for (const [cli, l] of Object.entries((m?.limits ?? {}) as Record<string, any>)) {
    if (l?.state !== "ok" || !Array.isArray(l.windows) || !l.windows.length) continue;
    out.push({ name: [PLAN_NAMES[cli] ?? cli, l.plan].filter(Boolean).join(" "), windows: l.windows.map((w: any) => ({ name: w.name, used: Math.round(Number(w.used) || 0), ...(w.resets ? { resets: /^reset/i.test(w.resets) ? w.resets : `Resets ${w.resets}` } : {}) })) });
  }
  return out;
}

/** A plan past 75%, a machine running low (disk or memory over 90%) or out of reach. */
export function warningsOf(snap: Snapshot, plans: Config["plans"], lists: NonNullable<Snapshot["warnings"]> = []): NonNullable<Snapshot["warnings"]> {
  const out: NonNullable<Snapshot["warnings"]> = [];
  for (const p of plans) {
    const w = [...p.windows].sort((a, b) => b.used - a.used)[0];
    if (w && w.used > 75) out.push({ id: `u:${p.name}:${w.name}`, kind: "usage", text: `You've used ${w.used}% of ${/week/i.test(w.name) ? "this week's" : "your"} ${p.name.split(" ")[0]} plan` });
  }
  const old = oldNamesLeft();
  if (old.length) out.push({ id: "rename", kind: "machine", text: `Old herdr- names are left on this computer (${old.length}): run shepherdr-task rename` });
  for (const m of snap.machines) {
    if (m.status === "off" && !m.connecting) { out.push({ id: `m:${m.machine}:down`, kind: "machine", text: `Can't reach ${m.name}${m.unreachableSince ? ` · last seen ${m.unreachableSince}` : ""}${m.linkWhy ? " · its link is broken: run shepherdr-task carry-over to link it again" : ""}` }); continue; }
    const hot = m.health?.meters.find((x) => /disk|memory/i.test(x.name) && x.pct > 90);
    if (hot) out.push({ id: `m:${m.machine}:${hot.name.toLowerCase()}`, kind: "machine", text: `${m.name}: ${/disk/i.test(hot.name) ? "disk" : "memory"} nearly full` });
  }
  out.push(...moreWarnings(snap.machines)); // dmalis/shepherdr#107: a restart waiting, an older version
  out.push(...settingsWarnings()); // dmalis/shepherdr#539: a machine too old to keep settings in step with
  out.push(...saveWarnings()); // dmalis/shepherdr#599: a record not saved or not confirmed on disk
  out.push(...lists); // dmalis/shepherdr#820: a task list that couldn't be read whole, by its name and why
  return out;
}

/* ---------- the snapshot's 3.2 facts ---------- */

/** a machine's home folder: this computer's own, another's /home/<user>, /Users/<user> or /root */
const atHome = (s: { folder?: string; machine?: string | null }) => (s.machine ? /^\/(home\/[^/]+|Users\/[^/]+|root)\/?$/.test(s.folder ?? "") : sameFolder(s.folder, WORK_HOME, HOME));

export interface Facts {
  spaces: any[];
  rows: any[];
  /** shared "spaces-chat": its archived list */
  archived: string[];
  /** the open cards by task chat: "permission" or "question" */
  asked: (chat: string) => "permission" | "question" | null;
  /** an agent's own report (OSC 7501): its state and kind */
  reportOf: (address: string | null) => { state?: string; kind?: string } | null;
  config: Config;
  /** this machine's own name */
  hostName?: string;
  /** each chat's and task's screen where its agent has one open or needs the person's hands (service/screens.ts) */
  screens?: Snapshot["screens"];
  /** the screen keys ("task:<id>") waiting for a Mac's one desktop */
  waiting?: string[];
  /** every schedule as shepherdr-task keeps it (its list's folder and machine with it) */
  schedules?: any[];
  /** dmalis/shepherdr#820: the task lists that couldn't be read whole (Model's listWarnings), for the warnings line */
  listWarnings?: NonNullable<Snapshot["warnings"]>;
  /** dmalis/shepherdr#848: the other channel's label when a space's project runs there (service/channel.ts) */
  elsewhere?: (p: Place) => string | undefined;
  /** dmalis/shepherdr#848: this Shepherdr's channel, when it isn't Stable */
  channel?: { name: string; label: string };
  /** dmalis/shepherdr#848 phase 2: Moving Stable up's gates, on Stable with Insiders beside it (service/channel.ts) */
  stableMoves?: { hours: number; hoursFrom: string; e2e: boolean; e2eFrom: string; card: boolean; cardFrom: string };
}

function taskPick(task: any, defaults: AgentPick): AgentPick {
  const agent = task.agent || defaults.agent;
  const same = agent === defaults.agent;
  const speed = typeof task.speed === "string" ? task.speed.trim().toLowerCase().replace(/[- ]/g, "") : "";
  return {
    agent,
    model: task.model ?? (same ? defaults.model : null),
    effort: task.effort ?? (same ? defaults.effort : null),
    fast: speed ? (speed === "ultrafast" ? "ultrafast" : speed === "fast" || speed === "on") : same && defaults.fast,
    perm: task.perm ?? task.permission ?? (same ? defaults.perm : null),
    // fork #219: its own Compact at (0: the CLI's own), else its space's (it goes along to the other CLI, as
    // shepherdr-task's worker_pick)
    ...(task.compact !== 0 && (compactOf(task.compact) ?? defaults.compact) ? { compact: compactOf(task.compact) ?? defaults.compact } : {}),
  };
}

const defaultsForTask = (config: Config, folder: string, machine: string | null) =>
  config.repos?.find((repo) => repo.folder === folder && (repo.machine ?? null) === machine)?.agents.Tasks ?? config.all.agents.Tasks;

/** Adds what 3.2 shows to the snapshot the model made: Everything, home and archived spaces, each task's facts. */
export function enrich(snap: Snapshot, f: Facts): Snapshot {
  const spaceOf = new Map(f.spaces.map((s) => [s.id, s]));
  const homes = new Set(f.spaces.filter(atHome).map((s) => s.id));
  const everything = everythingOf(f.spaces, WORK_HOME)?.id;
  const places: Place[] = snap.places.map((p) => {
    const s = spaceOf.get(p.id);
    const blocked = ["blocked", "stopped"].includes(s?.assistantStatus) || !!f.asked(p.chat);
    const elsewhere = f.elsewhere?.(p);
    return { ...p, ...(homes.has(p.id) ? { home: true, ...(p.unnamed || p.id === everything ? { name: "home" } : {}) } : {}), ...(f.archived.includes(p.id) ? { archived: true } : {}), ...(blocked ? { needs: true } : {}), ...(elsewhere ? { elsewhere } : {}) };
  });
  const rowOf = new Map(f.rows.map((r) => [r.machine ? `${r.machine}:${r.ref}` : r.ref, r]));
  const rowIn = (r: any, id: unknown) => f.rows.find((x) => x.folder === r.folder && (x.machine ?? null) === (r.machine ?? null) && String(x.id) === String(id));
  // the tasks it still waits for (a done one holds nothing up): the first by title, the rest counted ("+5"). One whose
  // prerequisites are all done names none of them ("One wait, one since": its Start dialog said it waited for a task
  // merged days before): afterDone says it can start now
  const waitsFor = (r: any, ids: unknown) => {
    const all = (Array.isArray(ids) ? ids : []).map((id) => rowIn(r, id)).filter(Boolean);
    return { all, open: all.filter((x: any) => x.section !== "done") };
  };
  // dmalis/shepherdr#602: a task's own project rows where an older settings file keeps them on its own space (read
  // once, only when a task has settings facts)
  let sf: any;
  const own = new Map<string, ReturnType<typeof spaceApplies>>();
  const spaceRows = (key: string, r: any) => {
    const k = `${key}|${r.space ?? ""}`;
    if (!own.has(k)) {
      sf ??= file();
      own.set(k, spaceApplies(sf, key, r.folder, r.machine ?? null, r.space, REPO_SECTIONS));
    }
    return own.get(k);
  };
  let needs = snap.needs;
  const tasks: Task[] = snap.tasks.map((t0) => {
    let t = t0;
    const r = rowOf.get(t.id);
    if (!r) return t;
    const x = r.x ?? {};
    const s = spaceOf.get(t.place);
    const chat = t.agent?.chat ?? `${t.id}/worker`;
    const card = f.asked(chat);
    const rep = f.reportOf(r.worker);
    // stuck on a step only a person can do, asked through its browser or desktop tools: Needs you · Needs your hands
    const hands = f.screens?.[`task:${t.id}`]?.hands;
    const handsOpen = hands && !hands.settled && !t.archived && (t.status === "work" || t.status === "need");
    if (handsOpen) {
      t = { ...t, status: "need" };
      if (!needs.some((n) => n.task === t.id && !n.assistantFirst && !n.question?.queued)) {
        needs = [...needs.filter((n) => n.task !== t.id || !n.assistantFirst),
          { id: "hands", hands: true, chat, task: t.id, place: t.place, at: t.needsAt ?? t.at ?? 0, text: hands.what }];
      }
    }
    const blocked = t.status !== "need" ? undefined : handsOpen ? "auth" : card ?? (rep?.kind === "auth" ? "auth" : rep?.kind === "permission" || rep?.kind === "question" ? rep.kind : rep?.state === "blocked" ? "prompt" : undefined);
    const stopped = x.stopped_by && t.status !== "done" && t.status !== "work" ? { by: x.stopped_by as "you" | "error" | "limit", ...(x.stopped_why ? { why: String(x.stopped_why).slice(0, 200) } : {}), ...(Number(x.stopped_at) > 0 ? { at: Number(x.stopped_at) } : {}), ...(Array.isArray(x.stopped_kept) && x.stopped_kept.length ? { kept: x.stopped_kept.map(String) } : {}) } : undefined;
    // and another folder's or machine's (dmalis/shepherdr#54), so its row and Start dialog name what it waits for
    // (service/model.ts passes only the ones not done or gone)
    const ext = Array.isArray(x.after_ext) ? x.after_ext.filter((e: any) => e?.title) : [];
    const here = waitsFor(r, x.after);
    const waits = [...here.open, ...ext];
    const after = waits[0]?.title as string | undefined;
    const afterDone = !after && here.all.length + ext.length > 0;
    const defaults = defaultsForTask(f.config, r.folder, r.machine ?? null);
    const repo602 = repoKey(r.machine ?? null, r.folder), rows602 = x.settings ? spaceRows(repo602, r) : undefined;
    return {
      ...t,
      plannedAgent: taskPick(x.pick ?? {}, defaults),
      // dmalis/shepherdr#602: what explains its settings, by the folder it works in on its machine (whichever space asked)
      settings: { repo: repo602, ...(x.settings ?? {}), ...(rows602 ? { applies: rows602 } : {}) },
      // on its own branch or worktree (also one set to, not started yet), changed in the folder itself, or not a repo
      repo: r.branch || r.pr || (r.worktree && r.worktree !== r.folder) || (x.mode === "worktree" && s?.git) ? "branch" : s?.git ? "folder" : undefined,
      ...(stopped ? { stopped, status: "need" as const } : {}),
      ...(blocked ? { blocked } : {}),
      ...(x.merged ? { merged: true } : {}),
      ...(x.quiet === "nothing" || x.quiet === "told" ? { quiet: x.quiet } : {}),
      ...(x.told && x.quiet === "told" ? { doneNote: `told you in ${t.place === everything ? "Everything" : `#${places.find((p) => p.id === t.place)?.name ?? "its space"}`}` } : {}),
      ...(x.automation ? { schedule: String(x.automation) } : {}),
      ...(t.status === "need" || t.status === "ready" || stopped ? { needsAt: x.attention_at ?? r.ready_at ?? r.started ?? undefined } : {}),
      // fork "Needs you 6a": its open inferred wait, kept where it happens (service/wait-record.ts)
      ...waitOf(x, r.needs, t.status === "need" || !!stopped, r.ref),
      // dmalis/shepherdr#592: its worker's typed ask while it waits on its answer, for the question tray
      ...((a) => (a ? { typedAsk: a } : {}))(typedAskOf(x.ask, !t.archived && (t.status === "need" || t.status === "work"))),
      // #883's follow-up: its landing decision as saved, unless archived: a landing card whose question is still up
      // shows it with its Retry
      ...((l) => (l && !t.archived ? { landed: l } : {}))(landedOf(x.landed)),
      ...(t.status === "done" && r.ready_at ? { needsAtWas: r.ready_at } : {}),
      ...(x.merge_failed ? { mergeFailed: String(x.merge_failed).slice(0, 200) } : {}),
      // dmalis/shepherdr#581: the vision it started with, only when one was used and the plugin is on; #643: who set its
      // path then (take writes none for Herdr's default)
      ...(x.vision?.state === "used" && typeof x.vision.path === "string" && pluginOn("vision") ? { vision: { path: x.vision.path.slice(0, 300), ...(typeof x.vision.at === "number" ? { at: x.vision.at } : {}),
        by: typeof x.vision.by === "string" ? x.vision.by.slice(0, 20) : null } } : {}),
      // dmalis/shepherdr#576: an earlier merge queue entry may still be active (its own card, beside any problem)
      ...(x.queue_unsure ? { queueUnsure: true } : {}),
      // dmalis/shepherdr#730: its merge waits for its base branch on GitHub (red, unchecked): its own card, with the run
      ...((b) => (b && t.status !== "done" && !t.archived ? { baseWait: b, ...(x.unqueue_failed ? { unqueueFailed: true } : {}) } : {}))(baseWaitOf(x.base_wait)),
      // and one merged while its base held, only on the person's own Accept: said on its card
      ...((r) => (r && x.merged ? { redMerge: r } : {}))(redMergeOf(x.red_merge)),
      // dmalis/shepherdr#706: why a queued task can't start by itself (archived, held up), for its row
      ...(x.queue_held ? { queueHeld: String(x.queue_held).slice(0, 300) } : {}),
      // nothing to merge, closed by its Merge setting at ready, or why a Ready one waits for the person (shepherdr_task/waits.py)
      ...(x.nothing_to_merge ? { nothingToMerge: true, ...(Array.isArray(x.left_files) && x.left_files.length ? { leftFiles: x.left_files.slice(0, 20).map(String) } : {}) } : {}),
      ...(x.closed_alone && t.status === "done" ? { closedAlone: true } : {}),
      ...(x.waits_why && t.status === "ready" ? { waitsWhy: String(x.waits_why).slice(0, 200) } : {}),
      // dmalis/shepherdr#616: the pair a vision hold is for, shown on its card and sent with its Accept
      ...((p) => (p && t.status === "ready" && x.waits_why ? { visionHeld: p } : {}))(visionPairOf(x.vision_held)),
      // dmalis/shepherdr#882: the one approval record its card's words name and its Accept sends back (Ready, On hold)
      ...((c) => (c ? { card: c } : {}))(cardOf(x.landing_card)),
      // dmalis/shepherdr#48: what came after its merge, offered as a follow-up; Working with its agent idle
      ...((am) => (am && t.status === "done" ? { afterMerge: am } : {}))(afterMergeOf(x.after_merge, t.id)),
      ...(x.idle && t.status === "work" ? { agentIdle: true, ...(x.idle === "none" ? { agentGone: true } : {}) } : {}),
      // a Ready task waiting on its pull request's checks: their state, for its row, header and checks card (dmalis/shepherdr#42)
      ...(x.checks_wait && t.status === "work" ? { checksWait: x.checks_wait } : {}),
      // Tasks grouped by who's up: its merge waits behind another task in its landing line (core landsAfterAnother)
      ...(x.land_after && t.status === "work" ? { landsAfter: true as const } : {}),
      ...(after ? { afterTitle: after, ...(waits.length > 1 ? { afterMore: waits.length - 1 } : {}) } : afterDone && (t.status === "todo" || t.status === "queued") ? { afterDone: true } : {}),
      // layer 3d (its switch start-intent): added for later, by whom (null: an older task's, unknown)
      ...(t.status === "todo" && !t.started && pluginOn("start-intent") ? { addedBy: x.added_by ?? null } : {}),
      ...(f.waiting?.includes(`task:${t.id}`) ? { waitsDesktop: true } : {}),
    };
  });
  const automations = f.schedules ? schedulesOf(f.schedules, f.spaces, everything,
    (ref, machine) => snap.tasks.find((t) => t.id === (machine ? `${machine}:${ref}` : ref)),
    (folder, machine) => defaultsForTask(f.config, folder, machine), f.archived) : {};
  const plans = f.config.plans;
  // a machine is named by its own name, this one too (never "This computer": the app is opened from other devices)
  const machines = snap.machines.map((m) => (m.here && (m.name === "This computer" || !m.name) ? { ...m, name: f.hostName || m.machine } : m));
  return { ...snap, machines, places, tasks, needs, automations, ...(f.screens && Object.keys(f.screens).length ? { screens: f.screens } : {}), ...(everything ? { everything } : {}), config: f.config, warnings: warningsOf(snap, plans, f.listWarnings), off: offPlugins(), ...(f.channel ? { channel: f.channel } : {}), ...(f.stableMoves ? { stableMoves: f.stableMoves } : {}) };
}

/* ---------- schedules ---------- */

const EVENT_WORDS: Record<string, string> = { added: "a task is added", ready: "a task is ready", failed: "a task fails", "needs-you": "a task needs you", merged: "a task is merged", stalled: "a task stalls", done: "a task is done", "checks-fail": "checks fail" };
/** shepherdr-task's after_merge (dmalis/shepherdr#48) as the web reads it; its follow-up's id on the same machine as it */
export function afterMergeOf(v: any, id: string): import("../web/shared/types.ts").AfterMerge | null {
  if (!v || typeof v !== "object" || !(Number(v.n) > 0)) return null;
  const machine = id.includes(":") ? id.slice(0, id.lastIndexOf(":") + 1) : "";
  const f = v.follow_up && typeof v.follow_up === "object" && v.follow_up.ref ? v.follow_up : null;
  return {
    count: Number(v.n),
    commits: (Array.isArray(v.commits) ? v.commits : []).slice(0, 20).map((c: any) => String(c?.s ?? "").slice(0, 200)).filter(Boolean),
    onMain: !!v.on_main,
    ...(f ? { followUp: { id: machine + String(f.ref), title: String(f.title ?? "").slice(0, 120), ...(f.picked === false ? { byHand: true } : {}) } } : {}),
  };
}

const cap = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
const clock = (d: Date) => `${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}`;

/** when a schedule runs, in words: "Once · Fri 27 Nov 9:00", "Mondays 9:00", "When a task is merged" */
export function whenWords(a: any): string {
  const parts: string[] = [];
  const e = a.every;
  if (e?.kind === "once" && e.at) {
    const d = new Date(String(e.at).replace(" ", "T"));
    parts.push(Number.isNaN(d.getTime()) ? `Once · ${e.at}` : `Once · ${d.toLocaleDateString("en", { weekday: "short" })} ${d.getDate()} ${d.toLocaleDateString("en", { month: "short" })} ${clock(d)}`);
  } else if (e?.text) parts.push(cap(String(e.text).trim()));
  const events = (Array.isArray(a.on) ? a.on : []).map((x: string) => EVENT_WORDS[x] ?? x);
  if (events.length) parts.push(`When ${events.join(" or ")}`);
  return parts.join(", ") || (typeof a.when === "string" ? a.when : "");
}

/** "in 12 min", "in 9h", "tomorrow 7:30", "in 7 days" */
export function nextWords(at: number | null | undefined, now = Date.now()): string {
  if (!at || at <= now) return "";
  const min = Math.round((at - now) / 60000);
  if (min < 60) return `in ${Math.max(1, min)} min`;
  const d = new Date(at), today = new Date(now);
  const days = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime() - new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime()) / 86400000);
  if (days === 1) return `tomorrow ${clock(d)}`;
  if (days > 1) return `in ${days} days`;
  return `in ${Math.round(min / 60)}h`;
}

const ENDED: Record<string, string> = { nothing: "nothing to do", told: "told you", merged: "merged", done: "done", ready: "ready for review", working: "working", queued: "waiting to start", error: "did not start", removed: "its task was removed" };

/** when it last ran and how that run ended: "today 9:00 · nothing to do" */
export function lastWords(a: any, now = Date.now()): string {
  const run = (Array.isArray(a.runs) ? a.runs : []).reduce((m: any, r: any) => (!m || (r?.at ?? 0) > m.at ? r : m), null);
  const at = run?.at ?? a.last_run;
  if (!at) return "";
  const d = new Date(at), days = Math.round((new Date(now).setHours(0, 0, 0, 0) - new Date(at).setHours(0, 0, 0, 0)) / 86400000);
  const day = days === 0 ? "today" : days === 1 ? "yesterday" : days < 7 ? d.toLocaleDateString("en", { weekday: "long" }) : `${d.getDate()} ${d.toLocaleDateString("en", { month: "short" })}`;
  // dmalis/shepherdr#229: a run its check settled started no task
  const how = run?.error ? "did not start" : run?.check_failed ? "its check failed" : run?.nothing === "check" ? "checked, nothing to do" : ENDED[run?.ended] ?? "";
  return `${day} ${clock(d)}${how ? ` · ${how}` : ""}`;
}

const CHECKED = ["nothing", "started", "queued", "not-started", "refused", "failed"];
/** dmalis/shepherdr#350: a schedule's latest settled check, from its own record (last_check). An older list without one:
 *  failed while it keeps check_failing (until a check works), at its newest trace; its check's error when no run but a
 *  Run now came after it (a first failure starts its run anyway), else its newest
 *  run but a Run now (which goes around the check) when that run is a check's own record. None without a check, or
 *  when the list can't say (that run started a task, or Triage held it). */
export function lastCheckOf(a: any): import("../web/shared/types.ts").LastCheck | undefined {
  if (!a?.check) return undefined;
  const said = (x: any) => (typeof x === "string" && x.trim() ? { said: x.trim().slice(0, 200) } : {});
  const c = a.last_check;
  if (c && typeof c === "object" && Number(c.at) > 0 && CHECKED.includes(c.result)) return { at: Number(c.at), result: c.result, ...said(c.said) };
  const run = (Array.isArray(a.runs) ? a.runs : []).filter((r: any) => Number(r?.at) > 0 && r.why !== "run now")
    .reduce((m: any, r: any) => (!m || Number(r.at) > Number(m.at) ? r : m), null);
  const err = a.last_error?.kind === "check" && Number(a.last_error.at) > 0 ? a.last_error : null;
  // check_failing: a check failed and none has worked since (one that works ends it), a Run now after it or not
  const failing = a.check_failing && Number(a.check_failing.since) > 0 ? a.check_failing : null;
  if (failing) {
    // this outage's traces only: its retries' records and its error, none from an earlier one
    const since = Number(failing.since);
    const trace = (Array.isArray(a.runs) ? a.runs : []).filter((r: any) => r?.check_failed && Number(r.at) >= since)
      .reduce((m: any, r: any) => (!m || Number(r.at) > Number(m.at) ? r : m), null);
    const ownErr = err && Number(err.at) >= since ? err : null;
    const at = Math.max(since, ownErr ? Number(err.at) : 0, trace ? Number(trace.at) : 0);
    // a newer run that started no task and isn't a failure (Triage held it) says nothing of its check: none
    if (run && Number(run.at) > at && !run.task && !run.check_failed) return undefined;
    const text = trace && (!ownErr || Number(trace.at) >= Number(err.at)) ? trace.check_failed
      : ownErr ? String(err.message ?? "").replace(/^Its check failed( since [\d:]+)?: /, "") : failing.message;
    return { at, result: "failed", ...said(text) };
  }
  if (err && (!run || Number(err.at) >= Number(run.at)))
    return { at: Number(err.at), result: "failed", ...said(String(err.message ?? "").replace(/^Its check failed( since [\d:]+)?: /, "")) };
  if (run?.nothing === "check") return { at: Number(run.at), result: "nothing", ...said(run.said) };
  if (run?.check_failed) return { at: Number(run.at), result: "failed", ...said(run.check_failed) };
  return undefined;
}

/** a schedule's id for the app: its machine, its list's folder and its own id there */
export const scheduleId = (a: any) => `${a.machine ?? ""}|${a.folder}|${a.id}`;
export function scheduleOf(id: string): { machine: string | null; folder: string; id: string } | null {
  const [machine, folder, own] = String(id).split("|");
  return folder?.startsWith("/") && own && /^[\w.-]{1,60}$/.test(own) && (!machine || /^[\w.-]{1,80}$/.test(machine)) ? { machine: machine || null, folder, id: own } : null;
}

/** The agent settings each run copies into its task, using the same keys as auto edit --set. */
export function scheduleAgentArgs(value: any): string[] {
  if (!["claude", "codex"].includes(value?.agent) || [value.model, value.effort, value.perm].some((x) => x != null && (typeof x !== "string" || !/^[\w.\[\]:/-]{1,80}$/.test(x)))) throw new Error("Pick a valid agent, model, effort and permissions.");
  const speed = value.fast === "ultrafast" && value.agent === "codex" ? "ultrafast" : value.fast === true ? "fast" : "regular";
  // fork #219: its Compact at too (0: the CLI's own, the picker's Default)
  if (value.compact != null && !compactOf(value.compact)) throw new Error("Compact at takes a size of 100k tokens or more.");
  return Object.entries({ agent: value.agent, model: value.model ?? "", effort: value.effort ?? "", speed, permission: value.perm ?? "", compact: compactOf(value.compact) ?? 0 })
    .flatMap(([key, v]) => ["--set", `${key}=${v}`]);
}

/** Every schedule under its space: the one it was made for, else the one in its list's folder, else Everything. */
export function schedulesOf(list: any[], spaces: any[], everything: string | undefined, taskOf: (ref: string, machine: string | null) => Task | undefined,
  defaults?: (folder: string, machine: string | null) => AgentPick, archived: string[] = []): Record<string, Automation[]> {
  const out: Record<string, Automation[]> = {};
  for (const a of list) {
    const machine = a.machine ?? null;
    const named = a.space ? spaces.find((s) => (s.machine ?? null) === machine && String(s.id).split("/").pop() === String(a.space).split("/").pop()) : null;
    const s = named ?? spaces.find((x) => (x.machine ?? null) === machine && x.folder === a.folder);
    const place = s?.id ?? everything ?? "";
    const once = a.every?.kind === "once";
    const lastCheck = lastCheckOf(a);
    const runs =(Array.isArray(a.runs) ? a.runs : []).map((r: any) => ({ at: Number(r.at) || 0, ...(r.task ? { task: machine ? `${machine}:${r.task}` : String(r.task) } : {}), ...(r.error ? { error: String(r.error).slice(0, 200) } : {}),
      ...(r.nothing === "check" ? { checked: true } : {}), ...(r.check_failed ? { checkFailed: String(r.check_failed).slice(0, 200) } : {}),
      ...(r.nothing === "lifted" ? { lifted: String(r.said ?? "").slice(0, 300) } : {}) }));  // dmalis/shepherdr#1119: its space's stop lifted by itself
    const overrides = a.set ?? {};
    const base = defaults?.(a.folder, machine);
    const agent = a.agent && typeof a.agent === "object" && a.agent.agent ? a.agent
      : base || typeof (overrides.agent ?? a.agent) === "string"
        ? taskPick({ ...overrides, agent: overrides.agent ?? a.agent }, base ?? { agent: "" }) : undefined;
    (out[place] ??= []).push({
      id: scheduleId(a), place, name: String(a.title ?? a.id), when: whenWords(a), what: String(a.prompt ?? ""), on: !a.paused && !a.space_paused, next: [],
      ...(a.next_run && !a.paused ? { nextAt: a.next_run, nextWords: nextWords(a.next_run) } : {}),
      ...(lastWords(a) ? { last: lastWords(a) } : {}), ...(once ? { once: true } : {}), ...(runs.length ? { runs } : {}), ...(agent ? { agent } : {}),
      ...(a.last_error ? { error: String(a.last_error.message ?? "") } : {}), machine,
      ...(a.check ? { checks: true } : {}), ...(lastCheck ? { lastCheck } : {}), ...providerStopOf(a),
      // dmalis/shepherdr#1098: who paused it and since when; a space it was stopped with that is open here now
      ...pauseOf(a, Boolean(named) && !archived.includes(named.id)),
    });
    void taskOf;
  }
  return out;
}

const STOP_AGENTS: Record<string, string> = { claude: "Claude Code", codex: "Codex" };

/** dmalis/shepherdr#754: a provider's stop of its runs (provider_stop.py), kept until the person's Resume; an older
 *  list's marker alone (paused, last error of kind provider) counts too. */
/** dmalis/shepherdr#1098: why a schedule doesn't fire on its own, in schedule_pause.cause's order (the one rule; this
 *  reads the same record fields): its provider's stop, the recovery hold, Triage's pause, its own pause (you, an agent,
 *  else cause unknown), then its space's. spaceOpen: the space it was stopped with is live and not archived here. */
export function pauseOf(a: any, spaceOpen = false): { pause?: SchedulePause } {
  const ms = (x: unknown) => (typeof x === "number" && x > 0 ? x : undefined);
  const p = a.provider_stop && typeof a.provider_stop === "object" ? a.provider_stop : null;
  if (p || (a.paused && a.last_error?.kind === "provider")) {
    const by = p ? (p.last_by ?? p.by) : null;
    const limit = by === "limit" || (by == null && /Out of allowance/.test(String((p ? p.why : a.last_error?.message) ?? "")));
    const still = p?.still && typeof p.still === "object" ? { ...(p.still.title ? { title: String(p.still.title).slice(0, 120) } : {}), ...(ms(p.still.at) ? { at: p.still.at } : {}) } : undefined;
    return { pause: { by: limit ? "limit" : "provider", ...(ms(p ? p.at : a.last_error.at) ? { at: p ? p.at : a.last_error.at } : {}),
      ...(limit && ms(p?.reset) ? { reset: p.reset } : {}), ...(limit && still ? { still } : {}) } };
  }
  if (a.paused && a.recovery_paused) return { pause: { by: "recovery" } };
  if (a.paused) {
    const tri = a.triage?.paused_by;
    if (tri === "level" || tri === "quota") return { pause: { by: "triage", triage: tri } };
    const own = a.paused_by && typeof a.paused_by === "object" ? a.paused_by : {};
    if (own.by === "you" || own.by === "agent") return { pause: { by: own.by, ...(ms(own.at) ? { at: own.at } : {}) } };
    return { pause: { by: "unknown" } };
  }
  if (a.space_paused) return { pause: { by: "space", ...(ms(a.space_pause_at) ? { at: a.space_pause_at } : {}), ...(spaceOpen ? { spaceOpen: true } : {}),
    ...(a.space_pause_by === "hand" ? { hand: true } : {}) } };  // dmalis/shepherdr#1119: only a hand stop never lifts by itself
  return {};
}

function providerStopOf(a: any): { stop?: NonNullable<Automation["stop"]> } {
  const p = a.provider_stop && typeof a.provider_stop === "object" ? a.provider_stop : null;
  if (!p && !(a.paused && a.last_error?.kind === "provider")) return {};
  const at = Number(p ? p.at : a.last_error.at) || 0, key = p?.agent ? String(p.agent) : "";
  return { stop: { at, limit: p?.by === "limit", ...(key ? { agent: STOP_AGENTS[key] ?? key } : {}), ...(p?.why ? { why: String(p.why).slice(0, 200) } : {}) } };
}
