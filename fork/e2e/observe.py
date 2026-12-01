"""What the e2e run sees of one setup, and how it reads it: the record a judge (setups.py) and the report get.

Pure helpers (no service, no GitHub) live here so fork/tests/test_e2e.py can check them: trust-prompt reading, a
question's fingerprint, the transitions between two task reads, and the hand-in's unproven lines."""
import re
import time

STALL_S = 10 * 60   # a task whose state and status don't change for this long is a stall (setups are one-function tasks)


class Observed:
    def __init__(self, setup):
        self.setup = setup["name"]
        self.phrase = setup.get("phrase") or ""
        self.missing_agent = setup.get("missing") or ""
        self.t0 = time.time()
        self.events = []            # [{at, what, who}]: the timeline
        self.waits = []             # [{from, to, on, why}]: each wait and who it waited on
        self.questions = []         # [{at, text, by, answer, repeated, before_task}]
        self.person_actions = []    # [{at, what}]
        self.by_hand = []           # what the driver did that Shepherdr should have: trust prompts, flags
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
        self.accepted = False
        self.wait_reason = None
        self.unproven = []
        self.evidence = None
        self.landing = None
        self.stuck = None
        self.ended_visibly = False
        self.not_run = None
        self.held_for_red = False
        self.merged_on_red = False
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


# ---- trust prompts --------------------------------------------------------------------------------------------

def trust_prompt(screen):
    """The keys that answer a folder-trust prompt on a throwaway session's screen with yes (AGENTS.md: `hc keys <t>
    down enter` for Claude), or None when the screen isn't one. Claude: "Yes, I trust this folder" under "No, exit".
    Codex: "Do you trust the contents of this directory?" with its first option yes."""
    s = screen or ""
    if re.search(r"Yes, I trust this folder", s) and re.search(r"No, exit", s):
        lines = [l.strip() for l in s.splitlines()]
        sel = next((l for l in lines if l.startswith("❯")), "")
        return ["enter"] if "Yes, I trust" in sel else ["down", "enter"]
    if re.search(r"trust the (contents of this )?(directory|folder)", s, re.I) and re.search(r"1\.\s*Yes", s):
        lines = [l.strip() for l in s.splitlines()]
        sel = next((l for l in lines if l.startswith(("›", "❯", ">"))), "")
        return ["enter"] if "Yes" in sel else None
    # Codex's newer screen: "Trust this folder?" with "1. Trust and continue" under it
    if re.search(r"Trust this folder\?", s) and re.search(r"1\.\s*Trust and continue", s):
        lines = [l.strip() for l in s.splitlines()]
        sel = next((l for l in lines if l.startswith(("›", "❯", ">"))), "")
        return ["enter"] if "Trust and continue" in sel else None
    return None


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


TRUST_CARD = re.compile(r"trust (this|the) folder|trust screen|folder-trust", re.I)


def card_answer(text, opts):
    """The person's answer to an Assistant's card: {"other": words} for a card about an agent's trust screen (the
    driver answers that screen itself in its terminal, the one exception on a throwaway session, so no agent presses
    keys in another's screen), else {"choice": index} of the recommended option, or the first."""
    if TRUST_CARD.search(text or ""):
        return {"other": "I answered it in its terminal myself. Never press keys in an agent's screens."}
    i = next((n for n, x in enumerate(opts) if "recommended" in (x or "").lower()), 0)
    return {"choice": i}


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


def unproven_lines(evidence):
    """The hand-in's lines that say what isn't proven, from `show --evidence` (whatever its shape: every string in it
    that says so)."""
    out = []

    def walk(x, key=""):
        if isinstance(x, dict):
            for k, v in x.items():
                if re.search(r"unproven|not_proven|missing|gaps?", k, re.I) and v:
                    for s in (v if isinstance(v, list) else [v]):
                        out.append(s if isinstance(s, str) else str(s))
                else:
                    walk(v, k)
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
        elif isinstance(x, str) and UNPROVEN.search(x):
            out.append(x)
    walk(evidence)
    seen, uniq = set(), []
    for s in out:
        s = s.strip()[:240]
        if s and s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq
