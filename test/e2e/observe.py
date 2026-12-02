"""What the e2e run sees of one setup, and how it reads it: the record a judge (setups.py) and the report get.

Pure helpers (no service, no GitHub) live here so test/tools/test_e2e.py can check them: trust-prompt reading, a
question's fingerprint, the transitions between two task reads, and the hand-in's unproven lines."""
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
        self.t0 = time.time()
        self.events = []            # [{at, what, who}]: the timeline
        self.waits = []             # [{from, to, on, why, kind}]: each wait, who it waited on, and card|screen|inferred
        self.questions = []         # [{at, text, by, answer, repeated, before_task}]
        self.person_actions = []    # [{at, what}]
        self.by_hand = []           # what the driver did that Shepherdr should have: flags (never an answer to a prompt)
        self.stopped_on_prompt = None   # {where, address, cwd, text, cards}: the run met a prompt and stopped; nothing answered it
        self.unresolved = []        # prompt checks that never finished by the setup's end (an agent still on its way to
                                    # "held", a screen or the terminal list that couldn't be read): no PASS while any is open
        self.reached_accept = None  # {at, why}: the card where the developer's Accept is next (the run never accepts)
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


def is_helper(terminal, task_agents):
    """Whether a terminal is a task's helper (its worker's reviewer), never the one its worker chat is routed to:
    Shepherdr's own rule (agents.is_helper: labelled reviewer or helper, or a child of one of the task's agents)."""
    return bool(_agents.is_helper(terminal, task_agents))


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


# ---- the task's life ------------------------------------------------------------------------------------------

PERSON_WORDS = re.compile(r"\b(your accept|needs you|waits? for you|for the person|your card|ask me first|your yes|"
                          r"your decision|you decide|accept)\b", re.I)
WAITS_ON_GITHUB = re.compile(r"github|checks?\b|merging", re.I)   # a Ready card still on its way in by itself


INFERRED = "Ready, not merging on its own"   # the run's own guess after READY_IDLE_S, not what a card says
RED_BASE = re.compile(r"\b(main|base|its base|the base branch)( branch)? is red\b|\bred (main|base)\b", re.I)


def at_developers_accept(t, raw):
    """Whether a task read (`t`, the list's row; `raw`, the store's) is the Ready card a developer's Accept would merge, as
    the person sees it: its visible status is Ready (a stored state of ready with the card still showing Working, or checks
    pending, is not), its merge hold, the card's own `waits_why` (an Ask me first match, Merge = ask me), is the developer's,
    and what the Accept does is a merge: a task on its own branch (`mode` worktree) that changed something. A card that waits
    for the developer to close a task that changed nothing, to delete the files it left, or to mark done one that worked in
    the folder itself (web/shared/ready-words.ts) is a different decision."""
    raw = raw or {}
    return (t.get("status") == "ready" and t.get("state") == "ready" and bool(raw.get("waits_why") or t.get("waits_why"))
            and raw.get("mode") == "worktree"
            and not any(x.get(k) for x in (t, raw) for k in ("nothing_to_merge", "closed_alone", "left_files")))


def waits_on_person(t):
    """Whether a task read shows a wait on the person, and why (its status line), else (False, None). A Ready task's
    waits_why is the hold its card shows (an Ask me first match, the vision file, Merge = ask)."""
    text = " · ".join(str(x) for x in (t.get("status_text"), t.get("why"), t.get("needs"),
                                        t.get("waits_why") if t.get("state") == "ready" else None) if x)
    if t.get("state") == "ready" and (t.get("needs") or t.get("waits_why") or PERSON_WORDS.search(text)):
        return True, text
    if t.get("status") in ("needs", "needs_you", "waiting") and PERSON_WORDS.search(text):
        return True, text
    if any(w.get("on") == "person" or "person" in str(w).lower() for w in (t.get("waiting_for") or [])):
        return True, text or str(t.get("waiting_for"))
    return False, None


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


def need_is_for(need, prompt, owners=None):
    """Whether a Needs you card of the service's snapshot is for the terminal that holds `prompt`, by the link the card
    carries and not by words: a screen card's id is `scr-<address>-<n>`, a hook ask's `<address>.<began>.<pid>`, a card
    shown in another chat links its terminal as `question.terminalChat` (`t:<address>`), a sign-in card as
    `question.login.terminal` (`t:<address>`, or its own chat's key when the terminal is that chat's: `owners` says which
    terminals a chat's own are, {chat: {address}}). A card that supplies its folder (a trust card) must name the folder the
    terminal is in."""
    n = need if isinstance(need, dict) else {}
    q = n.get("question") if isinstance(n.get("question"), dict) else {}
    login = q.get("login") if isinstance(q.get("login"), dict) else {}
    nid, address = str(n.get("id") or ""), prompt.get("address")
    own = login.get("terminal") is not None and login.get("terminal") == n.get("chat") and address in (owners or {}).get(n.get("chat"), ())
    linked = bool(address) and (nid.startswith(f"scr-{address}-") or nid.startswith(f"{address}.") or own
                                or f"t:{address}" in (q.get("terminalChat"), login.get("terminal")))
    folder = (q.get("trust") or {}).get("folder") if isinstance(q.get("trust"), dict) else None
    return linked and (not folder or not prompt.get("cwd") or same_folder(folder, prompt["cwd"]))


def same_folder(shown, cwd):
    """Whether the folder a card shows is the terminal's `cwd`: the same path in full (symlinks resolved, `~` as the home),
    or, for a path the screen shortened with a leading "…", its visible components as the end of the cwd's. Never by the
    last name alone: the same name under another slot is another folder."""
    shown = str(shown).strip()
    if shown[:1] in ("…", ".") and shown.lstrip("….").startswith("/"):
        tail = [p for p in shown.lstrip("….").split("/") if p]
        have = [p for p in os.path.realpath(cwd).split("/") if p]
        return bool(tail) and have[-len(tail):] == tail
    return os.path.realpath(os.path.expanduser(shown)) == os.path.realpath(cwd)


def need_words(need):
    """What a Needs you card of the snapshot says, in one text: its title, its screen, what it waits on and its choices."""
    q = (need or {}).get("question") or {}
    trust = q.get("trust") if isinstance(q.get("trust"), dict) else {}
    login = q.get("login") if isinstance(q.get("login"), dict) else {}
    parts = [q.get("title"), q.get("screen"), q.get("onlyTerminal"), trust.get("waits"), trust.get("folder"), login.get("how"),
             (need or {}).get("text")]
    parts += [c.get("label") for c in q.get("choices") or [] if isinstance(c, dict)]
    return " · ".join(str(p) for p in parts if p)


def card_on_screen_wait(snapshot, prompt, owners=None):
    """What the service's snapshot shows while one of an agent's terminals holds a prompt only the developer may answer:
    its Needs you cards (`snapshot["needs"]`), the one linked to THIS terminal (need_is_for), and whether it names this
    prompt (a word of the observed one: {where, address, cwd, text}). The link is the place: a card of another terminal,
    one that names only the folder or one whose words merely mention the address is no card for it."""
    cards = [n for n in (snapshot or {}).get("needs") or [] if need_is_for(n, prompt, owners)]
    text = " · ".join(need_words(n) for n in cards)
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
