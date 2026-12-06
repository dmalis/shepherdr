"""One wait on a worker's own reviewer or helper, in the same words everywhere (dmalis/shepherdr#584, #1144).

#562 cut the wait to 90 s: Claude Code moves a foreground command past its 2-minute default limit to the background,
and the empty output of a 600 s wait read as an early return. But each 90 s wait that ended with "still working" was a
whole new model turn that read the context again (3,273 such turns in one week). #1144: a command may take 10 minutes
when its caller says so (Claude Code's Bash `timeout` 600000), so one wait blocks up to 9 minutes (WAIT_S: its one screen
read, helper_wait.READ_S, fits the rest), and every line that tells an agent to wait says that limit too. A message to
the waiting agent ends it at once, so the longer wait costs no latency. Every live line a worker or the Assistant reads
takes its wait from here: the briefs and their Settings block, Herdr's notices, the guard's refusals and wait-for's own
help. templates.py keeps older words only as the text its migrations look for in people's templates. Words only:
nothing here waits.
"""

WAIT_S = 540  # a wait (plus its one screen read, helper_wait.READ_S) that fits the 10 minutes a command may take
AGAIN = "again on each exit 3 until it says done"
# what a caller must give the command: its CLI's default limit (2 minutes) would move a 9-minute wait to the background
LIMIT = "give that command a 10-minute time limit: Bash `timeout` 600000"


def wait_for(name, ht="shepherdr-task"):
    """The wait itself, as a worker types it: `<ht> wait-for <name> --timeout 540`."""
    return f"{ht} wait-for {name} --timeout {WAIT_S}"


def wait_line(name, ht="shepherdr-task"):
    """The wait in backticks, how and when to run it again, and the time limit its command needs, as every brief, notice
    and refusal says it."""
    return f"`{wait_for(name, ht)}` in the foreground, {AGAIN} ({LIMIT})"


def worker_rule():
    """The worker template's wait sentence (its start, up to when to wait again, which it goes on with). templates/worker.md
    says it as plain text, which the installer copies as it is; test_repo.OneWaitEverywhere fails on a new WAIT_S
    until that file says the same."""
    return (f"Wait for it with {wait_line('<its name>')}. A message to you ends the wait at once (exit 3, \"message\"): "
            "read it, then wait again (`hc wait` alone can end at its startup or on a message to you; "
            "again on a timeout")
