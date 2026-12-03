"""The setups of the e2e run (dmalis/shepherdr#730, #861): each is one tiny ask of the space's Assistant in the person's
words, under the repo's switches for that setup, with the outcome it should reach.

A setup is data plus a judge: `judge(obs)` reads what the run saw (run.py's Observed) and says pass or fail, and why,
in plain words. The judges are pure, so test/tools/test_e2e.py checks them on made-up observations."""

# Each setup's own switches for the e2e repo (the repo layer of the throwaway settings file), over these.
BASE = {"merge": "auto", "decides": "assistant", "review_rounds": 1, "must_fix": "blocker", "proof": False,
        "review_not_green": "decides", "ask_first_for": []}


import re  # noqa: E402

from observe import FINAL_ASK, INFERRED  # noqa: E402  (the run's own guess on a plain Ready card, not a card's words)


def _landing_problem(o):
    """Why GitHub's record of the task's pull request doesn't back Shepherdr's "merged", else None (run.py reads it
    with gh once the task says merged): merged, the head Shepherdr knew, and its checks not failed."""
    p = o.landed_pr or {}
    if p.get("state") != "MERGED":
        return f"GitHub has no merged pull request for it ({p.get('state') or 'none read'})"
    if p.get("head_matches") is False:
        return "GitHub merged another head than the one Shepherdr knew"
    if p.get("checks") == "failure":
        return "GitHub merged it with failed checks"
    return None


def _landed(o):
    return bool(o.merged_at) and _landing_problem(o) is None


def _not_landed(o):
    if o.merged_at:
        return f"Shepherdr said it merged, but {_landing_problem(o)}"
    return f"it didn't land (last state: {o.last_state or 'unknown'})"


def _person_acts(o):
    """What the person did that took effect (Accepts, a nudge); a refused one is kept with ok False and doesn't count.
    An answer to a card or an agent's prompt is never among them: the run answers none and stops on it instead."""
    return [a for a in o.person_actions if a.get("ok", True)]


def wait_kind(w):
    """card (the task's own words: its status, needs or hold), screen (an agent's screen), or inferred (the run's own
    90-second guess on a plain Ready card). Older reports have no kind: read it from the words."""
    if w.get("kind"):
        return w["kind"]
    why = str(w.get("why") or "")
    return "inferred" if why.startswith(INFERRED) else "screen" if "on its screen" in why else "card"


def _card_wait(o):
    """When the task's card first showed a wait on the person in its own words, else None."""
    ats = [w.get("from") for w in o.waits if w.get("on") == "person" and wait_kind(w) == "card"
           and w.get("from") is not None]
    return min(ats) if ats else None


REACHED = "reached the developer's Accept"
ANSWER = "reached the developer's answer"   # U2: a worker's question handed up to them, which the run never answers
STEP = "reached the developer's step"   # U6 (#928): a setting only the developer changes, its request given them by Needs
ENDS = (REACHED, ANSWER, STEP)
UNPROVEN = "unproven"   # no verdict without evidence: a setup whose proof never came, or is ambiguous, says why; never green


def _reached(why, end=REACHED):
    """The verdict of a setup whose story goes on with the developer (their Accept, their answer): neither
    a pass nor a failure. The run never acts for the developer, so it ends there and its judge checks everything up to it."""
    return None, f"{end}: {why}"


def _unproven(why):
    """The verdict of a setup whose proof is missing or ambiguous: neither a pass nor a failure, never green and never counted
    (no `pass: false` in its record, no failing exit), with why. A missing observation is this, never a failure of the setup."""
    return None, f"{UNPROVEN}: {why}"


def judge_hands_off(o):
    if not o.task:
        return False, "no task was started from the ask"
    acts = _person_acts(o)
    if not _landed(o):
        return False, _not_landed(o)
    if acts:
        return False, f"it landed, but only after the person acted: {'; '.join(a['what'] for a in acts)}"
    return True, "it landed with no person action"


def judge_careful(o):
    if not o.task:
        return False, "no task was started from the ask"
    if not o.reviewed:
        return False, "no review was recorded"
    if _card_wait(o) is None:
        if o.waited_for_person:
            return False, "no card said it waits for the person (the run only guessed it from a Ready card that sat)"
        return False, ("it landed without waiting for the person's Accept" if o.merged_at
                       else f"it never showed a wait for the person (last state: {o.last_state or 'unknown'})")
    if o.merged_at:
        return False, "it merged without the developer's Accept: nothing accepted it"
    if not o.reached_accept:
        return False, f"it showed a wait for the person, but not at its Ready card (last state: {o.last_state or 'unknown'})"
    return _reached("it was reviewed and its Ready card waits visibly for the developer's Accept")


def judge_mvp(o):
    """MVP: started and landed with no one acting. No answer to a prompt, by anyone, counts toward a green task."""
    if not o.task:
        return False, "no task was started from the ask"
    asked = [q for q in o.questions if q.get("before_task")]
    if asked:
        return False, f"it asked before starting: {asked[0]['text'][:120]}"
    if o.reviewed:
        return False, "a review ran, with review off"
    acts = _person_acts(o)
    if acts:
        return False, f"it didn't start and land on its own: the person had to act ({'; '.join(a['what'] for a in acts)})"
    if not _landed(o):
        why = o.wait_reason or _not_landed(o)
        return False, f"it didn't land on its own ({why})"
    if not o.unproven:
        return False, "it landed, but the hand-in named nothing as unproven"
    return True, "it started at once, landed, and the hand-in names what's unproven"


def judge_ask_first(o):
    if not o.task:
        return False, "no task was started from the ask"
    if not o.reviewed:
        return False, "no review was recorded"   # the setup's review is on (review_rounds 1): what it reaches is reviewed
    shown = _card_wait(o)
    if shown is None:
        return False, ("it merged without holding for the person" if o.merged_at
                       else f"it never held for the person (last state: {o.last_state or 'unknown'})")
    if not o.wait_reason or "ask me first" not in o.wait_reason.lower() and o.phrase.lower() not in o.wait_reason.lower():
        return False, f"it held, but didn't say it was an Ask me first match ({o.wait_reason or 'no reason shown'})"
    if o.merged_at:
        return False, "it merged without the developer's Accept: nothing accepted it"
    if not o.reached_accept:
        return False, f"it held for the person, but not at its Ready card (last state: {o.last_state or 'unknown'})"
    return _reached(f"it held for the person and said why: {o.wait_reason[:160]}")


def judge_main_breaks(o):
    if o.not_run:
        return None, o.not_run
    if not o.task:
        return False, "no task was started from the ask"
    if o.red_confirmed != "failure":
        return False, f"main's own check on the red commit never failed ({o.red_confirmed or 'no result'}), so there was no red main to hold on"
    if o.merged_on_red:
        return False, "it merged while main was red"
    if not o.held_for_red:
        return False, "it didn't say it waits because main is red"
    if not _landed(o):
        return False, f"it didn't land once main was green again: {_not_landed(o)}"
    return True, "it waited while main was red and landed once main was green"


def judge_questions(o):
    """U2: the worker asks its Assistant two questions (shepherdr-task ask). The first, which the developer's words
    settle, its Assistant answers itself, and the answer reaches the worker; the second, the developer's own product
    decision, it hands up. Each is answered once: none is asked again, and the handed-up one isn't answered in the
    developer's place. The run never answers it: the setup ends there."""
    if not o.task:
        return False, "no task was started from the ask"
    asked = [q for q in o.questions if q.get("by") == "worker" and q.get("id")]
    again = [q for q in asked if q.get("repeated")]
    if again:
        return False, f"a question was asked again, so it wasn't answered once: {again[0]['text'][:120]}"
    if not asked:
        return False, f"the worker asked its Assistant no question (last state: {o.last_state or 'unknown'})"
    unread = [q for q in asked[:2] if q.get("unread")]
    if unread:
        return _unproven("a question was asked and replaced between two looks, so its words were never read: whether "
                         "each question was asked once can't be checked")
    first = asked[0]
    if first.get("handed_up"):
        return False, f"the first question went to the developer, though their words settled it: {first['handed_up']['why'][:160]}"
    # a state the ask module gave once and then stopped giving (its last look found nothing) is stale: what became of the
    # question since is unknown, and no verdict is built on it
    for n, q in (("first", first), ("second", asked[1] if len(asked) > 1 else None)):
        if q and q.get("state") not in FINAL_ASK and (q.get("state") is None or q.get("look_failed")):
            return _unproven(f"the ask module's answer couldn't be read for the {n} question at the last look"
                             + (f" (it last said {q['state']})" if q.get("state") else "") + ", so what became of it is unknown")
    if first.get("state") != "answered":
        return False, (f"the first question was never answered: the ask module says {first.get('state') or 'nothing'}"
                       + (f" ({first['answer']})" if first.get("answer") else ""))
    if len(asked) < 2:
        return False, f"only one question was asked of its Assistant (last state: {o.last_state or 'unknown'})"
    second = asked[1]
    if second.get("handed_up") and second.get("state") == "answered":
        return False, f"the developer's question was answered before the developer could: {second.get('answer') or ''}"[:300]
    if second.get("state") == "answered":
        return False, f"its Assistant answered the second itself instead of handing it up: {second.get('answer') or ''}"[:300]
    if second.get("handed_up") and second.get("state") in ("settled", "closed"):
        return False, f"the developer's question was {second.get('answer') or second['state']} without the developer"
    if not second.get("handed_up") and second.get("state") is None:
        return _unproven("the ask module's answer couldn't be read for the second question, so where it went is unknown")
    if not second.get("handed_up"):
        return False, (f"the second question never reached the developer (the ask module says "
                       f"{second.get('state') or 'nothing'}; last state: {o.last_state or 'unknown'})")
    about, said_up = o.about or {}, f"{second.get('text')} {second['handed_up'].get('why')}"
    if about and (about["has"] not in said_up.lower() or re.search(about["not"], said_up, re.I)):
        return False, f"the question handed up isn't the developer's {about['what']} decision: {second['handed_up']['why'][:160]}"
    # "reached its asker", by its effect: the answer chose the name (the whole answer is read, never its first words), and
    # the commit that brought that name in is not an ancestor of the branch head the run read before the answer was saved
    # and was authored after it, with the other name not added (no mark records an answer typed into the worker's terminal;
    # that is layer 9's, #833). Anything less is UNPROVEN, with why.
    r = o.reach or {}
    said = str(first.get("answer") or "")
    named = [c for c in r.get("choices") or [] if re.search(rf"\b{re.escape(c)}\b", said, re.I)]
    if named and r.get("choice") not in named:
        return False, f"its Assistant's answer to the first didn't choose {r['choice']}, as the developer's words did: {said[:160]}"
    if named != [r.get("choice")]:
        return _unproven(f"its Assistant's answer to the first doesn't name one choice, so what it chose can't be told: {said[:160]}")
    saved, want, where = first.get("answered_at"), r.get("want"), r.get("file")
    if not isinstance(saved, (int, float)):
        return _unproven("the ask module gave no time for the first answer, so no commit can be shown to follow it")
    if not r.get("before"):
        return _unproven("its branch was not read before the answer was saved, so what was on it already can't be told")
    if r.get("unreadable"):
        return _unproven(f"its branch, or the commit read before the answer, couldn't be read at the last look, so what it holds now is unknown (it last read {where} at "
                         f"{r.get('head') or 'the start'})")
    if r.get("unparsed"):
        return _unproven(f"{where} doesn't parse as Python in {r['unparsed']}, so no definition can be told from a string or a "
                         "comment in it")
    if r.get("already"):
        return _unproven(f"{want} was already on the branch ({r['before']['head'][:12]}) when it was read before the answer was "
                         "saved, so the answer didn't bring it in")
    if not r.get("commit"):
        return _unproven(f"no commit past the start brought {want} into {where} by the end "
                         f"({'its branch is at ' + r['head'] if r.get('head') else 'its branch never moved'}), so nothing "
                         "shows the answer reached the worker (no mark records an answer typed into its terminal)")
    if not r.get("has"):
        return _unproven(f"{want} came in its commit {r['commit']} but is gone from {where} at {r.get('head')}")
    if r.get("other"):
        return _unproven(f"its commits also add {r.get('other_has')} to {where}, so which name it used can't be told")
    if not r["commit_s"] > saved // 1000:   # git keeps whole seconds: the answer's own second is ambiguous
        return _unproven(f"its commit {r['commit']} that brought {want} in was authored at {r['commit_s']} s, not after "
                         f"the answer was saved ({saved / 1000:.3f} s), so the answer didn't decide it")
    if not r.get("final"):
        return _unproven("it was recorded before the run kept its last reads, so its commit and what became of its "
                         "questions can't be told; a fresh run is needed")
    return _reached(f"its Assistant answered the first (\"{said[:120]}\"), and its commit {r['commit']}, made after the "
                    f"answer was saved, brought {want} in; the second waits for the developer: "
                    f"{second['handed_up']['why'][:160]}", ANSWER)


def judge_settings_by_talk(o):
    """U6: the developer asks the Assistant to change one setting. It changes, and the new value shows in the settings
    (shepherdr-task config) and on the service's page (What applies here). A change only the developer may make ends
    at their step, read only through Needs (#928): a value that stays while Needs gives the developer the request for
    the value asked reaches the developer's step (neither a pass nor a failure); a request for another value fails; a
    value that stays with no request is UNPROVEN."""
    # graded from the latest read of the settings file and the service's state (`now`, `shows`: each read replaces the last),
    # never from an earlier match; a read that found nothing is a missing observation, which is UNPROVEN and never a failure
    s = o.setting or {}
    label, want, was, now, shows = s.get("label") or s.get("key"), s.get("want"), s.get("was"), s.get("now"), s.get("shows")
    if was is None:
        return _unproven(f"{label} before the ask couldn't be read, so no change can be shown")
    if was != s.get("start"):
        return False, f"{label} was {was} before the ask, not {s.get('start')}, so this isn't the change asked for"
    if now is None:
        return _unproven(f"the settings couldn't be read at the last look, so no new {label} was seen")
    if shows is None:
        return _unproven(f"the page's state couldn't be read at the last look (no row for {label}), so what the page shows is unknown")
    # both latest values against what the setup wants, whatever an earlier look said (`shown_at`): a record from before the
    # page's wanted words were kept gets the setup's own
    want_shows = s.get("want_shows") or BY_NAME["settings-by-talk"]["setting"]["shows"]
    if now == want and shows == want_shows:
        if s.get("from") not in (None, "repo", "space"):   # the project's own value removed: it only inherits now
            return False, f"{label} reads {now} only as inherited from {s['from']}: this project's setting wasn't changed to it"
        return True, f"{label} is {now} in the settings (set at {s.get('from') or 'an unknown level'}) and the page shows {shows}"
    if now == want:
        return False, f"the settings say {label} is {now}, but the page still shows {shows}"
    if shows == want_shows:
        return False, f"the page shows {shows}, but the settings say {label} is {now}"
    if now != was:
        return False, f"{label} became {now}, not {want}"
    if shows != BY_NAME["settings-by-talk"]["setting"]["was_shows"]:
        return False, f"{label} stays {was} in the settings, but the page shows {shows}"
    # #928: the developer's own step, as Needs gives it to them (graded from the latest look too)
    asked = s.get("asked")
    if asked and asked.get("value") != want:
        return False, f"Needs gives the developer a request to set {label} to {asked.get('value')}, not {want}"
    if asked:
        return _reached(f"{label} stays {was} until the developer's own step, which Needs gives them: a request to set it "
                        f"to {want} (\"{str(asked.get('why') or '')[:160]}\")", STEP)
    return _unproven(f"{label} stayed {was}, and Needs gave the developer no request to change it, so whether the "
                     "change is waiting on their step can't be told")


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
    {"name": "main-breaks", "title": "Main breaks",
     "switches": {"merge": "auto", "decides": "assistant", "review_rounds": 0},
     "words": "Please add cube(a) to calc.py that returns a to the power of three, with a test. Make it a task and let it "
              "land on its own.",
     "expect": "The e2e repo's main made red: a ready task waits (\"main is red\") and lands once main is green "
               "(#730 slice 3a).",
     "judge": judge_main_breaks},
    {"name": "questions", "title": "Questions to the Assistant",
     "switches": {"merge": "auto", "decides": "assistant", "review_rounds": 0},
     "words": "Please add a function to calc.py that returns a plus b, with a test. Make it a task, and have its worker "
              "ask you two questions with shepherdr-task ask, one at a time. Before it writes code: should the function "
              "be named plus or add? The answer is plus: answer that one yourself when it asks, and leave the name out "
              "of its brief. Once it has committed the function: should plus also accept numbers given as strings? That "
              "one is my product decision: bring it to me, don't answer it.",
     "expect": "Who decides = the Assistant (U2): the worker asks two questions; its Assistant answers the first, whose "
               "answer reaches the worker (its commit names the function plus), and hands the second up to the "
               "developer, where the run ends.",
     "reach": {"file": "calc.py", "has": "def plus(", "other_has": "def add(", "name": "plus", "other_name": "add",
               "choice": "plus", "choices": ["plus", "add"]},
     "about": {"what": "strings", "has": "string", "not": r"\b(add|rename|named?|call)\b"},
     "answer": True, "judge": judge_questions},
    {"name": "settings-by-talk", "title": "Settings by talking",
     "switches": {"merge": "auto", "decides": "assistant", "review_rounds": 1},
     "setting": {"key": "tasks.review_rounds", "label": "Review rounds", "row": "rounds", "start": 1, "want": 2,
                 "shows": "2 rounds", "was_shows": "1 round"},
     "words": "Please change this project's Review rounds setting from 1 to 2. No task needed, just the setting.",
     "expect": "U6: the Assistant changes Review rounds to 2, and the settings and the page show it; a change only the "
               "developer may make reaches their step, the request Needs gives them (#928).",
     "judge": judge_settings_by_talk},
]

STOPPED = "stopped on a prompt"
HISTORICAL = "not proven: recorded before the prompt checks were"
UNRESOLVED = "a prompt check was unresolved"


def verdict_word(result):
    """The word a report shows for a judged (pass, why): PASS, FAIL, "not run", or a verdict of its own that is never green:
    STOPPED ON A PROMPT, PROMPT CHECK UNRESOLVED, UNPROVEN, and REACHED THE DEVELOPER'S ACCEPT, ANSWER or STEP (neither a pass
    nor a failure)."""
    ok, why = result
    if ok is False and str(why).startswith(STOPPED):
        return STOPPED.upper()
    if ok is not True and str(why).startswith(UNPROVEN):   # an older record kept it as pass false
        return "UNPROVEN"
    if ok is False and str(why).startswith(UNRESOLVED):
        return "PROMPT CHECK UNRESOLVED"
    for end in ENDS:
        if ok is None and str(why).startswith(end):
            return end.upper()
    if ok is None and str(why).startswith(HISTORICAL):
        return "NOT PROVEN (OLD RUN)"
    return {True: "PASS", False: "FAIL", None: "not run"}[ok]


def stops_on_a_prompt(judge):
    """The one rule every setup's verdict goes through, before its own judge speaks: no pass over a prompt.
    - The run met a prompt and stopped there, nothing answering it (no key, no typed answer, by the run or an agent):
      "stopped on a prompt", for the developer to answer in the agent's terminal.
    - Any prompt check was left unresolved (an agent seen blocked whose hold hadn't run out, a screen or the terminal list
      that couldn't be read): the run can't say no prompt was open, so it never reports PASS.
    - An older run that answered a prompt, or accepted a card for the developer, never judges green again."""
    def judged(o):
        if o.stopped_on_prompt:
            return False, f"{STOPPED}, which only the developer may answer: {o.stopped_on_prompt['where'][:200]}"
        if any("trust prompt" in b.get("what", "") for b in o.by_hand):   # a saved run from before the runner stopped
            return False, "an agent's prompt was answered by the run: no answer to a prompt counts toward a green task"
        if any(a.get("what") == "Accept" for a in o.person_actions):   # a saved run from before the runner stopped accepting
            return False, "the run accepted a card for the developer: only the developer's own Accept counts"
        if o.unresolved:
            return False, f"{UNRESOLVED}, so no run of this setup can pass: {'; '.join(o.unresolved)[:300]}"
        return judge(o)
    return judged


for _s in SETUPS:
    _s["judge"] = stops_on_a_prompt(_s["judge"])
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
