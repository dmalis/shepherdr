"""What the e2e run sees of one setup, and how it reads it: the record a judge (setups.py) and the report get.

Pure helpers (no service, no GitHub) live here so test/tools/test_e2e.py can check them: trust-prompt reading, a
question's fingerprint, the transitions between two task reads, and the hand-in's unproven lines."""
import ast
import json
import os
import re
import sys
import time

# Shepherdr's own reading of what is in front of a terminal (shepherdr_task.agents.front): one classifier, not a second here
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "mods", "tasks", "bin"))
from shepherdr_task import agents as _agents  # noqa: E402

STALL_S = 10 * 60   # a task whose state and status don't change for this long is a stall (setups are one-function tasks)


class Observed:
    def __init__(self, setup):
        self.setup = setup["name"]
        self.phrase = setup.get("phrase") or ""
        self.about = setup.get("about") or {}   # U2: what the developer's own question is about (its hand-up must be it)
        self.t0 = time.time()
        self.events = []            # [{at, what, who}]: the timeline
        self.waits = []             # [{from, to, on, why, kind}]: each wait, who it waited on, and card|screen|inferred
        self.questions = []         # [{at, text, by, answer, repeated, before_task}]; a worker's typed ask also has its
                                    # id, its state (the ask module's: queued, delivered, answered, settled, closed) and
                                    # handed_up {at, why} once Needs shows it as the developer's
        self.person_actions = []    # [{at, what}]
        self.by_hand = []           # what the driver did that Shepherdr should have: flags (never an answer to a prompt)
        self.stopped_on_prompt = None   # {where, address, cwd, text, cards}: the run met a prompt and stopped; nothing answered it
        self.unresolved = []        # prompt checks that never finished by the setup's end (an agent still on its way to
                                    # "held", a screen or the terminal list that couldn't be read): no PASS while any is open
        self.reached_accept = None  # {at, why}: the card where the developer's Accept is next (the run never accepts)
        self.reached_answer = None  # {at, why, id}: a worker's question handed up to the developer (the run never answers)
        self.reach = None           # U2: whether the first answer reached the worker, by its effect: {file, want, branch,
                                    # commit, has}: the task branch's commit and whether its file holds what the answer chose
        self.setting = None         # a setup that changes a setting by talking (U6): {key, label, want, was, now, from,
                                    # shows, shown_at, asked}: its value in the settings and on the service's page, and
                                    # the request for it Needs gives the developer (#928)
        self.sends = []             # the person's messages and their delivered state
        self.stalls = []            # [{at, for_s, state}]
        self.problems = []          # [{what, evidence}]
        self.task = None            # its ref (EESX-1)
        self.task_id = None         # the snapshot's id, for the API's accept and evidence
        self.key = None
        self.last_state = None
        self.last_status = None
        self.merged_at = None
        self.reviewed = False
        self.slots = []             # the last round's reviewer slots: [{agent, outcome}]
        self.waited_for_person = False
        self.wait_reason = None
        self.unproven = []
        self.evidence = None
        self.landing = None
        self.landed_pr = None       # GitHub's own record of the task's pull request once it says merged (run.py)
        self.stuck = None
        self.ended_visibly = False
        self.not_run = None
        self.held_for_red = False
        self.merged_on_red = False
        self.red_confirmed = None   # setup 6: GitHub's check on the red commit (main's own run), not the PR's
        self.red_sha = None         # setup 6: the commit that made main red, and whether it was made green again
        self.red_fixed = True
        self.folder = None          # the clone's folder name (its space)
        self.chat = []              # the space chat at the end: [{who, at, text}]
        self.raw = {}               # the task as the store kept it at the end (review slots, landing, holds)
        self.result = None          # (pass: True/False/None, why)
        self.pr = None

    def at(self):
        return round(time.time() - self.t0, 1)

    def event(self, what, who="shepherdr"):
        self.events.append({"at": self.at(), "what": what, "who": who})
        print(time.strftime("%H:%M:%S"), f"  [{self.setup}] {who}: {what[:200]}", flush=True)

    def problem(self, what, evidence=""):
        if not any(p["what"] == what for p in self.problems):
            self.problems.append({"what": what, "evidence": evidence})

    def as_dict(self):
        d = {k: v for k, v in self.__dict__.items() if k not in ("t0",)}
        d["result"] = {"pass": self.result[0], "why": self.result[1]} if self.result else None
        return d

    @classmethod
    def from_dict(cls, setup, d):
        """A saved setup (report.json) back as an Observed, to judge it again under newer judges."""
        o = cls(setup)
        for k, v in d.items():
            if k not in ("result", "setup") and hasattr(o, k):
                setattr(o, k, v)
        return o


# ---- whose task, whose agent ----------------------------------------------------------------------------------

def task_row_id(rows, ref):
    """The snapshot id of the task `ref` (EEHO-1), what the API's accept, evidence and close take, or None. Today's
    rows carry the ref as `id` with no `ref` or `key`; older ones had the ref beside an id of its own."""
    rows = rows.values() if isinstance(rows, dict) else rows or []
    for x in rows:
        if ref and isinstance(x, dict) and ref in (x.get("ref"), x.get("key"), x.get("id")):
            return x.get("id")
    return None


def setup_folders(clone, worktree_roots):
    """A setup's folders: its clone and, under each worktrees root (a throwaway service's own data folder keeps them,
    the account's is the other place Shepherdr puts them), the folder named after the clone; each as given and real."""
    name = clone.rstrip("/").rsplit("/", 1)[-1]
    paths = [clone] + [root.rstrip("/") + "/" + name for root in worktree_roots if root]
    return sorted({q for p in paths for q in (p, os.path.realpath(p))})


def ours(terminal, folders):
    """Whether an hc terminal works in one of this setup's folders (its clone, its tasks' worktrees folder): an earlier
    setup's agent, still open on a screen, is never this setup's wait."""
    cwd = (terminal or {}).get("cwd") or ""
    return any(cwd == f or cwd.startswith(f.rstrip("/") + "/") for f in folders if f)


# ---- trust prompts --------------------------------------------------------------------------------------------

def claude_trust(screen):
    """Whether a screen is Claude Code's folder-trust prompt ("Yes, I trust this folder" over "No, exit"). The run
    never answers it: it stops on it (prompt_on)."""
    s = screen or ""
    return bool(re.search(r"Yes, I trust this folder", s) and re.search(r"No, exit", s))


def codex_trust(screen):
    """Whether a screen is Codex's own folder-trust screen ("Do you trust the contents of this directory?", or the
    newer "Trust this folder?" over "1. Trust and continue"), which the run never answers."""
    s = screen or ""
    return bool(re.search(r"trust the (contents of this )?(directory|folder)", s, re.I) and re.search(r"1\.\s*Yes", s)
                or re.search(r"Trust this folder\?", s) and re.search(r"1\.\s*Trust and continue", s))


# Startup and dialog screens only the developer answers, whatever status hc reports for the terminal (it can say working,
# idle or nothing while one waits): Codex's hooks review and model menu, Claude Code's permission dialog, a sign-in.
SCREEN_PROMPTS = [
    ("Codex's hooks review screen", r"^\W*Hooks need review\W*$|"
                                   r"(?=[\s\S]*^[^\w\n]*(?:\d+[.)]\s*)?Review hooks\s*$)"
                                   r"[\s\S]*^[^\w\n]*(?:\d+[.)]\s*)?Trust all and continue\s*$"),
    ("an agent's model menu", r"Select Model and Effort"),
    ("a permission prompt", r"Do you want to (proceed|make this edit|create|run)\b|Yes, and don't ask again|"
                            r"Allow (this|the) (command|tool)"),
    ("a sign-in prompt", r"Sign in with (ChatGPT|an API key)|Please sign in|/login\b|Not logged in"),
]


def prompt_on(screen):
    """The prompt a screen shows that only the developer may answer (trust, permission, sign-in, a model's, hooks), by
    name, else None. None is ever answered. An agent held on any other screen is run.py's `held`."""
    if claude_trust(screen):
        return "Claude Code's folder-trust prompt"
    if codex_trust(screen):
        return "Codex's folder-trust screen"
    for name, pattern in SCREEN_PROMPTS:
        if re.search(pattern, screen or "", re.I | re.M):
            return name
    return None


def held_command(path, ours):
    """Layer 11b: the first open row of a command the guard held for the developer (need_rows' source prompt, in the
    store's .need-rows.json) raised from one of `ours` (terminal addresses and ids): {terminal, command, why}, else
    None. A file that can't be read holds none."""
    try:
        with open(path) as f:
            rows = json.load(f).get("needs") or []
    except (OSError, ValueError, AttributeError):
        return None
    for r in rows:
        if isinstance(r, dict) and r.get("source") == "prompt" and not r.get("outcome") and r.get("terminal") in ours:
            return {"terminal": r["terminal"], "command": str(r.get("command") or ""), "why": str(r.get("why") or "")}
    return None


def agent_name(terminal):
    """What runs in an hc terminal: its top-level `agent` field when it has one, else the foreground program's name (hc's
    own shape: `foreground: {"name": "claude"}`), else None."""
    t = terminal or {}
    fg = t.get("foreground")
    name = t.get("agent") or (fg.get("name") if isinstance(fg, dict) else fg)
    return os.path.basename(str(name)) if name else None


def is_plain_shell(terminal):
    """Whether a terminal is positively a plain interactive shell, which no prompt check looks at: Shepherdr's own classifier
    (agents.front) says "shell". A terminal hc says nothing of is not one, and neither is a shell still running its launch
    command (Fish keeps `fish -ic "claude; ..."`, or `fish --command ...`, in front while the agent runs, as launch.in_shell
    starts it): a gap here is a prompt that goes unseen."""
    return _agents.front({**(terminal or {}), "state": "live"}) == "shell"


def status_of(terminal):
    """A terminal's status word: hc gives it as a string, or as {"state": …} in a newer shape."""
    st = terminal.get("status")
    return st.get("state") if isinstance(st, dict) else st


def blocked_head(screen):
    """What a blocked screen asks, in one line: a question card's header and question (Claude's ☐), else its last
    few lines; never its banner."""
    lines = [ln.strip(" │") for ln in (screen or "").splitlines() if ln.strip(" │─")]
    card = max((i for i, ln in enumerate(lines) if ln.startswith("☐")), default=None)
    pick = lines[card:card + 4] if card is not None else lines[-4:]
    return " ".join(pick)[:240]


MENU_FOOTER = re.compile(r"(to navigate|Esc to cancel|Enter to (confirm|select))", re.I)


def menu_open(screen):
    """Whether an agent's own menu holds its screen (a Claude Code dialog's footer in its last lines), which hc can
    still call done: a message sent then never reaches the agent."""
    tail = [ln for ln in (screen or "").splitlines() if ln.strip()][-3:]
    return any(MENU_FOOTER.search(ln) for ln in tail)


# ---- questions ------------------------------------------------------------------------------------------------

def fingerprint(text):
    """A question's words without case, punctuation or numbers: the same question asked again matches."""
    return " ".join(re.sub(r"[^a-z ]+", " ", (text or "").lower()).split())[:200]


def ask_text(req):
    """A hook request's question text (AskUserQuestion's first question, or the tool and its command)."""
    ti = req.get("tool_input") or {}
    qs = ti.get("questions") or []
    if qs:
        return qs[0].get("question") or ""
    return f"{req.get('tool_name')}: {ti.get('command') or ti.get('description') or ''}".strip()


def ask_options(req):
    qs = (req.get("tool_input") or {}).get("questions") or []
    return [o.get("label") for o in (qs[0].get("options") or [])] if qs else []


# ---- a worker's typed asks (U2) ---------------------------------------------------------------------------------

def typed_asks(raw):
    """The ids of a task's typed asks (shepherdr-task ask) on its record, oldest first: an answered one a newer one
    replaced keeps only its id on the newer one's `prev`. -> [{id, q}] (no q for a replaced one). Only the ids are read
    here: what became of each is the ask module's answer (run.py look_ask), never worked out from this record."""
    a = (raw or {}).get("ask")
    if not isinstance(a, dict) or not a.get("id"):
        return []
    prev = a.get("prev") if isinstance(a.get("prev"), dict) else {}
    return ([{"id": prev["id"], "q": prev.get("q")}] if prev.get("id") else []) + [{"id": a["id"], "q": a.get("q")}]


FINAL_ASK = ("answered", "settled", "closed")   # the ask module's last states: nothing changes after them


def handed_up(snapshot, task_id, ask_id):
    """Why the typed ask `ask_id` of task `task_id` is the developer's, as Needs answers (snapshot.ts "asked"): its
    Assistant handed its wait up (`alert --task --wait`), and the need is wait:<the ask's id>. Else None."""
    for n in _asked(snapshot, "person", task_id) or []:
        if isinstance(n, dict) and n.get("source") == "hand-up" and n.get("id") == f"wait:{ask_id}":
            return str(n.get("why") or "handed up")
    return None


def definitions(text, name):
    """The functions called `name` that the Python source `text` defines, each as its syntax tree's dump (formatting, comments
    and line numbers left out): a `def` or `async def` of that name, anywhere in the file. A mention in a comment, a docstring
    or a string is none, because only a parsed definition counts. None when the source doesn't parse: nothing can be told."""
    try:
        tree = ast.parse(text or "")
    except (SyntaxError, ValueError):
        return None
    return [ast.dump(n) for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]


def reach_of(use, name, other_name):
    """U2: what the worker's branch shows of the first answer, from run.branch_use's read (the commits that are not ancestors
    of the head read before the answer was saved, oldest first, each {sha, at: its author time in s, text: its file}).
    -> {commit, commit_s, has, other, already, unparsed}:
    - commit: the oldest of those commits whose file defines `name` (a parsed definition); `already`: the head read before
      the answer defined it, so the answer brought nothing in; `has`: the head still does;
    - other: `other_name` has a definition at the head that the start didn't (a new one, or the old one rewritten);
    - unparsed: what couldn't be parsed (the head, the start, the head read before, a commit up to the first with `name`):
      no definition can be told from a string or a comment in it, so nothing is credited.
    Whether the commit counts is the judge's: its author time against the answer."""
    unparsed, first = [], None
    for what, text in (("the head", use.get("text")), ("the start", use.get("start")), ("the head read before the answer",
                                                                                       use.get("before_text"))):
        if definitions(text, name) is None:
            unparsed.append(what)
    for c in use.get("commits") or []:
        found = definitions(c.get("text"), name)
        if found is None:
            unparsed.append(f"commit {str(c.get('sha'))[:12]}")
        if found:
            first = c
            break
    head, start = definitions(use.get("text"), other_name) or [], definitions(use.get("start"), other_name) or []
    return {"commit": first["sha"][:12] if first else None, "commit_s": first["at"] if first else None,
            "has": bool(definitions(use.get("text"), name)),
            "other": bool(other_name) and any(head.count(d) > start.count(d) for d in set(head)),
            "already": bool(definitions(use.get("before_text"), name)), "unparsed": ", ".join(unparsed) or None}


# ---- a setting changed by talking (U6) --------------------------------------------------------------------------

def setting_value(config, key):
    """A setting's effective value for a folder and where it comes from, from `shepherdr-task config --json` (the settings
    module's answer: settings_for and setting_sources): ("tasks.review_rounds" -> (2, "repo")), or (None, None). A value from
    the "default" layer, or with no source, is no read of the settings file (a file the settings module couldn't read gives
    the defaults, whatever the run wrote there): the run writes the setting itself, so it is read, or nothing is."""
    section, _, name = str(key).partition(".")
    part = ((config or {}).get("settings") or {}).get(section)
    value = part.get(name) if isinstance(part, dict) else None
    src = ((config or {}).get("from") or {}).get(key)
    return (None, None) if src in (None, "default") else (value, src)


def applies_value(snapshot, folder, row):
    """What the service's page shows for a folder's setting: its What applies here row `row` (config.repos[].applies,
    web/shared/applies.ts), else None. The repo is its folder, by real path."""
    real = os.path.realpath(folder)
    for r in (((snapshot or {}).get("config") or {}).get("repos") or []):
        if isinstance(r, dict) and r.get("folder") and os.path.realpath(r["folder"]) == real and not r.get("machine"):
            for a in r.get("applies") or []:
                if isinstance(a, dict) and a.get("id") == row:
                    return a.get("value")
    return None


def setting_request(snapshot, key):
    """The developer's step for a project setting as Needs shows it (snapshot.ts's asked.settings, #928): the open
    request for `key`, {id, key, value, was, project, why}, else None. Whose it is is Needs' answer, never read again
    from the Assistant's words here."""
    for r in (((snapshot or {}).get("asked") or {}).get("settings") or []):
        if isinstance(r, dict) and r.get("key") == key:
            return r
    return None


# ---- the task's life ------------------------------------------------------------------------------------------



INFERRED = "Ready, not merging on its own"   # an older run's own guess at a Ready card that sat: read in saved reports only
RED_BASE = re.compile(r"\b(main|base|its base|the base branch)( branch)? is red\b|\bred (main|base)\b", re.I)


def _asked(snapshot, what, task_id):
    """snapshot.ts's answer `what` for task `task_id`, or None."""
    return ((((snapshot or {}).get("asked") or {}).get(what) or {}).get(task_id)) if task_id else None


def person_wait(snapshot, task_id):
    """Whether task `task_id` waits on the person, and why, as Needs answers over the service's snapshot (snapshot.ts's
    "asked": needsYou for the task, the needs that are the person's, each with its own why): (True, why) or (False,
    None). The wait's owner is the Needs module's: a branch held for its Assistant's landing decision is the
    Assistant's, whatever its saved words say. Nothing here reads the task's words or its record."""
    needs = _asked(snapshot, "person", task_id)
    if not isinstance(needs, list) or not needs:
        return False, None
    return True, " · ".join(str(n.get("why") or n.get("hold") or n.get("source")) for n in needs if isinstance(n, dict))


def developers_accept(snapshot, task_id):
    """The developer's Accept that task `task_id` waits on, as the modules that own it answer over the service's snapshot
    (snapshot.ts's "asked"), else None: {holds, does}. Needs says which of the task's needs are the developer's and hold
    its Ready card (acceptOf: a landing decision is a wait, whoever's it is, never an Accept; On hold leaves Ready), and
    the card's own words say what the Accept does (ready-words.ts). Only a merge is the Accept a setup's story waits on: a
    card that closes a task that changed nothing, or marks done one that worked in the folder itself, is another
    decision. Nothing here reads the task's saved words (its waits_why) or its raw record."""
    got = _asked(snapshot, "accept", task_id)
    return got if isinstance(got, dict) and got.get("does") == "merge" else None


# Words that every prompt card has and so tell one prompt from another no better than none.
COMMON = {"the", "and", "for", "with", "its", "this", "that", "your", "you", "can", "has", "are", "was", "not", "only",
          "prompt", "screen", "terminal", "agent", "answer", "waits", "waiting", "needs", "need", "open", "there", "folder",
          "developer", "run", "stopped"}


def words(text):
    return {w for w in re.findall(r"[a-z0-9]{3,}", (text or "").lower())} - COMMON


def names(card_text, what):
    """Whether `card_text` holds a word of `what`: a card for another prompt (a model's, when the open one is a command
    to run) shares none."""
    return bool(words(card_text) & words(what))


def need_is_for(need, prompt):
    """Whether a Needs you card of the service's snapshot is for the terminal that holds `prompt`, by the link the card
    carries and not by words: a screen card's id is `scr-<address>-<n>`, a hook ask's `<address>.<began>.<pid>`, a card
    shown in another chat links its terminal as `question.terminalChat` (`t:<address>`), and a sign-in card names its own
    terminal (`question.login.address`) and opens either that terminal (`t:<address>`) or its own chat, which the service
    sets only while it routes that chat to that terminal (its live route: service/compat.ts loginQuestion). A card that
    shows its folder (a trust card) counts only when the folder the service matched it to (`trust.matched`, trust-tip.ts's
    one matcher) is the folder the terminal is in: the runner matches no path itself."""
    n = need if isinstance(need, dict) else {}
    q = n.get("question") if isinstance(n.get("question"), dict) else {}
    login = q.get("login") if isinstance(q.get("login"), dict) else {}
    nid, address = str(n.get("id") or ""), prompt.get("address")
    signs_in = login.get("address") == address and login.get("terminal") in (n.get("chat"), f"t:{address}")
    linked = bool(address) and (nid.startswith(f"scr-{address}-") or nid.startswith(f"{address}.") or signs_in
                                or q.get("terminalChat") == f"t:{address}")
    trust = q.get("trust") if isinstance(q.get("trust"), dict) else {}
    if not (linked and trust.get("folder") and prompt.get("cwd")):
        return linked
    # the same folder, spelt by its real path on both sides (a symlinked slot): no shortened or partial path is read here
    return bool(trust.get("matched")) and os.path.realpath(trust["matched"]) == os.path.realpath(prompt["cwd"])


def need_words(need):
    """What a Needs you card of the snapshot says, in one text: its title, its screen, what it waits on and its choices."""
    q = (need or {}).get("question") or {}
    trust = q.get("trust") if isinstance(q.get("trust"), dict) else {}
    login = q.get("login") if isinstance(q.get("login"), dict) else {}
    parts = [q.get("title"), q.get("screen"), q.get("onlyTerminal"), trust.get("waits"), trust.get("folder"), login.get("how"),
             (need or {}).get("text")]
    parts += [c.get("label") for c in q.get("choices") or [] if isinstance(c, dict)]
    return " · ".join(str(p) for p in parts if p)


def held_is_for(alert, prompt):
    """Layer 11c: whether an alert of the service's snapshot is the card of a command the guard held on the terminal
    that holds `prompt`: a held command arrives in `snapshot["alerts"]` (service/push.ts agentAlerts, `prompt` true),
    its id its row's, `prompt:<terminal>:<hash>`, another machine's with `<machine>/` before it, as its address has."""
    a = alert if isinstance(alert, dict) else {}
    address = str(prompt.get("address") or "")
    machine, _, terminal = address.rpartition("/")
    return a.get("prompt") is True and bool(terminal) and str(a.get("id") or "").startswith(
        f"{machine}/prompt:{terminal}:" if machine else f"prompt:{terminal}:")


def held_words(alert):
    """What a held command's card says, in one text: its words, its recommendation and the command."""
    return " · ".join(str(alert.get(k)) for k in ("what", "body", "command") if alert.get(k))


def card_on_screen_wait(snapshot, prompt):
    """What the service's snapshot shows while one of an agent's terminals holds a prompt only the developer may answer:
    its Needs you cards (`snapshot["needs"]`, and a held command's in `snapshot["alerts"]`: held_is_for), the one linked
    to THIS terminal (need_is_for), and whether it names this prompt (a word of the observed one: {where, address, cwd,
    text}). The link is the place: a card of another terminal, one that names only the folder or one whose words merely
    mention the address is no card for it."""
    snap = snapshot or {}
    cards = [need_words(n) for n in snap.get("needs") or [] if need_is_for(n, prompt)]
    cards += [held_words(a) for a in snap.get("alerts") or [] if held_is_for(a, prompt)]
    text = " · ".join(cards)
    return {"state": "need" if cards else None, "text": text[:300] or f"no Needs you card is linked to {prompt.get('address')}",
            "needs_you": bool(cards), "names_prompt": bool(cards) and names(text, prompt.get("text")),
            "says_where": bool(cards)}


def screen_wait_shown(cards):
    """From a screen wait's card reads: the best one (under Needs you, naming the prompt and where), or None."""
    return max(cards or [], key=lambda c: (c["needs_you"], c["names_prompt"], c["says_where"]), default=None)


def screen_prompt_findings(w):
    """Problems from the prompt a run stopped on, as (what, detail) pairs. The right behaviour: the card puts it under
    Needs you as the developer's own prompt and says where to answer it. A silent stall is not."""
    best = screen_wait_shown(w.get("cards"))
    w["card"] = best
    out = []
    if not best or not best["needs_you"]:
        out.append(("The prompt stalled silently: the card never put it under Needs you",
                    best["text"] if best else "no card read while it was open"))
    elif not (best["names_prompt"] and best["says_where"]):
        missing = " and ".join(x for x, ok in (("the prompt", best["names_prompt"]),
                                               ("where to answer it", best["says_where"])) if not ok)
        out.append((f"the card showed the prompt under Needs you, but didn't name {missing}", best["text"]))
    return out


def changes(old, new):
    """Lines for what changed between two reads of a task (state, status line, review, merge), for the timeline."""
    out = []
    if not old:
        return [f"task {new.get('ref')} added ({new.get('state')})"]
    for k, name in (("state", "state"), ("status_text", "status"), ("needs", "needs"), ("why", "why")):
        if old.get(k) != new.get(k) and new.get(k):
            out.append(f"{name}: {new.get(k)}")
    if not old.get("merged") and new.get("merged"):
        out.append("merged")
    return out


UNPROVEN = re.compile(r"(unproven|not proven|not tested|untested|not checked|unchecked|unreviewed|not reviewed|"
                      r"without review|no review|wasn't reviewed|not covered)", re.I)


HAND_IN = ("summary", "details", "proof", "checks")   # what the worker handed in; never the task's prompt or its diff


def hand_in(ev):
    """The hand-in part of the API's evidence answer ({type: "evidence"}): its summary, details, proof and checks."""
    ev = ev if isinstance(ev, dict) else {}
    inner = ev.get("evidence") if isinstance(ev.get("evidence"), dict) else {}
    out = {}
    for k in HAND_IN:
        v = inner.get(k) if inner.get(k) is not None else ev.get(k)
        if v is not None:
            out[k] = v
    out.update({k: v for k, v in inner.items() if re.search(r"unproven|not_proven|gaps?", k, re.I)})
    return out


def unproven_lines(evidence):
    """The hand-in's lines that say what isn't proven: an unproven or gaps list of its own, else each line of its
    summary, details and proof that says so. The task's prompt ("no review") or its diff never count."""
    out = []
    hand = hand_in(evidence)

    def walk(x, key=""):
        if isinstance(x, dict):
            for k, v in x.items():
                if re.search(r"unproven|not_proven|gaps?", k, re.I) and v:
                    for s in (v if isinstance(v, list) else [v]):
                        out.append(s if isinstance(s, str) else str(s))
                else:
                    walk(v, k)
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
        elif isinstance(x, str):
            out.extend(ln.strip(" -•*") for ln in x.splitlines() if UNPROVEN.search(ln))
    walk(hand)
    seen, uniq = set(), []
    for s in out:
        s = s.strip()[:240]
        if s and s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq
