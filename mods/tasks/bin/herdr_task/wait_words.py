"""One wait on a worker's own reviewer or helper, in the same words everywhere (dmalis/shepherdr#584).

#562 cut the wait to 90 s: Claude Code moves a foreground command past its 2-minute limit to the background, and the
empty output of a 600 s wait read as an early return. Some lines still named the 600 s wait after it (the guard's
refusals). Every live line a worker or the Assistant reads now takes its wait from here: the briefs and their Settings
block, Herdr's notices, the guard's refusals and wait-for's own help. templates.py keeps older words only as the text
its migrations look for in people's templates. Words only: nothing here waits.
"""

WAIT_S = 90  # a wait (plus its one screen read, helper_wait.READ_S) that fits a CLI's 2-minute command limit
AGAIN = "again on each exit 3 until it says done"


def wait_for(name, ht="herdr-task"):
    """The wait itself, as a worker types it: `<ht> wait-for <name> --timeout 90`."""
    return f"{ht} wait-for {name} --timeout {WAIT_S}"


def wait_line(name, ht="herdr-task"):
    """The wait in backticks, how and when to run it again, as every brief, notice and refusal says it."""
    return f"`{wait_for(name, ht)}` in the foreground, {AGAIN}"


# The worker template's wait sentence as #562 shipped it. templates/worker.md now says worker_rule() (a test pins it
# there, test_repo.OneWaitEverywhere), and the installer's own hash check updates an untouched one; the built-in words
# are made with worker_words. Nothing rewrites a template at a task's start, so a wait the person wrote stays theirs.
SHIPPED = ("Wait for it in the foreground with `herdr-task wait-for <its name> --timeout 90` (it fits a CLI's "
           "2-minute command limit, so it is never moved to the background; `hc wait` alone can end at its startup "
           "or on a message to you; again on each timeout, exit 3, until it says done, or when it returns")


def worker_rule():
    """The worker template's wait sentence (its start, up to the turn-0 case it goes on with), made from the above."""
    return (f"Wait for it with {wait_line('<its name>')} (it fits a CLI's 2-minute command limit, so it is never "
            "moved to the background; `hc wait` alone can end at its startup or on a message to you; "
            "again on a timeout, or when it returns")


def worker_words(text):
    """A worker template's text with #562's wait sentence made from the words above; the rest kept as it is."""
    return text.replace(SHIPPED, worker_rule())
