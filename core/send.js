// Sending the person's words to an agent, the same way from the window's chat and from the web app:
// the tag lines Herdr puts before them (the message it replies to, the tasks it mentions), then hc send. When
// the agent waits on its own dialog in its terminal (a question, a permission), nothing is typed: the refusal is
// marked asking, and the service holds the message until it is answered (dmalis/shepherdr#59). Claude Code queues a message typed mid-turn itself; no key of ours pushes it in (AGENTS.md
// "Nothing that risks a ban").
// io = { hc(args) -> Promise<{ code, stdout, stderr }>, sleep(ms), status() -> the agent's status now,
//        card?() -> a card in its chat shows the question it asks, asking?() -> it asks something now: nothing is typed
//        (dmalis/shepherdr#59) }.
// Shared core: the source is core/send.js; bin/sync-shared copies it into the mods in lib/COPIES.

import { excerpt } from "./chat-log.js";
import { pickedHere, picks, sharedTitles, unpicked } from "./mention-picks.js";
import { askingWords, DIALOG_FIRST } from "./asking.js";
import { dialogOpen } from "./screens.js";

// SHEP-324: what is in front of an agent's terminal, checked right before anything is typed into it. herdr-core keeps a
// terminal whose program it lost (a core restart, a crash) as a plain shell, and one whose agent exited stays live too:
// a message pasted there runs as a shell command. Only "agent" may be typed into. The same rule is shepherdr-task's
// agents.front().
export const SHELL = /^(ba|z|fi|da|k|tc|c)?sh$|^nu$|^pwsh$|^powershell$|^xonsh$|^elvish$/;
const RUNTIMES = new Set(["node", "bun", "deno"]); // a CLI run as a script shows its runtime's name

/** A foreground program's own name: its path's last part, and Nix's makeWrapper's ".claude-wrapped" as "claude"
 *  (#1410). The same as shepherdr-task's agents.prog_name(). */
export const progName = (name) => String(name ?? "").split("/").pop().replace(/^\.(.+)-wrapped$/, "$1");

/** A shell's argv that runs a command (-c, -ic, -lic, --command), not a plain shell (shepherdr-task's runs_command()). */
export function runsCommand(argv) {
  if (!Array.isArray(argv)) return true; // unknown: as before, its status decides
  for (const a of argv.slice(1).map(String)) {
    if (a === "--command" || a.startsWith("--command=")) return true;
    if (!a.startsWith("-") || a.startsWith("--")) break;
    if (a.slice(1).includes("c")) return true;
  }
  return false;
}

// k: its hc record (hc get, or the live list with its foreground). -> "agent", "shell" (its agent exited: a plain shell),
// "other" (another program than its agent), "gone" (none, or finished), or null (its foreground isn't known here).
export function inFront(k) {
  if (!k || k.state !== "live") return "gone";
  const fg = k.foreground;
  const name = progName(fg?.name);
  if (!name) return null;
  if (SHELL.test(name)) return runsCommand(fg?.argv) ? "agent" : "shell";
  const kind = k.labels?.["shepherdr.agent"];
  if ((kind === "claude" || kind === "codex") && !name.startsWith(kind) && !RUNTIMES.has(name) && !/^\d/.test(name)) return "other";
  return "agent";
}

// Claude Code keeps reporting "working" after its turn ended while background work of its own still runs, its message
// only that work ("1 shell still running", "2 shells still running"). That is no turn: nobody is writing, a message goes
// straight in, its task and chat are at rest. The same rule is shepherdr-task's agents.BG_ONLY.
export const BG_ONLY = /^\d+ [a-z][a-z-]*(?:(?:, | and )\d+ [a-z][a-z-]*)* still running\.?$/i;

/** An hc status as it really is: "working" that is only background work becomes "done", what still runs kept as `bg`
 *  ("1 shell still running") and no longer as its message. Any other status unchanged. */
export function atRest(st) {
  if (!st || typeof st !== "object" || st.state !== "working" || !BG_ONLY.test(String(st.msg ?? "").trim())) return st;
  const { msg, ...rest } = st;
  return { ...rest, state: "done", bg: String(msg).trim() };
}

/** An hc terminal record with its status as it really is (atRest). */
export const restRecord = (k) => (k && typeof k === "object" && k.status && typeof k.status === "object" ? { ...k, status: atRest(k.status) } : k);

// Why nothing was typed, by what is in front (hc's refusal kind "no_agent").
export const NOT_TYPED = {
  shell: "Its agent isn't running: its terminal is a plain shell now, so nothing was typed into it. Restart it, then send this again.",
  other: "Another program than its agent is open in its terminal, so nothing was typed into it. Try again once it's back.",
  gone: "That agent isn't running.",
};

// hc's refusal, in words: { kind ("blocked": its own dialog is open), message }.
export function refusal(r) {
  const text = String(r?.stderr || r?.stdout || "").trim();
  try { const e = JSON.parse(text).error; if (e?.message) return { kind: e.kind ?? null, message: e.message }; } catch {}
  return { kind: /"kind":"blocked"/.test(text) ? "blocked" : null, message: text || "It didn't go through." };
}

// hc's refusal while its agent's program is still starting ("t8 is still starting: its output has not settled"):
// nothing was typed, and it can go once the start settles (dmalis/shepherdr#921). Told by hc's words.
export const stillStarting = (r) => r?.code !== 0 && /\bis still starting: its output has not settled\b/.test(refusal(r).message);

const attr = (v) =>String(v ?? "").replace(/\s*\n\s*/g, " ").replace(/"/g, "”");

// A mentioned task's tag line: <hc task=… title=… state=… folder=…>its prompt</hc>.
export function taskTag(x, ref) {
  return `<hc task="${attr(ref.replace(/^#/, ""))}" title="${attr(x.title)}" state="${attr(x.status_text ?? x.state)}"${x.why ? ` why="${attr(x.why)}"` : ""} folder="${attr(x.folder)}">${String(x.prompt ?? "").slice(0, 500)}</hc>\n`;
}

// The tasks a message mentions (SHEP-322): by its title as written (a title of two words or more, or of ten letters or
// more, so "Fix" never names one; case and spaces aside), or by its key: HAT-1 as written (or #HAT-1, @HAT-1 and a
// picked [@…](task:HAT-1), core/mentions.js); a task without a prefix only as #4, never a bare number.
// tasks: [{ ref, id, title, ... }] (the chat's folder's).
const esc = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const words = (s) => String(s ?? "").replace(/\s+/g, " ").trim();
export function mentionedIn(text, tasks) {
  // a picked [@title](task:KEY) names its one task by its key and place, never by its words (a title, or a key in a
  // title); a title several tasks share (a schedule's runs) names none of them (core/mention-picks.js)
  const t = unpicked(text), low = t.toLowerCase(), flat = words(t).toLowerCase(), shared = sharedTitles(tasks), picked = picks(text);
  return (tasks ?? []).filter((x) => {
    const title = words(x.title).toLowerCase();
    if (title && !shared.has(title) && (title.includes(" ") || title.length >= 10) && flat.includes(title) &&
        new RegExp(`(^|[^\\p{L}\\p{N}])${esc(title).replace(/ /g, "\\s+")}(?![\\p{L}\\p{N}])`, "iu").test(t)) return true;
    if (picked.some((p) => pickedHere(p, x))) return true;
    if (!low.includes(String(x.ref ? x.ref : `#${x.id}`).toLowerCase())) return false;
    const ref = x.ref ? `[#@]?${esc(x.ref)}` : `#${x.id}`;
    return new RegExp(`(^|[\\s([])${ref}\\b`, "i").test(t);
  });
}

/** Words that run as a command in the agent's own shell (Claude Code's bash mode, Codex's `!`): they start with `!`. */
export const isCommand = (text) => /^\s*!/.test(String(text ?? "")) && String(text).trim().length > 1;

// The words as the agent gets them: the reply tag, the task tags, then the person's text. task: a reply to a task
// (the chat's Reply on a task row): its id on the reply tag, so the chat shows the quoted task; its tag line is in tags.
// feedback: the Feedback page's Post it (#94): a hidden line naming the problem and the draft revision the person
// said yes to, so the Assistant posts exactly that one (the chat never shows it: chat-log.js).
/** @param {{ text: string, quote?: string | null, tags?: string, task?: string | null, feedback?: { id: string, rev: number } | null }} m */
export function messageBody({ text, quote = null, tags = "", task = null, feedback = null }) {
  // a `!` command runs in the agent's shell only when the `!` comes first: nothing goes before it
  if (isCommand(text)) return String(text).trim();
  const reply = quote ? `<hc reply-to="${excerpt(quote, 80)}"${task ? ` task="${attr(task)}"` : ""}/>\n` : "";
  return reply + tags + feedbackLine(feedback) + text;
}

/** The hidden line of a Post it, or "" unless feedback names a problem's id and a revision. */
export function feedbackLine(feedback) {
  const id = String(feedback?.id ?? ""), rev = Number(feedback?.rev);
  return /^[0-9A-Za-z_-]{1,64}$/.test(id) && Number.isSafeInteger(rev) && rev > 0 ? `<hc feedback id="${id}" rev="${rev}"/>\n` : "";
}

// The agent waits on its own dialog (a question, a permission): nothing is typed and no key closes it (AGENTS.md
// "Nothing that risks a ban"); the person answers it first, on its card in the chat or in its terminal (core/asking.js).
export { ASKING, ASKING_TERMINAL } from "./asking.js";

// A picture's path on a line of its own, as a sent file goes after the words.

// Claude Code's input box: the last line of its screen starting with its prompt mark, right under the box's top rule
// (a past message in the conversation has the same mark, never the rule over it; a dialog shows no box at all).
export function inputLine(screen) {
  const lines = String(screen ?? "").split("\n");
  for (let i = lines.length - 1; i >= 0; i--) {
    if (!lines[i].startsWith("❯")) continue;
    return /^\s*─/.test(lines[i - 1] ?? "") ? lines[i].trim() : null;
  }
  return null;
}

// The words a message shows in Claude Code's box by: its first line that isn't a sent file's path or a tag line (a
// picture becomes "[Image #1]", a long paste "[Pasted text #1 +12 lines]").
function wordsLine(body) {
  const lines = String(body ?? "").split("\n").map((l) => l.trim()).filter(Boolean);
  // files alone (no words): its first file's path, as typed (a picture shows as its marker instead)
  return lines.find((l) => !/^[/~]\S+$/.test(l) && !/^<hc\b/.test(l)) ?? lines.find((l) => !/^<hc\b/.test(l) && !PICTURE_LINE.test(l)) ?? "";
}
const PICTURE_LINE = /^[/~]\S*\.(png|jpe?g|gif|webp|bmp|heic)$/i;
const MARKS = /\[(Image|Pasted text) #\d+[^\]]*\]/g;

// Claude Code's box still holds this message, not taken in: its first words in it, or a picture or paste marker (just
// typed by this send, so the box is its own). exact: only this very message (its words line and markers, nothing
// else), for one sent again after it stayed in the box.
export function holds(box, body, exact = false) {
  const rest = String(box ?? "").replace(/^❯\s?/, "").trim();
  if (!rest) return false;
  const words = wordsLine(body);
  if (exact) {
    const bare = rest.replace(MARKS, " ").replace(/\s+/g, " ").trim();
    return bare === words.replace(/\s+/g, " ") || (!bare && /\[(Image|Pasted text) #\d+/.test(rest));
  }
  if (words && rest.includes(words.slice(0, 24))) return true;
  return /\[(Image|Pasted text) #\d+/.test(rest);
}

// #965 (layer 9): the whole of an agent CLI's message box on this screen, its lines as typed (null: no box shows, a
// dialog, or a past message is the last prompt line). Claude Code's: from its prompt mark right under the box's top rule
// to its bottom rule. Codex's composer: its last › line and the lines under it up to a blank line, with only its footer
// (the model line, a hint) below. A CLI's own placeholder reads as words too: callers only compare it with a message
// (inBox), never take it for the person's.
const RULE_LINE = /^\s*─/;
// a line of Codex's footer under its composer: the model line, a hint
const CODEX_FOOTER = / · |for shortcuts|context left|to interrupt|to queue/;
export function boxText(screen, kind) {
  const lines = String(screen ?? "").split("\n");
  for (let i = lines.length - 1; i >= 0; i--) {
    if (kind === "codex") {
      if (!/^›(\s|$)/.test(lines[i])) continue;
      // its lines run to its footer (the last block after a blank line, when it reads as one), blank lines and all: a
      // draft of two paragraphs is all of it. Anything not indented under it is the conversation: a past message
      const rest = lines.slice(i + 1);
      let end = rest.length;
      while (end > 0 && !rest[end - 1].trim()) end--;
      let k = end;
      while (k > 0 && rest[k - 1].trim()) k--;
      if (k > 0 && end - k <= 4 && rest.slice(k, end).some((l) => CODEX_FOOTER.test(l))) end = k;
      const under = rest.slice(0, end);
      if (under.some((l) => l.trim() && !/^ {2}/.test(l))) return null;
      return [lines[i].replace(/^›\s?/, ""), ...under.map((l) => l.replace(/^ {2}/, ""))].join("\n").trim();
    }
    if (!lines[i].startsWith("❯")) continue;
    if (!RULE_LINE.test(lines[i - 1] ?? "")) return null;
    const out = [lines[i].replace(/^❯\s?/, "")];
    for (let j = i + 1; j < lines.length && !RULE_LINE.test(lines[j]); j++) out.push(lines[j].replace(/^ {2}/, ""));
    return out.join("\n").trim();
  }
  return null;
}

// Whether a box (boxText's) holds this message: "exact" (its words and nothing else; its pictures as Claude Code's
// markers or as their paths), "marked" (only the markers of its pictures or a long paste, which Claude Code shows in
// place of the words), "edited" (its first words and something else: changed there), else null.
export function inBox(box, body) {
  const rest = String(box ?? "").trim();
  if (!rest) return null;
  const flat = (s) => String(s ?? "").replace(MARKS, " ").replace(/\s+/g, " ").trim();
  const got = flat(rest);
  const all = String(body ?? "");
  const unpictured = all.split("\n").filter((l) => !PICTURE_LINE.test(l.trim())).join("\n");
  // its pictures: as their paths, or one marker each, never a marker more (a picture added there is a change)
  const count = (re) => (rest.match(re) ?? []).length;
  const images = count(/\[Image #\d+[^\]]*\]/g), pastes = count(/\[Pasted text #\d+[^\]]*\]/g);
  const pictures = all.split("\n").length - unpictured.split("\n").length;
  if (got && !pastes && ((!images && got === flat(all)) || (images === pictures && got === flat(unpictured)))) return "exact";
  // only markers: its pictures' and, for a long message, one paste's (a paste marker for a short one isn't it)
  const long = all.split("\n").length > 2 || all.length > 800;
  if (!got && images === pictures && pastes <= 1 && (pastes ? long : pictures > 0)) return "marked";
  const words = wordsLine(body);
  return words && rest.includes(words.slice(0, 24)) ? "edited" : null;
}

// Claude Code's box: its line (null: no box on screen, a dialog), or undefined when the screen couldn't be read
async function boxOf(io, addr) {
  const r = await io.hc(["read", addr, "--lines", "0"]).catch(() => null);
  if (!r || r.code !== 0) return undefined;
  return inputLine(r.stdout);
}

// How long a message may sit in Claude Code's box after hc send before it counts as stuck.
export const SETTLE = { looks: 40, every: 400 };

// After hc send: Claude Code reads the pictures (or a long paste) a message names before it takes Enter, and an Enter
// that comes meanwhile is lost, so the message can sit in its box. Shepherdr only watches (it never presses Enter on
// its own: Nothing that risks a ban); a message still there is stuck, and the person's Retry presses its Enter. A
// screen that can't be read proves nothing: it keeps looking (none read at all: hc send's word stands).
// -> true: in; false: stuck.
export async function settleBox(io, addr, body, opts = SETTLE) {
  let seen = false;
  for (let i = 0; i < opts.looks; i++) {
    const box = await boxOf(io, addr);
    if (box !== undefined) {
      seen = true;
      if (box === null || !holds(box, body)) return true;
    }
    await io.sleep(opts.every);
  }
  const box = await boxOf(io, addr);
  if (box === undefined) return !seen;
  return box === null || !holds(box, body);
}

// hc send for one CLI. Claude Code reads the pictures a pasted message names before it takes
// Enter: an Enter that comes meanwhile is lost, and the message sits in its box ("[Image #1]
// words"). After hc send the box is watched until it is clear (settleBox). again: the person's
// Retry on a send that stayed in the box; if the box holds exactly it still, it gets Enter, never
// typed twice. -> hc's result; stuck: still in the box.
const ASKED = { code: 1, stdout: "", stderr: "", asking: true };
const ON_DIALOG = { ...ASKED, stderr: DIALOG_FIRST, dialog: true };
export const BOXED = { code: 1, stdout: "", stderr: "Your earlier words are still in its message box.", boxed: true };

// Its screen right before anything is typed: undefined when it couldn't be read (hc send's word stands then).
async function screenOf(io, addr) {
  const r = await io.hc(["read", addr, "--lines", "0"]).catch(() => null);
  return r && r.code === 0 ? r.stdout ?? "" : undefined;
}

export async function sendTyped(io, addr, kind, body, opts = SETTLE, again = false) {
  // dmalis/shepherdr#59: its agent began to ask meanwhile (a card, a prompt): nothing is typed into it
  if (io.asking?.()) return ASKED;
  // its own dialog open while its status says idle ("Teach auto mode…?", a trust or permission screen): typed now it
  // would be lost in it, or answer it, so it waits until the person closes it (read only: nothing is pressed)
  const screen = await screenOf(io, addr);
  if (screen !== undefined && dialogOpen(screen)) return ON_DIALOG;
  // #965: the developer's earlier words sit in its box (io.boxed: the service's watch, service/box-watch.ts): typed now
  // it would be glued onto them, so nothing is typed and it waits behind them. Read in this same turn, right before
  // anything is typed, so no send slips in between the look and the typing
  if (screen !== undefined && io.boxed?.(screen)) return BOXED;
  if (kind !== "claude") return io.asking?.() ? ASKED : io.hc(["send", addr, body]);
  if (again) {
    const box = screen === undefined ? undefined : inputLine(screen);
    if (holds(box, body, true)) {
      await io.hc(["keys", addr, "enter"]).catch(() => null);
      const ok = await settleBox(io, addr, body, opts);
      return ok ? { code: 0, stdout: "{}", stderr: "" } : { code: 1, stdout: "", stderr: STUCK, stuck: true };
    }
    // the box let it go since (Claude Code took it in late): typed again it would go twice
    if (box !== undefined && !holds(box, body)) return { code: 0, stdout: "{}", stderr: "" };
  }
  // Claude Code's box still holds an earlier message of ours (put back by an Esc, or its Enter not taken yet): hc send
  // pastes after it, so the two would go as one, glued ("…thenWhat's…"). A blank line keeps them apart.
  const before = screen === undefined ? await boxOf(io, addr) : inputLine(screen);
  if (before && heldBefore(addr, before, body)) body = "\n\n" + body;
  // (checked again after reading the box, right before anything is typed)
  if (io.asking?.()) return ASKED;
  const r = await io.hc(["send", addr, body]);
  if (r.code !== 0) return r;
  let started = false;
  try { started = JSON.parse(r.stdout || "{}").started === true; } catch {}
  if (started || (await settleBox(io, addr, body, opts))) return r;
  return { code: 1, stdout: r.stdout, stderr: STUCK, stuck: true };
}

// A message that stays in Claude Code's box: sending it again presses its Enter (never types it twice).
export const STUCK = "It's still in the agent's message box: its Enter didn't take.";

// The person's reaction to a message, as the agent reads it (on: added, else removed).
export const reactionLine = (emoji, text, on = true) => `<hc from="person" ${on ? "reaction" : "reaction-removed"}="${emoji}" to="${excerpt(text)}"/>`;

// What was sent to each terminal lately (its words line, when): one still in Claude Code's box is ours, not the person's
// own draft there (heldBefore).
const lately = new Map();
const LATELY = 10 * 60_000;
function noteLately(addr, body) {
  const now = Date.now();
  lately.set(addr, [...(lately.get(addr) ?? []).filter((x) => now - x.at < LATELY), { words: wordsLine(body), at: now }].slice(-10));
}
// The box holds an earlier message sent here (its first words), not the one about to go.
function heldBefore(addr, box, body) {
  const rest = String(box ?? "").replace(/^❯\s?/, "").trim();
  if (!rest) return false;
  const mine = wordsLine(body);
  return (lately.get(addr) ?? []).some((x) => x.words && x.words !== mine && rest.includes(x.words.slice(0, 24)));
}

// One send at a time per terminal: two typed at once land in its box together and go as one glued message (the
// person sent two in a row while it worked). Each waits for the one before it.
const typing = new Map();
function inTurn(addr, run) {
  const prev = typing.get(addr) ?? Promise.resolve();
  const mine = prev.catch(() => null).then(run);
  const tail = mine.catch(() => null);
  typing.set(addr, tail);
  tail.then(() => { if (typing.get(addr) === tail) typing.delete(addr); });
  return mine;
}

// Sends the body. kind: "claude", "codex" or another CLI. -> hc's result (code 0: it's in the agent's terminal).
// again: its last send stayed in Claude Code's box (sendTyped).
export function sendBody(io, addr, kind, body, again = false) {
  return inTurn(addr, async () => {
    // its agent began to ask while this waited its turn: nothing is typed, it waits for the answer (dmalis/shepherdr#59)
    if (io.asking?.()) return { code: 1, stdout: "", stderr: askingWords(!!io.card?.()), asking: true };
    let r = await sendTyped(io, addr, kind, body, SETTLE, again);
    // asking: the service holds it until the question is answered, then sends it (dmalis/shepherdr#59)
    if (r.code !== 0 && (r.dialog || r.boxed)) return r;
    // the service's last read before terminal.send saw its own dialog (service/hub.ts Hub.send): the same hold
    if (r.code !== 0 && refusal(r).kind === "blocked" && refusal(r).message === DIALOG_FIRST) return ON_DIALOG;
    // (cause: what refused it, in its own words, when that was not its question: the gate's last look, herdr-core's no;
    // a message held past its limit says it, service/actions.ts sendState)
    if (r.code !== 0 && (r.asking || refusal(r).kind === "blocked")) return { code: 1, stdout: "", stderr: askingWords(!!io.card?.()), asking: true, ...(r.asking ? {} : { cause: refusal(r).message }) };
    if (r.code === 0) noteLately(addr, body);
    return r;
  });
}
