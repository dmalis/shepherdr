"""The install step's health check: one ordered list of named checks, each with its words when it fails, and one place
that waits (docs/specs/layers/4-install-health.md). `install.checks` builds Stable's list, `channel.checks` a channel's;
`health` runs either and says `ok` or `failed(check, words)`.

A probe answers one of three things: None (it holds), a `Pending` (not yet: the service is still restarting, an
Assistant isn't listed yet, a program didn't pass this once) or any other string (it failed, at once: a wrong app on
the port, a changed hook file). A Pending is asked again until the check's wait has run out on the clock, then it
fails with its last words and how long and how often it asked. A real failure never waits, so a real failure still
rolls back, and quickly. The words are fixed words from the state: no path, no program's output."""
import time
from typing import Callable, NamedTuple, Optional

STEP_S = 2.0                      # between two asks of a not-yet check (the old `until`'s step, capped by its wait / 15)
FIRST_ASK_S = 5.0                 # the least the first ask of a check gets, however short its wait: a program must start


class Pending(str):
    """A probe's "not yet": ask again until the check's wait runs out. Its text is what the check says if it does."""


class Check(NamedTuple):
    name: str                                       # the line's name in the record, the quarantine and the person's words
    probe: Callable                                 # () -> None | Pending | str; (seconds_left) -> ... when takes_left
    wait: Optional[Callable[[], float]] = None      # seconds a Pending may last; None: asked once (it waits inside)
    takes_left: bool = False                        # the probe is given the seconds left of its wait, to cut a request to


class Result(NamedTuple):
    lines: list                                     # [(name, ok, words)] in the list's order, to the first failure

    @property
    def ok(self):
        return all(ok for _, ok, _ in self.lines)

    @property
    def failed(self):
        """(name, words) of the first check that failed, or None."""
        return next(((n, w) for n, ok, w in self.lines if not ok), None)

    @property
    def record(self):
        """The install's state keeps these: {"line", "ok", "why"?} for each line."""
        return [{"line": n, "ok": ok, **({"why": w} if w else {})} for n, ok, w in self.lines]


def health(checks, sleep=time.sleep, clock=time.monotonic):
    """Runs the checks in order, to the first failure (doctor, last in each list, never runs on an install another
    check failed). `clock` is the waits' clock, `sleep` the nap between two asks: the tests' fakes move both."""
    lines = []
    for check in checks:
        why = settle(check, sleep, clock)
        lines.append((check.name, why is None, why))
        if why is not None:
            break
    return Result(lines)


def settle(check, sleep, clock):
    """None when the check holds, else its words: a failure at once, or a Pending's last words with how long it
    asked. A probe that raises fails in fixed words (never its own text: it may hold a path)."""
    wait = check.wait() if check.wait else None
    start, tries = clock(), 0
    while True:
        left = None if wait is None else max(0.1 if tries else FIRST_ASK_S, start + wait - clock())
        tries += 1
        try:
            got = check.probe(left) if check.takes_left else check.probe()
        except Exception as e:  # noqa: BLE001 (the check says it couldn't be made, not what it tripped on)
            return f"it couldn't be checked ({type(e).__name__})"
        if not isinstance(got, Pending) or wait is None:
            return str(got) if got is not None else None
        waited = clock() - start
        if waited < wait:
            sleep(min(STEP_S, wait / 15, wait - waited))        # never a nap past the deadline
            waited = clock() - start
        if waited >= wait:      # and no ask starts once it has passed
            return f"{got}, after {waited:.0f} s ({tries} tries)"
