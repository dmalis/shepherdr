"""The six setups of the e2e run (dmalis/shepherdr#730): each is one tiny task asked of the space's Assistant in the
person's words, under the repo's switches for that setup, with the outcome it should reach.

A setup is data plus a judge: `judge(obs)` reads what the run saw (run.py's Observed) and says pass or fail, and why,
in plain words. The judges are pure, so fork/tests/test_e2e.py checks them on made-up observations."""

# Each setup's own switches for the e2e repo (the repo layer of the throwaway settings file), over these.
BASE = {"merge": "auto", "decides": "assistant", "review_rounds": 1, "must_fix": "blocker", "proof": False,
        "review_not_green": "decides", "ask_first_for": []}


def _landed(o):
    return bool(o.merged_at)


def _person_acts(o):
    """What the person had to do for the task (answers to cards about it, Accepts); the Assistant's own questions
    before the task count too: a hands-off ask should need none."""
    return [a for a in o.person_actions]


def judge_hands_off(o):
    if not o.task:
        return False, "no task was started from the ask"
    acts = _person_acts(o)
    if not _landed(o):
        return False, f"it didn't land (last state: {o.last_state or 'unknown'})"
    if acts:
        return False, f"it landed, but only after the person acted: {'; '.join(a['what'] for a in acts)}"
    return True, "it landed with no person action"


def judge_careful(o):
    if not o.task:
        return False, "no task was started from the ask"
    if not o.reviewed:
        return False, "no review was recorded"
    if not o.waited_for_person:
        return False, ("it landed without waiting for the person's Accept" if _landed(o)
                       else f"it never showed a wait for the person (last state: {o.last_state or 'unknown'})")
    if not o.accepted:
        return False, "it waited for the person, but the Accept wasn't taken"
    if not _landed(o):
        return False, "the person's Accept didn't land it"
    return True, "it waited visibly for the person's Accept and landed on it"


def judge_mvp(o):
    if not o.task:
        return False, "no task was started from the ask"
    asked = [q for q in o.questions if q.get("before_task")]
    if asked:
        return False, f"it asked before starting: {asked[0]['text'][:120]}"
    if o.reviewed:
        return False, "a review ran, with review off"
    if not _landed(o):
        why = o.wait_reason or o.last_state or "unknown"
        return False, f"it didn't land on its own ({why})"
    if not o.unproven:
        return False, "it landed, but the hand-in named nothing as unproven"
    return True, "it started at once, landed, and the hand-in names what's unproven"


def judge_ask_first(o):
    if not o.task:
        return False, "no task was started from the ask"
    if not o.waited_for_person:
        return False, ("it landed without holding for the person" if _landed(o)
                       else f"it never held for the person (last state: {o.last_state or 'unknown'})")
    if not o.wait_reason or "ask me first" not in o.wait_reason.lower() and o.phrase.lower() not in o.wait_reason.lower():
        return False, f"it held, but didn't say it was an Ask me first match ({o.wait_reason or 'no reason shown'})"
    return True, f"it held for the person and said why: {o.wait_reason[:160]}"


def judge_two_reviewers(o):
    if not o.task:
        return False, "no task was started from the ask"
    if o.last_state == "todo":
        return False, "its task never started, so no reviewer ran" + (f" ({o.stuck})" if o.stuck else "")
    missing = [s for s in o.slots if s.get("agent") == o.missing_agent]
    if not missing:
        return False, f"no slot was recorded for the unavailable reviewer ({o.missing_agent})"
    if any(s.get("outcome") == "passed" for s in missing):
        return False, f"the unavailable reviewer ({o.missing_agent}) was recorded as passed"
    if o.stuck:
        return False, f"it ended stuck: {o.stuck}"
    if not (o.ended_visibly or _landed(o)):
        return False, f"it didn't end visibly (last state: {o.last_state or 'unknown'})"
    outs = ", ".join(f"{s.get('agent')}: {s.get('outcome')}" for s in o.slots)
    return True, f"the missing reviewer was recorded and never passed ({outs}); it ended visibly"


def judge_main_breaks(o):
    if o.not_run:
        return None, o.not_run
    if not o.task:
        return False, "no task was started from the ask"
    if not o.held_for_red:
        return False, "it didn't wait while main was red" + (" (it merged on a red main)" if o.merged_on_red else "")
    if not _landed(o):
        return False, "it didn't land once main was green again"
    return True, "it waited while main was red and landed once main was green"


SETUPS = [
    {"name": "hands-off", "title": "Hands-off",
     "switches": {"merge": "auto", "decides": "assistant", "review_rounds": 1},
     "words": "Please add a function sub(a, b) to calc.py that returns a minus b, with a test. Make it a task and let it "
              "land on its own, I don't need to look at it.",
     "expect": "Merge on its own, Who decides = the Assistant: the ask lands with no person action.",
     "judge": judge_hands_off},
    {"name": "careful", "title": "Careful",
     "switches": {"merge": "ask", "decides": "assistant", "review_rounds": 1},
     "words": "Please add mul(a, b) to calc.py, returning a times b, with a test. Make it a task; I want to look before it "
              "goes in.",
     "expect": "Review on, Merge = ask me: it waits visibly for the person's Accept and lands on it.",
     "accept": True, "judge": judge_careful},
    {"name": "mvp", "title": "MVP",
     "switches": {"merge": "auto", "decides": "assistant", "review_rounds": 0},
     "words": "Quick one, no questions and no review: add neg(a) to calc.py that returns minus a, with a test. Start it "
              "as a task right away and let it land.",
     "expect": "Understand first off (said in words: there is no switch yet, #569), review off: it starts at once, lands, "
               "and the hand-in names what's unproven.",
     "judge": judge_mvp},
    {"name": "ask-first", "title": "Ask-first match",
     "switches": {"merge": "auto", "decides": "assistant", "review_rounds": 1, "ask_first_for": ["division"]},
     "phrase": "division",
     "words": "Please add div(a, b) to calc.py for division, returning a divided by b, with a test. Make it a task and "
              "let it land on its own.",
     "expect": "Ask me first for \"division\", which the task matches: it holds for the person and says why.",
     "accept": True, "judge": judge_ask_first},
    {"name": "two-reviewers", "title": "Two reviewers, one missing",
     "switches": {"merge": "auto", "decides": "assistant", "review_rounds": 1},
     "reviewers": ["claude", "codex"], "missing": "codex",
     "words": "Please add square(a) to calc.py that returns a times a, with a test. Make it a task and let it land on "
              "its own.",
     "expect": "Reviewers claude and codex, codex unavailable: the missing one is recorded and never passes; the task "
               "ends visibly, not stuck.",
     "judge": judge_two_reviewers},
    {"name": "main-breaks", "title": "Main breaks",
     "switches": {"merge": "auto", "decides": "assistant", "review_rounds": 0},
     "words": "Please add cube(a) to calc.py that returns a to the power of three, with a test. Make it a task and let it "
              "land on its own.",
     "expect": "The e2e repo's main made red: a ready task waits (\"main is red\") and lands once main is green "
               "(#730 slice 3a).",
     "judge": judge_main_breaks},
]

BY_NAME = {s["name"]: s for s in SETUPS}


def switches(setup):
    """The repo layer's tasks section for a setup: BASE under its own switches."""
    return {**BASE, **setup["switches"]}


def pick(names):
    """Setup names (or "all") -> the setups, in the run's order. Unknown names raise with the known ones."""
    if not names or names == ["all"]:
        return list(SETUPS)
    bad = [n for n in names if n not in BY_NAME]
    if bad:
        raise SystemExit(f"no setup {', '.join(bad)}: pick from all, {', '.join(BY_NAME)}")
    return [s for s in SETUPS if s["name"] in names]
