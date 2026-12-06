"""Why a schedule is paused (dmalis/shepherdr#1098; VISION.md promise 1, "Work never stalls unseen").

A schedule stops firing for one of several reasons, each kept by its own writer. This is the one rule that reads them
and says which holds, since when and what resumes it; `auto show`/`auto list` say it, and auto_view gives it to the app
(`pause`). The service's row (service/next.ts `pauseOf`) reads the same record fields in the same order.

- **limit / provider:** its provider stopped a run (provider_stop): a plan's limit resumes by itself after its reset
  (provider_stop.back), anything else waits for the person's Resume.
- **recovery:** the recovery hold (recovery.py `recovery_paused`): Jobs on resumes it.
- **triage:** Triage paused its own schedule (`triage.paused_by`: "level" when switched Off, "quota" after a usage limit).
- **you / agent:** `auto pause`, by the person (their shell or the app) or an agent (`paused_by`, written by mark()).
- **space:** stopped with its space (`space_paused`: Archive or Remove, `space_pause_at`). Unarchive or Resume, which
  checks the space first, runs it again; Archive or Remove's stop also lifts by itself once the scheduler sees the space
  live again (space_resume.lift_pass, dmalis/shepherdr#1119). A stop made by hand for the space (`space_pause_by`
  "hand") waits for Unarchive or Resume.
- **unknown:** paused with none of these kept (a pause from before causes were kept).
"""

import datetime

from . import provider_stop


def mark(a, by, at):
    """A pause of the schedule's own, by "you" (the person) or "agent", at `at` (ms)."""
    a["paused"] = True
    a["paused_by"] = {"by": by, "at": at}
    a.pop("resumed", None)


def unmark(a):
    """Its own pause is lifted (Resume, Triage switched on, Jobs on): who paused it goes with it."""
    a.pop("paused_by", None)


def _clock(ms):
    return f"{datetime.datetime.fromtimestamp(ms / 1000):%a %b %d %H:%M}" if isinstance(ms, (int, float)) and ms > 0 else None


def cause(a):
    """{by, at (ms or None), words, resumes} for a schedule that doesn't fire on its own, or None. Its provider's stop
    first (it holds whatever else is lifted), then the recovery hold, its own pause, then its space's."""
    stop = provider_stop.of(a)
    if stop:
        limit, reset, still = provider_stop.is_limit(stop), provider_stop.reset_of(a), stop.get("still")
        who = provider_stop.agent_name(stop) or "its agent"
        if limit and still:
            resumes = (f"Still blocked: {who}'s limit stopped {still.get('title') or still.get('task')} again"
                       + (f" at {_clock(still.get('at'))}" if _clock(still.get("at")) else "") + ". Resume it yourself, or it is rechecked")
        elif limit and reset:
            resumes = f"Resumes by itself after {_clock(reset)}, once no newer limit stop is seen; or Resume"
        elif limit:
            resumes = "No reset time was given: Resume when the plan's limit is over"
        else:
            resumes = "Resume once its provider works again"
        return {"by": "limit" if limit else "provider", "at": stop.get("at"), "words": provider_stop.words(a),
                "resumes": resumes, **({"reset": reset} if reset else {}), **({"still": still} if still else {})}
    if a.get("paused") and a.get("recovery_paused"):
        return {"by": "recovery", "at": None, "words": "Held by the recovery hold", "resumes": "Jobs on resumes it"}
    if a.get("paused"):
        tri = (a.get("triage") or {}).get("paused_by")
        if tri == "level":
            return {"by": "triage", "at": None, "words": "Paused when Triage was switched off",
                    "resumes": "Switching Triage on resumes it"}
        if tri == "quota":
            return {"by": "triage", "at": None, "words": "Paused by Triage after a usage limit", "resumes": "Resume runs it again"}
        mine = a.get("paused_by") or {}
        at = mine.get("at")
        since = f" since {_clock(at)}" if _clock(at) else ""
        if mine.get("by") == "you":
            return {"by": "you", "at": at, "words": f"Paused by you{since}", "resumes": "Resume runs it again"}
        if mine.get("by") == "agent":
            return {"by": "agent", "at": at, "words": f"Paused by an agent{since}", "resumes": "Resume runs it again"}
        return {"by": "unknown", "at": None, "words": "Paused, cause unknown (paused before causes were kept)",
                "resumes": "Resume runs it again"}
    if a.get("space_paused"):
        at = a.get("space_pause_at") or None
        since = f" since {_clock(at)}" if _clock(at) else ""
        if a.get("space_pause_by") == "hand":
            return {"by": "space", "at": at, "words": f"Stopped with its space by hand{since}",
                    "resumes": "Unarchive its space; if the space is open, Resume checks it and runs it again"}
        return {"by": "space", "at": at, "words": f"Stopped with its space{since}",
                "resumes": ("Runs again by itself once the scheduler sees its space live (it looks every few minutes) and "
                            "catches up once on what it missed; Unarchive its space, or Resume, does it now")}
    return None
