// The Accept card's words and its summary and details as read: what the person approves before a Ready task merges.
// The web app's tasks plugin (web/plugins/tasks) reads its summary and details from here. The window's own card
// (mods/accept-card) is retired, and with it the words only it used (#848's cut).

// The card's words, as the window shows them.
export const ACCEPT = {
  title: (ref) => `Accept ${ref}?`,
  reading: "Reading the task…",
  noSummary: "No summary.",
  changes: "Changes",
  checks: "Checks",
  proof: "Proof",
  artifacts: "Artifacts",
  documents: "Documents",
  docNew: "New",
  docChanged: "Changed",
  docCut: "Cut short here: the rest is in the file.",
  details: "Details",
  notGit: "Not a git folder.",
  noCommits: "No commits.",
  noFiles: "· Couldn't read the files",
  noChecks: "No GitHub checks here",
  noProof: "No proof artifact.",
  open: "Open",
  opening: "Opening…",
  cancel: "Cancel",
  close: "Close",
  accept: "Accept",
  acceptMerge: "Accept and merge",
  accepting: "Accepting…",
  noTask: "No task to accept.",
};

// Where a task no longer Ready is now, calmly: x = { state, accepted_at?, status_text? }.
export function whereNow(x) {
  if (x.state === "done") return x.accepted_at ? "Already accepted." : "Already done.";
  return `Not ready right now: it's in ${x.status_text ?? x.state}.`;
}

// shepherdr-task ready's SUMMARY_MAX (as Shepherdr's): an older, longer summary shows its first sentence and folds the
// rest under Details.
export const SUMMARY_MAX = 160;

// dmalis/shepherdr#272, #422: a link is no words to read, so it doesn't count toward SUMMARY_MAX (as shepherdr-task's
// summary_length): a summary that ready took, its artifact's link and all, stays whole.
const LINK = /(?:https?:\/\/|www\.)\S+/gi;
// In characters as Python counts them (code points), never UTF-16 units: an emoji is one, as ready counted it.
export const summaryLength = (text) => [...String(text ?? "").replace(LINK, " ").replace(/\s+/g, " ").trim()].length;

// { summary, details }: a summary written before the limit, too long to read at a glance, keeps its first sentence
// (or its first words) up top and the whole text under Details.
export function words(e) {
  const said = String(e?.summary ?? "").replace(/\s+/g, " ").trim();
  const details = String(e?.details ?? "").trim();
  if (summaryLength(said) <= SUMMARY_MAX || details) return { summary: said, details };
  const head = said.slice(0, SUMMARY_MAX);
  const stop = Math.max(head.lastIndexOf(". "), head.lastIndexOf("! "), head.lastIndexOf("? "));
  const cut = stop >= 40 ? head.slice(0, stop + 1) : `${head.slice(0, Math.max(head.lastIndexOf(" "), 40)).trim()}…`;
  return { summary: cut, details: e.summary.trim() };
}

// Details to read, as markdown. An agent's own markdown (bullets, headings, code blocks) stays as written. Older plain
// text, one dense paragraph or plain lines, becomes short bullets: split at "; " and at sentence ends outside
// brackets, without their end punctuation, a leftover fragment of one or two words joined to the bullet before, and
// only clear paths (a folder and a file with its extension, or ~/ ./ /) as code; other file names stay plain words.
const MARKDOWN = /^\s*(?:[-*+]\s|\d+[.)]\s|#{1,6}\s|```|>\s)/m;
const PATH = /(^|[\s(,;:"'])((?:~|\.{1,2})?\/?[\w.@-]+(?:\/[\w.@-]+)+\/?)(?=$|[\s),;:"'.!?])/g;
const ABBR = /(?:^|\s)(?:e\.g|i\.e|etc|vs|cf|approx|incl|[A-Za-z])\.$/i;

const codify = (s) => s.replace(PATH, (m, pre, tok) => {
  const end = tok.match(/\.+$/)?.[0] ?? "";
  const path = tok.slice(0, tok.length - end.length);
  const clear = /^(?:~|\.{1,2})?\//.test(path) || path.endsWith("/") || /\.[A-Za-z]{1,5}$/.test(path);
  return clear ? `${pre}\`${path}\`${end}` : m;
});

function sentences(line) {
  const out = [];
  let cur = "", depth = 0;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    cur += c;
    if (c === "(" || c === "[") depth++;
    else if (c === ")" || c === "]") depth = Math.max(0, depth - 1);
    else if (depth === 0 && (c === ";" || (/[.!?]/.test(c) && /^\s/.test(line[i + 1] ?? "") && !ABBR.test(cur)))) {
      out.push(cur);
      cur = "";
    }
  }
  out.push(cur);
  return out.map((s) => s.trim().replace(/[;.,:]+$/, "").trim()).filter(Boolean);
}

export function readable(text) {
  const s = String(text ?? "").trim();
  if (!s || MARKDOWN.test(s)) return s;
  const items = [];
  for (const x of s.split(/\n+/).flatMap((l) => sentences(l.trim()))) {
    if (items.length && x.split(/\s+/).length < 3) items[items.length - 1] += `; ${x}`;
    else items.push(x);
  }
  return items.length < 2 ? codify(s) : items.map((x) => `- ${codify(x)}`).join("\n");
}
