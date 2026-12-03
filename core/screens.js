// Shared core: the source is core/screens.js; bin/sync-shared copies it into mods/chat/core/. Edit it here.
// A CLI's own startup screens and in-session dialogs, shown as cards that open its terminal.
// No hook reports these, so the screen is read: two matching reads a poll apart put a card up, and the card opens the
// terminal for the person to answer there (Shepherdr never presses keys in an agent's screens). A screen with
// nothing to choose makes no card (it may be a slow start), unless a card came before and this one holds a link (a
// sign-in). After startup, only a reported question or a visible active dialog makes a card.
// A card: { id, addr, cli, words, choices: [{ label, description? }], at (the cursor's choice), all (screenText),
// seen (sameScreen), state: "open" | "answered" | "closed", how, opened, changed }.

// ---- reading a screen ------------------------------------------------------------------------

const MARKER = /^(\s*[❯›▶►➤→>]\s+)(.*)$/u;
const TICK = /^[✔✓]\s+/u;
const NUMBER = /^\d{1,2}[.)]\s+/;
const ENTER = /press (?:enter|return)|(?:enter|return) to continue/i;
const MOST_WORDS = 8;
// A frame of the usual Braille spinner or Claude Code's, starting a line, in a box or not.
const SPINNER = /^([\s│┃]*)[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏✢✳✶✻✽](?=\s|$)/u;

// Box sides turn to spaces, so columns stay where the CLI drew them.
const cleaned = (text) => String(text ?? "").split("\n").map((line) => line.replace(/[│┃]/g, " ").trimEnd());
const indent = (line) => line.length - line.trimStart().length;
// Words, not a logo, a rule or a spinner.
const wordy = (line) => { const text = line.replace(/\s/g, ""); return text.length > 2 && [...text.matchAll(/\p{L}/gu)].length * 2 > text.length; };

function optionAt(line, index, numbered, column) {
  const mark = line.match(MARKER), text = mark ? mark[2] : line.trimStart(), tick = text.match(TICK)?.[0] ?? "";
  const label = text.slice(tick.length), at = (mark ? mark[1].length : indent(line)) + tick.length;
  if (at !== column || numbered !== NUMBER.test(label)) return undefined;
  return { line: index, column: at, label: label.replace(NUMBER, "").replace(/\s{2,}/g, " · ") };
}

function menuAt(lines, line) {
  const mark = lines[line].match(MARKER);
  if (!mark) return undefined;
  const tick = mark[2].match(TICK)?.[0] ?? "", numbered = NUMBER.test(mark[2].slice(tick.length)), column = mark[1].length + tick.length;
  // Numbered menus may space their choices out; a plain one ends at its first blank line.
  const walk = (step) => {
    let end = line;
    for (let at = line + step, blanks = 0; at >= 0 && at < lines.length; at += step) {
      if (!lines[at]) { if (!numbered || ++blanks > 1) break; continue; }
      blanks = 0;
      if (optionAt(lines[at], at, numbered, column)) end = at;
      else if (indent(lines[at]) <= column) break;
      else if (step > 0) end = at;
    }
    return end;
  };
  const top = walk(-1), bottom = walk(1), options = [];
  for (let at = top; at <= bottom; at++) {
    const option = optionAt(lines[at], at, numbered, column);
    if (option) options.push({ label: option.label, line: at });
    else if (lines[at] && options.length) options[options.length - 1].description = [options[options.length - 1].description, lines[at].trim()].filter(Boolean).join(" ");
  }
  return options.length > 1 ? { top, options, current: options.findIndex((o) => o.line === line) } : undefined;
}

// The words just above: back to a logo or rule, or a wide gap.
function wordsAbove(lines, end, most) {
  const words = [];
  for (let at = end - 1, blanks = 0; at >= 0 && words.filter(Boolean).length < most; at--) {
    if (!lines[at]) { if (++blanks > 1 && words.length) break; continue; }
    if (!wordy(lines[at])) { if (words.length) break; blanks = 0; continue; }
    if (blanks && words.length) words.unshift("");
    blanks = 0;
    words.unshift(lines[at].trim());
  }
  return words.join("\n").trim();
}

// A link wrapped at the screen's edge, whole, whatever else keeps it from the words.
function links(lines, width, words) {
  const found = lines.flatMap((line, at) => {
    if (!/https?:\/\//.test(line)) return [];
    let link = line.slice(line.search(/https?:\/\//)), end = at;
    while (lines[end].length >= width && lines[end + 1]) link += lines[++end];
    return [link.split(/\s/)[0]];
  });
  return [...new Set(found)].filter((link) => !words.includes(link));
}
const withLinks = (words, lines, width) => [words, ...links(lines, width, words)].filter(Boolean).join("\n\n");

// The menu lowest on the screen, for it is the one in play: a line with the CLI's cursor mark and at least one
// sibling beside it.
function cursorLine(lines) {
  for (let i = lines.length - 1; i >= 0; i--) if (menuAt(lines, i)) return i;
  return -1;
}

// { words, choices: [{ label, description? }] in screen order, at: the cursor's choice }.
export function readScreen(text, width = Infinity) {
  const lines = cleaned(text), line = cursorLine(lines);
  if (line >= 0) {
    const menu = menuAt(lines, line);
    return { words: withLinks(wordsAbove(lines, menu.top, MOST_WORDS), lines.slice(0, menu.top), width),
      choices: menu.options.map(({ label, description }) => ({ label, ...(description ? { description } : {}) })), at: menu.current };
  }
  let enter = -1;
  for (let i = lines.length - 1; i >= 0; i--) if (ENTER.test(lines[i])) { enter = i; break; }
  return { words: withLinks(wordsAbove(lines, enter >= 0 ? enter : lines.length, MOST_WORDS), lines, width), choices: enter >= 0 ? [{ label: "Continue" }] : [], at: 0 };
}

// Letters only, so a screen with a timer on it still settles enough to show.
export const sameScreen = (text) => cleaned(text).join(" ").replace(/[^\p{L}]+/gu, " ").trim();
// The screen as it is, all but what moves with no one touching the words: the menu's cursor and a spinner's frame. A
// press needs this to match what the card was drawn from.
export function screenText(text) {
  const lines = String(text ?? "").split("\n"), plain = cleaned(text), cursor = cursorLine(plain);
  if (cursor >= 0) { const mark = plain[cursor].search(/\S/); lines[cursor] = `${lines[cursor].slice(0, mark)} ${lines[cursor].slice(mark + 1)}`; }
  return lines.map((line) => line.replace(SPINNER, "$1 ").trimEnd()).join("\n");
}

// ---- watching agents that are starting ---------------------------------------------------------

const FIRST_LOOK = 6000;  // an agent this young may just be slow
const RETRY = 10000;      // a pressed choice has this long to leave the screen before it's asked again
export const KEEP = 6;    // closed cards kept per agent (their quiet lines)
export const CLI = { claude: "Claude Code", codex: "Codex" };

// Which CLI a terminal runs: { claude | codex } from its report or its program, else null.
export function cliOf(k) {
  const a = String(k?.status?.app ?? k?.agent ?? k?.foreground?.name ?? "");
  return /^claude/.test(a) ? "claude" : /^codex/.test(a) ? "codex" : null;
}

// Still before its session: live, no status reported, no turn taken. (hc ls's `status` is the report's state word,
// or null.)
export function starting(k) {
  const st = typeof k?.status === "string" ? k.status : k?.status?.state ?? null;
  return Boolean(k) && k.state === "live" && !st && !(k.turn > 0) && Boolean(cliOf(k));
}

export function mayHaveDialog(k) {
  return k?.state === "live" && !!cliOf(k) && !starting(k);
}

const DIALOG_FOOTER = /^(?:(?:enter|press enter|esc|escape|tab)\b|[↑↓]).*\b(?:confirm|select|cancel|deny|continue|close|dismiss|skip|submit|choose|navigate)\b/i;
const BASH_CONFIRM = /can(?:not|'t|’t) (?:safely parse|parse .* safely)/i;

function dialogScreen(text, k) {
  const lines = cleaned(text).slice(-40);
  const line = cursorLine(lines);
  if (line >= 0) {
    const menu = menuAt(lines, line);
    const end = menu.options.at(-1).line + 1;
    const after = lines.slice(end).map((l) => l.trim()).filter(Boolean);
    const before = wordsAbove(lines, menu.top, MOST_WORDS);
    // A menu in scrollback does not count once the normal input prompt is visible below it.
    // A known menu of an agent's own that draws no key line until a key is pressed (agentMenuOf: the Auto mode opt-in,
    // dmalis/shepherdr#925) is open while it ends the screen.
    const known = !after.some((l) => /^[❯›>](?:\s|$)/.test(l)) && !!agentMenuOf(lines.join("\n"));
    if ((after.length <= 3 && after.some((l) => DIALOG_FOOTER.test(l)) && !after.some((l) => /^[❯›>](?:\s|$)/.test(l))) ||
        (!after.length && BASH_CONFIRM.test(before)) || known) {
      return lines.slice(Math.max(0, menu.top - MOST_WORDS), end).join("\n");
    }
  }
  const last = lines.findLastIndex((l) => l.trim());
  if (/^press (?:enter|return) to continue[.!]?$/i.test(lines[last]?.trim() ?? ""))
    return lines.slice(Math.max(0, last - MOST_WORDS), last + 1).join("\n");
  const st = k.status;
  if (st?.state === "blocked" && ["permission", "question", "prompt"].includes(st.kind)) return "";
  return null;
}

// An agent's own dialog, menu or prompt is open on this screen (hc read's text), whatever its status says: a message
// typed now would land in it (hc send's Enter picks its highlighted choice), so every send waits while it is open
// (core/send.js sendTyped). Only read: nothing is pressed.
export const dialogOpen = (text) => dialogScreen(String(text ?? ""), {}) !== null;

// The words a start screen's card says: its title, how a press went, how it closed.
export const SCREEN = {
  title: (cli) => `${cli} is waiting on its screen`,
  dialog: (cli) => `${cli} is waiting for an answer`,
  answered: (label) => `Answered: ${label}`,
  inTerminal: "Answered in the terminal",
  stopped: "The agent stopped",
  changed: "The screen changed",
  gone: "This screen is no longer waiting.",
  changedNothing: "That screen has changed, so nothing was pressed.",
  failed: "It didn't go through.",
  ended: (cli, how, dialog = false) => `${cli}'s ${dialog ? "dialog" : "start screen"} · ${how}`,
};

// A CLI's folder-trust screen (#1441): Claude Code's "Quick safety check" / "Do you trust the files in this folder?" (its
// Enter on the wrong choice exits), Codex's "Do you trust the contents of this directory?". The person's choice every
// time: { yes, no } (the screen's own choice for each, wherever its cursor is) and the folder it names, else null.
// dmalis/shepherdr#62: also Claude Code's --add-dir one (a reviewer's: "Is this a directory you created or one you trust?",
// "Yes, add it"), and Codex 0.172's ("Trust this folder?", "Trust and continue" / "Quit"), its words read across wrapped lines.
const TRUST_WORDS = /Quick safety check|Do you trust the files in this folder|trust this folder|Do you trust the contents of this directory|allow Codex to work in this folder|Is this a directory you created or one you trust/i;
export function trustOf(card) {
  if (!card || !TRUST_WORDS.test(`${card.all ?? ""}\n${card.words ?? ""}`.replace(/\s+/g, " "))) return null;
  const labels = (card.choices ?? []).map((c) => String(c.label ?? ""));
  const yes = labels.findIndex((l) => /^(yes|trust)\b/i.test(l)), no = labels.findIndex((l) => /^(no|quit|exit|back to)\b/i.test(l));
  if (yes < 0 || no < 0) return null;
  const folder = cleaned(card.all).map((l) => l.trim()).find((l) => /^(\/|~\/|~$|[A-Z]:\\)\S*$/.test(l)) ?? null;
  return { yes, no, folder };
}
// The trust card's words: plain, the same on the web card, the phone and the watch.
export const TRUST = {
  title: "Trust this folder?",
  // who asks (dmalis/shepherdr never-stalls 2(b)), when the service is sure: { role, task } from the asking terminal's
  // own labels, the task by its title. A task's agent goes by its task's title (SHEP-322), a helper by its role and
  // task. Unsure (null): the plain title.
  titleFor: (who) => {
    const task = String(who?.task ?? "").trim();
    if (!task) return TRUST.title;
    if (!who.role || who.role === "worker") return `${task} asks to trust this folder`;
    return `A ${String(who.role).toLowerCase()} of ${task} asks to trust this folder`;
  },
  // the same on its task's own row, which already names the task: a helper by its role, its task's agent (or unsure)
  // the plain title
  rowFor: (who) => (who?.task && who.role && who.role !== "worker" ? `A ${String(who.role).toLowerCase()} asks to trust this folder` : TRUST.title),
  waits: (cli, folder) => `${cli} won't start${folder ? ` in ${folder}` : " here"} until you trust this folder.`,
  allows: "Trusting it lets the folder's project settings and hooks run.",
  yes: "Trust this folder and start",
  no: (task) => (task ? "No, stop the task" : "No, close it"),
  // on a notification's or a watch's button (24 characters at most)
  yesShort: "Trust and start",
  noShort: (task) => (task ? "No, stop it" : "No, close it"),
};

// An agent's own in-session menu that waits on the person (dmalis/shepherdr never-stalls 4a): read only from what its
// screen shows, as the trust screen is. Shepherdr and its agents never answer one, press a key in it or read the plan
// usage behind it (AGENTS.md "Nothing that risks a ban"): the card names who waits, on what, and opens the terminal.
// Three menus now: Codex's rate-limit model switch ("Approaching rate limits" / "Switch to <model> for lower credit
// usage?" over "Switch to …", "Keep current model", "Keep current model (never show again)"), the words Codex draws
// (0.172 seen live: footer "enter select · esc back"); Claude Code's usage-limit menu ("You've hit your session limit
// · resets 4pm" over "Stop and wait for limit to reset" and the rest, footer "Enter to confirm · Esc to cancel"; layer
// 6b, from Claude Code 2.1.335's own program text, not yet seen live), with when its limit resets; and Claude Code's
// Auto mode opt-in (2.1.334, dmalis/shepherdr#925, layer 6c: "Make auto mode your default permission mode?" over "Yes,
// set auto mode as my default permission mode" and "No, keep <its mode>", unnumbered, no key line until a key is
// pressed; a new space's Assistant stops on it). Only while it is open: its heading line, then its choices with the
// selection cursor on one, then its footer among the screen's last lines (a menu with none: its choices end the
// screen) with no input prompt after the choices (Claude Code draws its input box under any answer, so its footer last
// is enough), so an agent's own words about the menu (quoted findings, an echoed prompt) or a menu already answered
// are never it. A screen as narrow as Shepherdr draws one (20 columns) wraps every phrase: a heading is read with the
// lines it wrapped onto, and a menu's `own` words are matched on its heading made whole, so a draft that looks like it
// ("Yes, set the color…" over "No, keep the size") is no menu, whatever a reply above it quotes. Python's twin, for
// wait-for and news: mods/tasks/bin/shepherdr_task/agent_menu.py (the same table); both read
// test/agent-menu-screens.json.
const MENU_FOOTER = /press enter to confirm|^\s*enter select\b/i;
const CURSOR_CHOICE = /^\s*[❯›▶►➤→>]\s*\d{1,2}[.)]\s/;
const PROMPT_LINE = /^\s*[❯›>](?!\s*\d{1,2}[.)]\s)/;
// A menu with no footer draws no key line until a key is pressed (the Auto mode opt-in: its hints "↑/↓ to choose · Esc
// to cancel", "Not answered yet" come after): it is open while its choices end the screen, with at most this many lines
// of hints under them and no input prompt.
const BARE_AFTER = 6;
// What a read that decides a send takes (the Hub's onMenu; shepherdr_task/agent_menu.py HISTORY): the screen and this
// many lines of history above it, so a short pane whose menu heading scrolled off its visible rows still shows it.
export const MENU_HISTORY = 40;
// A pane with fewer rows than this may have scrolled a menu's heading off (ScreenWatch reads its history then).
const SHORT_PANE = 12;
// head: its heading's first words (the Auto mode opt-in: its first choice, for its title scrolls off a short pane);
// choice: a choice only it has, its first words; foot: its key line (null: none, BARE_AFTER); cursor: the selection
// cursor on a choice; prompt: the input prompt that shows it answered (null: its footer last is enough); reset: where
// its heading says when the limit resets; own: what its heading, made whole, must say; option: how a choice starts, so
// a wrapped line of one is no choice of its own (menuChoices)
const AGENT_MENUS = [
  { id: "rate-limit", cli: "Codex", what: "its rate-limit menu",
    head: /^\s*Approaching rate limits\s*$/, choice: /^\s*(?:[❯›▶►➤→>]\s*)?\d{1,2}[.)]\s+Keep current model\b/,
    foot: MENU_FOOTER, cursor: CURSOR_CHOICE, prompt: PROMPT_LINE, reset: null },
  { id: "usage-limit", cli: "Claude Code", what: "its usage-limit menu",
    head: /^\s*(?:You've hit your\b|Usage limit reached\b)/, choice: /^\s*(?:❯\s*)?(?:\d{1,2}[.)]\s+)?Stop and wait\b/,
    foot: /^\s*Enter to confirm\b/i, cursor: /^\s*❯\s*\S/, prompt: null, reset: /\bresets\s+(.+?)\s*$/ },
  { id: "auto-mode", cli: "Claude Code", what: "its Auto mode screen",
    head: /^\s*(?:[❯›▶►➤→>]\s*)?Yes, set\b/, choice: /^\s*(?:[❯›▶►➤→>]\s*)?No, keep\b/,
    foot: null, cursor: /^\s*[❯›▶►➤→>]\s+(?:Yes, set|No, keep)\b/, prompt: PROMPT_LINE, reset: null,
    own: /^Yes, set auto mode as my default\b/, option: /^(?:Yes|No),\s/ },
];
// A heading made whole: its line and those it wrapped onto, up to a blank line or the choice, cursor and indent dropped.
const wholeHead = (lines, h, c) => {
  const out = [];
  for (let i = h; i < c && lines[i].trim(); i++) out.push(lines[i].replace(/^\s*[❯›▶►➤→>]?\s*/, ""));
  return out.join(" ").replace(/\s+/g, " ").trim();
};
// Its heading made whole when the menu is open on these lines, else null. picked: the selection cursor is known to be
// there (a card whose picker readScreen found: its text drops the mark); dialog: a dialog card, the dialog alone (its
// footer already found and left out)
const menuOpen = (m, lines, picked = false, dialog = false) => {
  const filled = lines.flatMap((l, i) => (l.trim() ? [i] : []));
  const f = dialog || !m.foot ? lines.length : filled.slice(-3).findLast((i) => m.foot.test(lines[i]));
  if (f === undefined) return null;
  const c = lines.slice(0, f).findLastIndex((l) => m.choice.test(l));
  if (c < 0 || (!dialog && m.prompt && lines.slice(c + 1).some((l) => m.prompt.test(l)))) return null;
  if (!dialog && !m.foot && filled.filter((i) => i > c).length > BARE_AFTER) return null;
  const h = lines.slice(0, c).findLastIndex((l) => m.head.test(l));
  if (h < 0) return null;
  const head = wholeHead(lines, h, c);
  if (m.own && !m.own.test(head)) return null;
  return dialog || picked || lines.slice(h, f).some((l) => m.cursor.test(l)) ? head : null;
};
// The known menu an agent shows ({ id, cli, what }, and reset: when its limit resets, in its own words, where its
// heading says), else null. text: its visible screen (the menu open now), or a screen card: a dialog card's `all` is the
// dialog alone (dialogScreen already found it open, footer and all, and left the footer out); a start-screen card's
// (turn 0, before a status) is the whole screen, read as one, its picked choices standing for the cursor its text drops
// (screenText).
export function agentMenuOf(text) {
  if (!text) return null;
  const card = typeof text === "string" ? null : text;
  const lines = cleaned(card ? card.all : text).slice(-40);
  for (const m of AGENT_MENUS) {
    const head = menuOpen(m, lines, !!card?.choices?.length, !!card?.dialog);
    const reset = head && m.reset ? m.reset.exec(head)?.[1] : null;
    if (head) return { id: m.id, cli: m.cli, what: m.what, ...(reset ? { reset } : {}) };
  }
  return null;
}
// A menu card's choices, whole: an unnumbered menu's wrapped line sits where a choice of its own would, so the lines
// that don't start a choice (the menu's `option`) are joined to the choice before them. Else as read.
export function menuChoices(menu, choices) {
  const option = AGENT_MENUS.find((m) => m.id === menu?.id)?.option;
  if (!option || !Array.isArray(choices)) return choices;
  return choices.reduce((out, c) => (out.length && !option.test(c.label) ? [...out.slice(0, -1), { ...out.at(-1), label: `${out.at(-1).label} ${c.label}` }] : [...out, c]), []);
}
// The menu card's words: plain, the same on the web card, the phone and the watch.
export const MENU = {
  // "Codex's rate-limit menu"
  name: (menu) => `${menu.cli}'s ${String(menu.what).replace(/^its /, "")}`,
  // who waits (never-stalls 2(b)'s asker: { role, task } from the waiting terminal's own labels), unsure: the plain words
  titleFor: (who, menu) => {
    const task = String(who?.task ?? "").trim();
    if (!task) return `${menu.cli} waits on ${menu.what}`;
    if (!who.role || who.role === "worker") return `${task} waits on ${MENU.name(menu)}`;
    return `A ${String(who.role).toLowerCase()} of ${task} waits on ${MENU.name(menu)}`;
  },
  // on its task's own row, which already names the task
  rowFor: (who, menu) => (who?.task && who.role && who.role !== "worker" ? `A ${String(who.role).toLowerCase()} waits on ${MENU.name(menu)}`
    : `${menu.cli} waits on ${menu.what}`),
  says: (menu) => (menu.id === "rate-limit" ? `${menu.cli} asks whether to switch to a cheaper model as it nears its rate limit.`
    : menu.id === "usage-limit" ? `${menu.cli} stopped at its usage limit${menu.reset ? `, which resets ${menu.reset}` : ""}, and asks what to do.`
    : menu.id === "auto-mode" ? `${menu.cli} asks whether to make Auto mode its default permission mode.`
    : `${menu.cli} asks you something on its screen.`),
  yours: "Only you answer it, in its terminal: Shepherdr and its agents never do.",
  // where it waits: its terminal and the folder it runs in (dmalis/shepherdr#925), whichever is known
  where: (name, folder) => (name && folder ? `It waits in the terminal ${name}, in ${folder}.` : name ? `It waits in the terminal ${name}.` : folder ? `It waits in ${folder}.` : ""),
};

// Watches agents' screens: one per chat copy (the window's) or one for the web app (the service's). io: { hc(args)
// -> { code, stdout }, cards(addr) -> [card], save(addr, list) }. tick(addr, k) every couple of seconds while the agent
// is starting; it says (through onPost) when it put a new card up, for the alert.
export class ScreenWatch {
  constructor(io, onPost) {
    this.io = io;
    this.onPost = onPost;
    this.last = new Map();
    this.looking = new Set();
  }

  open(addr) { const c = this.io.cards(addr).at(-1); return c?.state === "open" ? c : null; }
  update(card, change) { this.io.save(card.addr, this.io.cards(card.addr).map((c) => (c.id === card.id ? { ...c, ...change, changed: Date.now() } : c))); }
  // A card gone with no press on it: `how` says why.
  close(card, how) { this.update(card, { state: "closed", how }); }

  // k: the terminal as hc get has it (created_ms, cols) or the live list's entry.
  async tick(addr, k, now = Date.now(), alreadyCarded = false) {
    const was = this.open(addr);
    const start = starting(k);
    if (alreadyCarded || (!start && !mayHaveDialog(k))) {
      this.last.delete(addr);
      // Its session started (it reports, or took a turn), or it ended: the card's wait is over.
      if (was) this.close(was, k?.state === "live" ? SCREEN.inTerminal : SCREEN.stopped);
      return;
    }
    if (this.looking.has(addr)) return;
    this.looking.add(addr);
    try {
      // The live list doesn't say when it started or how wide it is: hc get does.
      if (k.created_ms === undefined) { try { k = { ...JSON.parse((await this.io.hc(["get", addr, "--json"])).stdout || "{}"), ...k }; } catch {} }
      if (k.created_ms && now - k.created_ms < FIRST_LOOK) return;
      let r = await this.io.hc(["read", addr]);
      if (r.code !== 0) return;
      // layer 6c's review: a pane so short its menu's heading scrolled off its visible rows (the send is refused there,
      // MENU_HISTORY) is read again with that history, so its Needs you card shows too. Only a short pane: a taller one
      // shows a menu's heading whole (its first choice is at most a few rows above its last)
      if (String(r.stdout ?? "").split("\n").length < SHORT_PANE && !agentMenuOf(r.stdout ?? "")) {
        const h = await this.io.hc(["read", addr, "--lines", String(MENU_HISTORY)]).catch(() => null);
        if (h?.code === 0 && agentMenuOf(h.stdout ?? "")) r = h;
      }
      const text = start ? r.stdout ?? "" : dialogScreen(r.stdout ?? "", k);
      if (text === null) {
        this.last.delete(addr);
        if (was) this.close(was, SCREEN.inTerminal);
        return;
      }
      const dialog = !start;
      const seen = sameScreen(text), all = screenText(text), { words, choices, at } = readScreen(text, k.cols ?? Infinity);
      const shown = JSON.stringify([all, choices]);
      const before = this.last.get(addr);
      this.last.set(addr, { seen, shown });
      if (before?.seen !== seen) return; // still moving
      const cards = this.io.cards(addr), last = cards.at(-1);
      const open = last?.state === "open" && last.seen === seen ? last : null;
      // The same screen with a new code or number on it: a new card, so a press on the old one can't reach words it
      // didn't show.
      if (open && before.shown === shown && JSON.stringify([open.all, open.choices]) !== shown) { this.close(open, SCREEN.changed); this.post(addr, k, { seen, all, words, choices, at, dialog }); return; }
      if (open || cards.some((c) => c.seen === seen && now - (c.changed ?? c.opened) < RETRY)) return;
      if (last?.state === "open") this.close(last, SCREEN.inTerminal);
      if (!dialog && !choices.length && !(words && cards.length && /https?:\/\//.test(text))) return;
      this.post(addr, k, { seen, all, words, choices, at, dialog });
    } finally {
      this.looking.delete(addr);
    }
  }

  post(addr, k, s) {
    const card = { id: `scr-${addr}-${Date.now()}`, addr, cli: CLI[cliOf(k)] ?? "The agent", ...s, state: "open", opened: Date.now() };
    this.io.save(addr, [...this.io.cards(addr), card].slice(-KEEP));
    this.onPost?.(card);
  }
}
